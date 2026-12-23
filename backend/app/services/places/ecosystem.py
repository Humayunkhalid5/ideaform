"""What a founder can reach around an area: real places from open data, each with its proof.

1. **OpenStreetMap** (Overpass): coworking, incubators, estate agents, office buildings,
   universities, business support. The proof is the map entry and its own tags.
2. **Wikidata** (query service): incubators, science parks and universities with coordinates.
3. **Addresses** (Nominatim lookup, 50 objects per request) complete entries whose tags have no
   street. An entry that still has no street or sector, or no town, is left out and counted.
4. **Websites** (second step, ``web=True``): the place's own site is read by IdeaForm's crawler
   and the sentence that shows what it offers is copied as a further proof. Operators' own
   location pages (``directory``) add workspaces and incubators that the maps miss.

The result is cached in ``search_cache`` like every other open-data lookup.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from app.schemas.places import GeoPlace, Listing, PlacesOut, Proof
from app.services.knowledge.grounding import (
    canonical_url, dedupe_records, normalize_for_match, normalize_location, normalize_phone,
)
from app.services.places import directory, geocoder, website
from app.services.places.classify import (
    CAN_OFFER_SPACE, WIKIDATA_CLASSES, WIKIDATA_SKIP, classify, name_words, offers_space,
)
from app.services.research import openweb, sources

logger = logging.getLogger(__name__)

WDQS = "https://query.wikidata.org/sparql"
CACHE_VERSION = 4  # raise it when the shape or the rules change
CAPS = {"incubator": 15, "innovation": 15, "coworking": 20, "rental": 20, "commercial": 20, "university": 12,
        "support": 12, "company": 15}
WIDE = {"incubator", "innovation", "coworking", "rental", "university"}  # scarce, worth a longer trip
WIKIDATA_REVERSE_MAX = 6  # one request per second each
WEBSITES_MAX = 16
CAMPUSES_MAX = 8  # universities: their sites name the incubators they run
WEBSITE_SECONDS = 45
DIRECTORY_SECONDS = 20
DIRECTORY_KINDS = {"incubator", "innovation", "coworking"}  # what directory.json points at
SITE_ORDER = ["coworking", "incubator", "rental", "innovation", "commercial", "support", "company", "university"]

# scarce kinds, searched in the wide box
_WIDE_SELECTORS = [
    'nwr["amenity"="coworking_space"]["name"]',
    'nwr["amenity"~"^(university|research_institute)$"]["name"]',
    'nwr["office"="coworking"]["name"]',
    'nwr["leisure"="hackerspace"]["name"]',
    'nwr["office"]["name"~"incubat|accelerat|innovation|start-?up|launch ?pad|co-?work|'
    '(software|science|tech|technology) park",i]',
    'nwr["amenity"]["name"~"incubat|accelerator|innovation (hub|cent|lab)",i]',
    'nwr["building"]["name"~"incubat|accelerator|innovation (hub|cent|lab|park)|'
    '(software|science|tech|technology|it) (park|tower)",i]',
]
_NEAR_SELECTORS = [
    'nwr["office"~"^(estate_agent|it|software|research|association|financial|investment|venture_capital|'
    'foundation|government|ngo)$"]["name"]',
    'nwr["office"]["name"~"business cent|serviced office|virtual office|executive suite|chamber",i]',
    'nwr["amenity"~"^(university|research_institute)$"]["name"]',
    'nwr["building"~"^(commercial|office)$"]["name"]',
    'nwr["landuse"="commercial"]["name"]',
    'nwr["shop"="mall"]["name"]',
]

# the tags a map entry's snippet quotes, in this order
_SNIPPET_TAGS = ("name", "amenity", "office", "building", "landuse", "shop", "leisure", "description", "addr:full",
                 "addr:housenumber", "addr:street", "addr:suburb", "addr:city", "opening_hours", "website",
                 "contact:website", "phone")

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return round(2 * 6_371_000 * math.asin(min(math.sqrt(a), 1)))


def radii(area: GeoPlace) -> tuple[int, int]:
    """(near, wide) search radius in metres, from how large the area itself is."""
    near = 2_500
    if area.bbox:
        south, north, west, east = area.bbox
        near = round(min(max(distance_m(south, west, north, east) / 2, 2_500), 8_000))
    return near, min(max(near * 2, 10_000), 15_000)


def _box(lat: float, lon: float, radius: float) -> str:
    dlat = radius / 111_320
    dlon = radius / (111_320 * max(math.cos(math.radians(lat)), 0.05))
    south, north = max(lat - dlat, -90), min(lat + dlat, 90)
    return f"({south:.5f},{max(lon - dlon, -180):.5f},{north:.5f},{min(lon + dlon, 180):.5f})"


def overpass_query(lat: float, lon: float, near: int, wide: int) -> str:
    """Scarce kinds first; common kinds close by before farther away, so the output limit of a
    dense city never cuts off the nearest ones."""

    def group(selectors: list[str], radius: float, limit: int) -> str:
        box = _box(lat, lon, radius)
        return "(" + "".join(f"{s}{box};" for s in selectors) + f");out center meta {limit};"

    agents = ['nwr["office"="estate_agent"]["name"]', 'nwr["office"]["name"~"business cent|serviced office",i]']
    return ("[out:json][timeout:30];" + group(_WIDE_SELECTORS, wide, 500) + group(agents, wide, 300)
            + group(_NEAR_SELECTORS, near / 3, 700) + group(_NEAR_SELECTORS, near, 900))


# ------------------------------------------------------------------ addresses


def _first(value: str | None) -> str:
    return (value or "").split(";")[0].strip(" ,")


def _latin(text: str) -> bool:
    return not re.search(r"[\u0370-\u1dff\u3040-\ud7ff]", text)


def build_address(tags: dict, mapped: dict) -> tuple[str, str] | None:
    """(address, "listed" | "mapped"), or None without a street or sector and a town."""
    road = mapped.get("road") or mapped.get("pedestrian") or ""
    if road and _latin(road):  # the entry is written in Urdu, the map knows the English name
        tags = {k: v for k, v in tags.items() if not k.startswith("addr:") or _latin(str(v))}
    sector = next((mapped[k] for k in ("neighbourhood", "residential", "quarter", "suburb", "city_district", "hamlet")
                   if mapped.get(k)), "")
    county = mapped.get("county", "")
    if "tehsil" in mapped.get("municipality", "").lower() and county.endswith(" District"):
        # Pakistan: the mapped "municipality" is a tax division; people write the district's city
        mapped = {**mapped, "municipality": county.removesuffix(" District")}
        sector = sector or mapped.pop("village", "")
        mapped.pop("village", None)
    town = next((mapped[k] for k in ("city", "town", "village", "municipality", "county") if mapped.get(k)), "")
    tag_city = _first(tags.get("addr:city"))
    city = tag_city if tag_city and tag_city.isascii() else (town or tag_city)
    full = " ".join((tags.get("addr:full") or "").split()).strip(" ,")
    street = _first(tags.get("addr:street"))
    house = _first(tags.get("addr:housenumber"))
    tag_sector = _first(tags.get("addr:suburb") or tags.get("addr:place") or tags.get("addr:neighbourhood"))
    if len(full) >= 12:
        parts, source = [full], "listed"
    elif street:
        parts, source = [" ".join(p for p in (house, street) if p), tag_sector or sector], "listed"
    elif tag_sector:
        parts, source = [house, tag_sector, road], "listed"
    else:
        parts, source = [road, sector], "mapped"
    if not any(parts) or not city:
        return None
    out: list[str] = []
    for part in [*parts, city, _first(tags.get("addr:postcode")) or mapped.get("postcode", "")]:
        if part and part.lower() not in ", ".join(out).lower():
            out.append(part)
    return ", ".join(out)[:260], source


# ------------------------------------------------------------------ OpenStreetMap


def _snippet(tags: dict) -> str:
    """The entry's own tags, as they stand on its page."""
    rows = [f"{k}={' '.join(str(tags[k]).split())[:140]}" for k in _SNIPPET_TAGS if tags.get(k)]
    return " · ".join(rows)[:420]


