"""Property advertised for rent near an area, with the rent each advert asks.

``rentals.json`` only says *where to look*: portals whose robots.txt lets this crawler read their
public search pages, and the address of each city there. Every price, size and position comes from
the advert as it is today; robots.txt is checked before each page and one request per
domain runs at a time. Nothing is estimated: a city without a readable portal has no rents, and
the page says so. Advertisers' names and phone numbers are not kept; the link leads to them.
"""

from __future__ import annotations

import json
import logging
import re
import statistics
import threading
import time
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import get_settings
from app.schemas.places import GeoPlace, PlaceNeeds, Rental, RentalsOut
from app.services.places import website
from app.services.places.ecosystem import distance_m, radii
from app.services.research import openweb
from app.services.scrapers.fetcher import fetch
from app.services.scrapers.guard import domain_of

logger = logging.getLogger(__name__)

CACHE_VERSION = 1
FRESH = timedelta(hours=24)  # adverts change daily
CITY_REACH_M = 40_000
MAX_PAGES = 9  # one request every two seconds
READ_SECONDS = 40
PAGE_SECONDS = 12
SUSPICIOUS = 0.25  # of the usual rent per square metre
MIN_TO_COMPARE = 4

_ADVERT = re.compile(r'href="(/property/[^"?#]+-(\d+)\.html)"')
_NEXT = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_lock = threading.Lock()


@lru_cache
def _portals() -> list[dict]:
    return json.loads(Path(__file__).with_name("rentals.json").read_text(encoding="utf-8"))["portals"]


def source_for(area: GeoPlace) -> tuple[dict, str] | None:
    """(portal, its nearest city), or None where no portal can be read."""
    best: tuple[int, dict, str] | None = None
    for portal in _portals():
        for city, entry in portal["cities"].items():
            away = distance_m(area.lat, area.lon, *entry["at"])
            if away <= CITY_REACH_M and (best is None or away < best[0]):
                best = (away, portal, city)
    return (best[1], best[2]) if best else None


# ------------------------------------------------------------------ reading


def _page(url: str) -> dict | None:
    """The search results a portal page carries, or None when it may not be read or did not answer."""
    decision = website._robots().check(url)
    if (get_settings().scraper_respect_robots and not decision.allowed) or (decision.crawl_delay or 0) > 5:
        logger.info("rentals: %s not read (%s)", url, decision.reason or "long crawl delay")
        return None
    website._limiter().wait(domain_of(url), decision.crawl_delay)
    result = fetch(url, attempts=1, budget=PAGE_SECONDS)
    found = _NEXT.search(result.text or "") if result.ok else None
    try:
        page = json.loads(found[1])["props"]["pageProps"] if found else None
    except (ValueError, KeyError, TypeError):
        return None
    if page is not None:  # each advert's own address, as the page links it
        page["advert_links"] = {number: path for path, number in _ADVERT.findall(result.text)}
    return page


def _day(stamp) -> str | None:
    try:
        return datetime.fromtimestamp(int(stamp), timezone.utc).date().isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _rental(hit: dict, portal: dict, space_type: str, links: dict[str, str]) -> dict | None:
    """The facts of one advert; None without a rent, a position or a link."""
    try:
        at, price = hit["_geoloc"], int(hit["price"])
        names = [x["name"] for x in hit["location"] if x.get("level", 0) >= 2]
        path = links[str(hit["externalID"])]
        lat, lon = float(at["lat"]), float(at["lng"])
    except (KeyError, TypeError, ValueError):
        return None
    if price <= 0 or not names or hit.get("purpose") != "for-rent":
        return None
    if str(hit.get("rentFrequency") or "monthly").lower() != "monthly":
        return None  # a daily or yearly rent is not comparable
    return {
        "id": f"L{hit['externalID']}", "title": " ".join(str(hit.get("title") or "").split())[:160] or names[-1],
        "space_type": space_type, "price": price, "currency": portal["currency"],
        "area_sqm": round(float(hit.get("area") or 0)), "locality": ", ".join(reversed(names[-2:])),
        "lat": lat, "lon": lon, "distance_m": 0,
        "url": f"{portal['base']}{path}",
        "updated": _day(hit.get("updatedAt")),
    }