def osm_candidates(elements: list[dict], area: GeoPlace, near: int, wide: int) -> tuple[list[dict], Counter]:
    """Classified, de-duplicated, nearest first and capped per kind; plus how many of each kind were capped."""
    rows: list[dict] = []
    seen_ids: set[str] = set()
    for el in elements:
        tags = el.get("tags") or {}
        name = " ".join((tags.get("name:en") or tags.get("name") or "").split())
        centre = el.get("center") or el
        oid = f"{str(el.get('type', 'node'))[0].upper()}{el.get('id')}"
        if not name or oid in seen_ids or centre.get("lat") is None:
            continue
        seen_ids.add(oid)
        if any(k.startswith(("disused", "abandoned", "demolished", "was:")) for k in tags):
            continue
        what = classify(tags)
        if what is None:
            continue
        distance = distance_m(area.lat, area.lon, centre["lat"], centre["lon"])
        if distance > (wide if what[0] in WIDE else near):
            continue
        rows.append({"oid": oid, "name": name[:140], "category": what[0], "kind": what[1], "tags": tags,
                     "lat": centre["lat"], "lon": centre["lon"], "distance": distance,
                     "url": f"https://www.openstreetmap.org/{el.get('type', 'node')}/{el.get('id')}",
                     "updated": str(el.get("timestamp") or "")[:10] or None})
    rows.sort(key=lambda r: r["distance"])
    kept: list[dict] = []
    count: dict[str, int] = {}
    capped: Counter = Counter()
    for row in rows:
        if any(_same(row, k, 300) for k in kept):
            continue
        if count.get(row["category"], 0) >= CAPS[row["category"]]:
            capped[row["category"]] += 1
            continue
        count[row["category"]] = count.get(row["category"], 0) + 1
        kept.append(row)
    return kept, capped


def _plain(name: str) -> str:
    return " ".join(re.findall(r"\w+", name.lower()))


def _same(a: dict, b: dict, metres: int) -> bool:
    if distance_m(a["lat"], a["lon"], b["lat"], b["lon"]) > metres:
        return False
    if _plain(a["name"]) == _plain(b["name"]):
        return True
    wa, wb = name_words(a["name"]), name_words(b["name"])
    return len(wa & wb) >= 2 and len(wa & wb) / len(wa | wb) >= 0.6


# ------------------------------------------------------------------ Wikidata


def wikidata_query(lat: float, lon: float, radius_km: float, subclasses: bool = True) -> str:
    classes = " ".join(f"wd:{q}" for q in WIKIDATA_CLASSES)
    return f"""SELECT ?item ?itemLabel ?itemDescription ?coord ?cls ?site ?addr WHERE {{
  SERVICE wikibase:around {{ ?item wdt:P625 ?coord.
    bd:serviceParam wikibase:center "Point({lon:.5f} {lat:.5f})"^^geo:wktLiteral; wikibase:radius "{radius_km:.1f}". }}
  VALUES ?cls {{ {classes} }}
  ?item wdt:P31{'/wdt:P279*' if subclasses else ''} ?cls.
  FILTER NOT EXISTS {{ ?item wdt:P576 ?ended }}
  OPTIONAL {{ ?item wdt:P856 ?site }} OPTIONAL {{ ?item wdt:P6375 ?addr }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }} }} LIMIT 600"""