def _localities(page: dict, base: str) -> dict[str, str]:
    """Locality name -> the portal's own page of it, from the links of a city page."""
    rows = ((page.get("links") or {}).get("subLocalities")) or []
    return {str(r["title"]).lower(): f"{base}{r['slug'].rstrip('/')}/" for r in rows
            if isinstance(r, dict) and r.get("title") and str(r.get("slug", "")).startswith("/")}


def _named(area: GeoPlace, localities: dict[str, str]) -> str | None:
    """The locality the searched area lies in: "Street 57, G-11/2, G-11, Islamabad" -> "g-11"."""
    for part in (p.strip().lower() for p in [area.name, *area.label.split(",")]):
        for name in (part, part.split("/")[0].strip()):
            if name in localities:
                return name
    return None


def _read(area: GeoPlace, portal: dict, city: str, types: list[str]) -> dict | None:
    """The city page of every type, then the pages of the area's own locality and its neighbours."""
    started, pages = time.monotonic(), 0
    adverts: dict[str, dict] = {}
    spots: dict[str, tuple[float, float]] = {}  # where each locality is, learnt from the adverts
    links: dict[str, dict[str, str]] = {}
    done: set[str] = set()
    advertised = 0

    def take(url: str, space_type: str) -> dict | None:
        nonlocal pages
        if url in done or pages >= MAX_PAGES or time.monotonic() - started > READ_SECONDS:
            return None
        done.add(url)
        pages += 1
        page = _page(url)
        for hit in (page or {}).get("hits") or []:
            row = _rental(hit, portal, space_type, page["advert_links"])
            if row:
                adverts.setdefault(row["id"], row)
                for x in hit["location"]:
                    if x.get("level") == 3:
                        spots.setdefault(str(x["name"]).lower(), (row["lat"], row["lon"]))
        return page

    more: dict[str, str] = {}
    for t in types:
        url = f"{portal['base']}/{city}/{portal['types'][t]}-{portal['cities'][city]['id']}/"
        page = take(url, t)
        if page is None:
            continue
        more[t] = url
        advertised += int(page.get("nbHits") or 0)
        links[t] = _localities(page, portal["base"])
    if not links:
        return None
    for t, known in links.items():
        own = _named(area, known)
        if own:
            take(known[own], t)
    # neighbours, nearest first, one per type in turn
    near = {t: sorted((n for n in known if n in spots),
                      key=lambda n: distance_m(area.lat, area.lon, *spots[n])) for t, known in links.items()}
    for i in range(MAX_PAGES):
        for t, names in near.items():
            if i < len(names):
                take(links[t][names[i]], t)
    logger.info("rentals: %s adverts from %s pages in %.1f s", len(adverts), pages, time.monotonic() - started)
    return {"listings": list(adverts.values()), "advertised": advertised, "more_url": more,
            "checked_at": datetime.now(timezone.utc).isoformat()}


# ------------------------------------------------------------------ comparing


def _unique(rows: list[Rental]) -> list[Rental]:
    """Agents post one property many times: same place, type, size and rent is one listing."""
    seen: dict[tuple, Rental] = {}
    for x in sorted(rows, key=lambda r: r.updated or "", reverse=True):
        seen.setdefault((x.space_type, x.locality, x.area_sqm, x.price), x)
    return list(seen.values())