def wikidata_candidates(client: httpx.Client, area: GeoPlace, near: int, wide: int) -> list[dict]:
    reach = min(wide, 8_000) / 1000  # a larger circle over a capital city times out
    accept = {"Accept": "application/sparql-results+json"}
    try:
        resp = sources.polite_get(client, WDQS, params={"query": wikidata_query(area.lat, area.lon, reach)},
                                  headers=accept, timeout=10)
    except httpx.TimeoutException:  # capital cities: ask only for the classes themselves
        query = wikidata_query(area.lat, area.lon, reach, subclasses=False)
        resp = sources.polite_get(client, WDQS, params={"query": query}, headers=accept, timeout=10)
    order = list(WIKIDATA_CLASSES)
    best: dict[str, tuple[int, dict]] = {}
    for b in resp.json()["results"]["bindings"]:
        val = {k: v["value"] for k, v in b.items()}
        qid, name = val["item"].rsplit("/", 1)[1], val.get("itemLabel", "")
        point = re.match(r"Point\(([-\d.eE]+) ([-\d.eE]+)\)", val.get("coord", ""))
        rank = order.index(val["cls"].rsplit("/", 1)[1])
        if not point or not name or re.fullmatch(r"Q\d+", name) or (qid in best and best[qid][0] <= rank):
            continue
        if WIKIDATA_SKIP.search(f"{name} {val.get('itemDescription', '')}"):
            continue
        category, kind = WIKIDATA_CLASSES[order[rank]]
        lon, lat = float(point[1]), float(point[2])
        distance = distance_m(area.lat, area.lon, lat, lon)
        if distance > (wide if category in WIDE else near):
            continue
        facts = [name, val.get("itemDescription", ""), f"instance of: {kind.lower()}",
                 f"official website: {val['site']}" if val.get("site") else ""]
        best[qid] = (rank, {"qid": qid, "name": name[:140], "category": category, "kind": kind, "lat": lat, "lon": lon,
                            "distance": distance, "site": val.get("site", ""), "addr": val.get("addr", ""),
                            "url": f"https://www.wikidata.org/wiki/{qid}",
                            "snippet": " · ".join(f for f in facts if f)[:420]})
    return sorted((row for _, row in best.values()), key=lambda r: r["distance"])


# ------------------------------------------------------------------ pipeline


# the public servers refuse several heavy queries at once from one address: one at a time
_overpass_lock = threading.Lock()


def _overpass(client: httpx.Client, query: str) -> list[dict]:
    with _overpass_lock:
        try:
            return openweb._overpass(client, query)
        except RuntimeError:
            sources._sleep(4)  # a short "too busy" usually clears at once
            return openweb._overpass(client, query)


def _site(raw: str, mapped: dict) -> str:
    url = website.clean_url(raw)
    return url if url and website.in_country(url, mapped.get("country_code", "")) else ""


def _osm_listings(rows: list[dict], mapped: dict[str, dict], now: datetime) -> tuple[list[Listing], Counter]:
    """Listings for the map entries that have an address and a proof; plus how many had not."""
    listings: list[Listing] = []
    excluded: Counter = Counter()
    for row in rows:
        tags = row["tags"]
        address = build_address(tags, mapped.get(row["oid"], {}))
        snippet = _snippet(tags)
        if address is None or not snippet:
            excluded[row["category"]] += 1
            continue
        listings.append(Listing(
            id=row["oid"], name=row["name"], category=row["category"], kind=row["kind"], lat=row["lat"],
            lon=row["lon"], distance_m=row["distance"], address=address[0], address_source=address[1],
            phone=_first(tags.get("phone") or tags.get("contact:phone"))[:40],
            website=_site(tags.get("website") or tags.get("contact:website") or "", mapped.get(row["oid"], {})),
            opening_hours=str(tags.get("opening_hours") or "")[:80],
            offers_rent=(row["category"] in CAN_OFFER_SPACE
                         and offers_space(str(tags.get("description") or ""), row["kind"])),
            proofs=[Proof(source="openstreetmap", url=row["url"], snippet=snippet, checked_at=now,
                          updated=row["updated"])]))
    return listings, excluded


def collect(area: GeoPlace) -> PlacesOut:
    """Mapped places with proofs and addresses; ``partial`` when a main source did not answer."""
    near, wide = radii(area)
    notices: list[str] = []
    partial = False
    now, started = _now(), time.monotonic()
    with openweb._client() as client, ThreadPoolExecutor(max_workers=2) as pool:
        osm = pool.submit(_overpass, client, overpass_query(area.lat, area.lon, near, wide))
        wiki = pool.submit(wikidata_candidates, client, area, near, wide)
        try:
            elements = osm.result()
        except Exception as exc:  # noqa: BLE001
            logger.warning("ecosystem: overpass failed: %s", exc)
            elements, partial = [], True
            notices.append("OpenStreetMap's public servers are busy, so mapped places are missing. "
                           "Try again in a minute.")
        try:
            items = wiki.result()
        except Exception as exc:  # noqa: BLE001
            logger.warning("ecosystem: wikidata failed: %s", exc)
            items = []
            notices.append("Wikidata did not answer, so some universities and incubators may be missing.")

        rows, capped = osm_candidates(elements, area, near, wide)
        mapped = geocoder.addresses(client, [r["oid"] for r in rows])
        if rows and not mapped:
            partial = True
            notices.append("The address service did not answer, so only places that state their own address are listed.")
        listings, excluded = _osm_listings(rows, mapped, now)

        by_qid = {str(r["tags"].get("wikidata")): r["oid"] for r in rows if r["tags"].get("wikidata")}
        by_id = {x.id: x for x in listings}
        country = next((a["country_code"] for a in mapped.values() if a.get("country_code")), "")
        looked_up = 0
        for item in items:
            proof = Proof(source="wikidata", url=item["url"], snippet=item["snippet"], checked_at=now)
            twin = by_id.get(by_qid.get(item["qid"], "")) or next(
                (x for x in listings if _same(item, {"lat": x.lat, "lon": x.lon, "name": x.name}, 1_500)), None)
            if twin:  # the same place on both: one listing, two proofs
                twin.proofs.append(proof)
                twin.website = twin.website or _site(item["site"], {"country_code": country})
                continue
            if sum(x.category == item["category"] for x in listings) >= CAPS[item["category"]]:
                capped[item["category"]] += 1
                continue
            parts: dict = {}
            if looked_up < WIKIDATA_REVERSE_MAX:
                looked_up += 1
                parts = geocoder.point_address(client, item["lat"], item["lon"])
            address = build_address({"addr:full": item["addr"]} if item["addr"] else {}, parts)
            if address is None:
                excluded[item["category"]] += 1
                continue
            listings.append(Listing(
                id=item["qid"], name=item["name"], category=item["category"], kind=item["kind"], lat=item["lat"],
                lon=item["lon"], distance_m=item["distance"], address=address[0], address_source=address[1],
                website=_site(item["site"], {"country_code": country}), proofs=[proof]))

    listings.sort(key=lambda x: x.distance_m)
    logger.info("ecosystem: %s listings, %s left out, %.1f s", len(listings), excluded.total(), time.monotonic() - started)
    return PlacesOut(area_id=area.id, radius_m=near, wide_radius_m=wide, listings=listings,
                     excluded=excluded.total(), excluded_by=dict(excluded), capped=capped.total(), capped_by=dict(capped),
                     more_in=sorted(capped), partial=partial, notices=notices, fetched_at=now)