def compare(rows: list[Rental], needs: PlaceNeeds, radius: int, today: date | None = None) -> list[Rental]:
    """Cheapest first, with the size check, the suspicious prices and the one best value marked.

    Best value = the most suitable type, fits the size, costs no more than the median of those that fit, and has the best
    mix of low rent, short distance and a recent advert. The plan uses only this one.
    """
    today = today or datetime.now(timezone.utc).date()
    rows = sorted(_unique(rows), key=lambda r: (r.price, r.distance_m))
    rates: dict[str, list[float]] = {}
    for x in rows:
        if x.area_sqm > 0:
            rates.setdefault(x.space_type, []).append(x.price / x.area_sqm)
    for x in rows:
        usual = rates.get(x.space_type, [])
        x.price_check = (x.area_sqm > 0 and len(usual) >= MIN_TO_COMPARE
                         and x.price / x.area_sqm < SUSPICIOUS * statistics.median(usual))
        x.size_fits = needs.max_area_sqm == 0 or needs.min_area_sqm <= x.area_sqm <= needs.max_area_sqm
    fitting = [x for x in rows if x.size_fits and not x.price_check]
    if not fitting:
        return rows
    # the type that suits the daily work best decides, a second one only when the first has nothing
    for kind in needs.space_types:
        if any(x.space_type == kind for x in fitting):
            fitting = [x for x in fitting if x.space_type == kind]
            break
    middle = statistics.median(x.price for x in fitting)

    def score(x: Rental) -> float:
        age = (today - date.fromisoformat(x.updated)).days if x.updated else 90
        return (0.6 * x.price / middle + 0.3 * x.distance_m / max(radius, 1)
                + 0.1 * min(max(age, 0), 90) / 90)

    best = min((x for x in fitting if x.price <= middle), key=score)
    best.best_value = True
    dearer = sum(x.price > best.price for x in fitting)
    parts = []
    if len(fitting) > 1:
        others = f"the other {len(fitting) - 1} that fit this idea's type and size"
        parts.append(f"lower rent than {others}" if dearer == len(fitting) - 1
                     else f"lower rent than {dearer} of {others}")
    else:
        parts.append("the only one here that fits this idea's type and size")
    parts.append(f"about {best.distance_m / 1000:.1f} km from the area")
    best.reason = "; ".join(parts)
    return rows


def rentals(db: Session, area: GeoPlace, needs: PlaceNeeds, *, refresh: bool = False) -> RentalsOut:
    """Property to rent around the area, of the types the idea needs."""
    now = datetime.now(timezone.utc)
    if not needs.needs_space or not needs.space_types:
        return RentalsOut(area_id=area.id, status="none", checked_at=now)
    found = source_for(area)
    if found is None:
        return RentalsOut(area_id=area.id, status="no_source", checked_at=now)
    portal, city = found
    types = [t for t in needs.space_types if t in portal["types"]]
    _, radius = radii(area)
    key = f"v{CACHE_VERSION} {portal['name']} {city} {','.join(types)} {area.lat:.3f},{area.lon:.3f}"
    with _lock:  # one reading at a time: they share the portal's rate limit anyway
        row, _ = openweb._cached(db, "rentals", key, 1)
        saved = row.results[0] if row is not None and row.results else None
        if saved is None or refresh or now - row.created_at > FRESH:
            db.commit()  # the connection is free while the portal answers
            data = _read(area, portal, city, types)
            if data:
                row, _ = openweb._cached(db, "rentals", key, 1)
                openweb._store(db, "rentals", key, 1, [data], row)
                db.commit()
                saved = data
    base = {"area_id": area.id, "source": portal["name"], "city": city.title(), "radius_m": radius}
    if saved is None:
        return RentalsOut(**base, status="busy", checked_at=now)
    rows = [Rental.model_validate(x) for x in saved["listings"]]
    for x in rows:
        x.distance_m = distance_m(area.lat, area.lon, x.lat, x.lon)
    return RentalsOut(
        **base, listings=compare([x for x in rows if x.distance_m <= radius], needs, radius),
        advertised=saved["advertised"], read=len(rows), more_url=saved["more_url"], checked_at=saved["checked_at"])