def read_websites(result: PlacesOut, area: GeoPlace, *, fresh: bool = False,
                  kinds: set[str] | None = None) -> PlacesOut:
    """Add the proof found on the places' own websites (nearest and most useful kinds first)."""
    near_names = {p.strip().lower() for p in area.label.split(",")[:3] if len(p.strip()) > 3}
    ranked = sorted((x for x in result.listings if x.website),
                    key=lambda x: (SITE_ORDER.index(x.category), x.distance_m))
    jobs, urls = [], set()
    count = {True: 0, False: 0}  # by "is a university"
    for x in ranked:
        campus = x.category == "university"
        if x.website.rstrip("/") in urls or count[campus] >= (CAMPUSES_MAX if campus else WEBSITES_MAX):
            continue
        count[campus] += 1
        urls.add(x.website.rstrip("/"))
        jobs.append({"id": x.id, "url": x.website, "name": x.name, "category": x.category, "kind": x.kind,
                     "places": near_names})
    with ThreadPoolExecutor(max_workers=1) as pool:
        wanted = kinds is None or bool(kinds & DIRECTORY_KINDS)
        listed = pool.submit(directory.near, area.lat, area.lon, DIRECTORY_SECONDS) if wanted else None
        found = website.prove_all(jobs, WEBSITE_SECONDS, fresh=fresh)
        branches, all_read = listed.result() if listed else ([], True)
    out = result.model_copy(deep=True)
    out.websites_checked = True
    now = _now()
    for x in list(out.listings):
        proof, programme = found.get(x.id, (None, None))
        if programme and not any(_plain(programme.name) == _plain(y.name) for y in out.listings):
            # read on the university's own site, so it stands at the university's address
            name = programme.name
            if not name_words(x.name) & name_words(name):
                name = f"{name}, {x.name}"
            incubates = re.search(r"incubat|accelerat|start-?up", programme.name, re.I)
            out.listings.append(Listing(
                id=f"{x.id}-programme", name=name[:140], category="incubator" if incubates else "innovation",
                kind="University incubator" if incubates else "University innovation centre", lat=x.lat, lon=x.lon,
                distance_m=x.distance_m, address=f"{x.name}, {x.address}"[:260], address_source=x.address_source,
                website=programme.proof.url, proofs=[
                    Proof(source="website", url=programme.proof.url, snippet=programme.proof.snippet, checked_at=now),
                    *x.proofs]))
            out.websites_read += 1
        if proof is None:
            continue
        x.proofs.insert(0, Proof(source="website", url=proof.url, snippet=proof.snippet, checked_at=now))
        x.offers_rent = x.offers_rent or proof.offers_rent
        out.websites_read += 1
    _add_branches(out, area, branches, now)
    out.pending = not all_read  # still being read in the background; asking again picks it up
    out.partial = out.partial or out.pending
    out.listings.sort(key=lambda x: x.distance_m)
    return out


def _add_branches(out: PlacesOut, area: GeoPlace, branches: list[directory.Found], now: datetime) -> None:
    """Workspaces and incubators from their operators' pages, merged with a mapped twin."""
    for b in sorted(branches, key=lambda b: distance_m(area.lat, area.lon, b.lat, b.lon)):
        distance = distance_m(area.lat, area.lon, b.lat, b.lon)
        if distance > out.wide_radius_m:
            continue
        proof = Proof(source="website", url=b.url, snippet=b.snippet, checked_at=now)
        out.websites_read += 1
        twin = next((x for x in out.listings if x.category == b.category and _same(
            {"lat": x.lat, "lon": x.lon, "name": x.name}, {"lat": b.lat, "lon": b.lon, "name": b.name}, 2_000)), None)
        if twin:
            if all(p.url.rstrip("/") != b.url.rstrip("/") for p in twin.proofs):
                twin.proofs.insert(0, proof)
            twin.offers_rent = twin.offers_rent or b.offers_rent
            continue
        out.listings.append(Listing(
            id="P" + hashlib.sha256(b.url.encode()).hexdigest()[:12], name=b.name[:140], category=b.category,
            kind=b.kind, lat=b.lat, lon=b.lon, distance_m=distance, address=b.address, address_source=b.address_source,
            approximate=True, website=b.url, offers_rent=b.offers_rent, proofs=[proof]))


def _useful(result: PlacesOut, kinds: set[str] | None) -> PlacesOut:
    """What is worth a website visit: the useful kinds, plus universities, whose sites name incubators."""
    if kinds is None:
        return result
    extra = {"university"} if kinds & {"incubator", "innovation"} else set()
    out = result.model_copy(deep=True)
    out.listings = [x for x in out.listings if x.category in kinds | extra]
    return out


def _lock(key: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def only(result: PlacesOut, kinds: set[str] | None) -> PlacesOut:
    """The part of a result that this idea has a use for (``places/needs.py``); None keeps all.

    A mapped commercial building says nothing about a vacancy, so for an idea it is listed only
    when a source states that space there can be rented.
    """
    if kinds is None:
        return result
    out = result.model_copy(deep=True)
    out.listings = [x for x in out.listings if x.category in kinds and (x.category != "commercial" or x.offers_rent)]
    out.excluded_by = {k: n for k, n in out.excluded_by.items() if k in kinds}
    out.capped_by = {k: n for k, n in out.capped_by.items() if k in kinds}
    out.excluded, out.capped = sum(out.excluded_by.values()), sum(out.capped_by.values())
    out.more_in = [k for k in out.more_in if k in kinds]
    if not kinds & {"university", "incubator", "innovation"}:  # a gap that does not matter to this idea
        out.notices = [n for n in out.notices if not n.startswith("Wikidata")]
    return out


def places(db: Session, area: GeoPlace, *, web: bool = False, refresh: bool = False,
           kinds: set[str] | None = None) -> PlacesOut:
    """The listings around an area, from the cache or fetched now; ``kinds`` keeps those categories.

    The database connection goes back to the pool while the slow public services answer.
    """
    near, _ = radii(area)
    query = f"v{CACHE_VERSION} {area.lat:.3f},{area.lon:.3f}"
    step = "ecosystem-web" if web else "ecosystem"
    if web and kinds is not None:  # only the websites of useful places are read, so the results differ
        query += " " + ",".join(sorted(kinds))
    with _lock(f"{step}|{query}|{near}"):  # two tabs asking for the same area: one lookup
        row, fresh = openweb._cached(db, step, query, near)
        if row is not None and row.results and fresh and not refresh:
            return only(_for_area(PlacesOut.model_validate(row.results[0]), area), kinds)
        db.commit()  # ends the read, so the connection is free while we wait
        if web:
            result = read_websites(_useful(places(db, area), kinds), area, fresh=refresh, kinds=kinds)
        else:
            result = collect(area)
        row, _ = openweb._cached(db, step, query, near)
        if not result.partial:
            openweb._store(db, step, query, near, [result.model_dump(mode="json")], row)
            db.commit()
        elif row is not None and row.results and len(row.results[0]["listings"]) > len(result.listings):
            old = PlacesOut.model_validate(row.results[0])
            old.notices = ["The public map services are busy, so this is the last saved result."]
            return only(_for_area(old, area), kinds)
        return only(_for_area(result, area), kinds)


def _for_area(result: PlacesOut, area: GeoPlace) -> PlacesOut:
    """Distances are measured from this area's own point, also for a shared cache entry."""
    result.area_id = area.id
    result.listings = tidy_listings(result.listings)
    for x in result.listings:
        x.distance_m = distance_m(area.lat, area.lon, x.lat, x.lon)
    result.listings.sort(key=lambda x: x.distance_m)
    return result


# a shared website and name 300 m apart is one place mapped twice; farther, it is a chain's branch
SAME_SITE_METRES = 300
_FILLED = ("name", "address", "phone", "website", "opening_hours")


def _filled(x: Listing) -> int:
    """Non-empty fields: each is copied from a source, so this counts verified fields."""
    return sum(bool(getattr(x, f)) for f in _FILLED) + int(not x.approximate)


def _merge(kept: Listing, other: Listing) -> None:
    seen = {(canonical_url(p.url), normalize_for_match(p.snippet)) for p in kept.proofs}
    for proof in other.proofs:
        key = (canonical_url(proof.url), normalize_for_match(proof.snippet))
        if key not in seen:
            seen.add(key)
            kept.proofs.append(proof)
    for f in ("phone", "website", "opening_hours"):
        if not getattr(kept, f) and getattr(other, f):
            setattr(kept, f, getattr(other, f))
    kept.offers_rent = kept.offers_rent or other.offers_rent


def tidy_listings(listings: list[Listing]) -> list[Listing]:
    """Normalised fields, and one listing per place.

    Phones become ``+<digits>`` or digits, websites lose tracking parameters and trailing
    slashes, addresses get single spaces and commas. Listings that share (website, name) close
    by, or (name, address), are merged: the one with the most filled fields stays and keeps
    every proof of the others.
    """
    for x in listings:
        x.phone = normalize_phone(x.phone)
        x.website = canonical_url(x.website, keep_www=True) if x.website else ""
        x.address = normalize_location(x.address) or x.address
    return dedupe_records(
        listings,
        url=lambda x: x.website,
        name=lambda x: x.name,
        address=lambda x: x.address,
        score=_filled,
        merge=_merge,
        same_url_ok=lambda a, b: distance_m(a.lat, a.lon, b.lat, b.lon) <= SAME_SITE_METRES,
    )
