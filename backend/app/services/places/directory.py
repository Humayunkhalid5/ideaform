"""Workspaces and incubators read from their operators' own sites.

Open maps miss many of them (in Lahore most coworking branches are not mapped), so this step
reads the operators' official location pages, listed in ``directory.json``. The file only says
*where to look*. Name, address and offer come from the page as it is today; a page that no
longer states an address, or no longer mentions the place, produces no listing.

The position is the pin of the map embedded in the page, else the page's address geocoded on
OpenStreetMap data, and is marked as approximate because neither is a surveyed point.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from app.schemas.places import GeoPlace
from app.services.places import classify, geocoder, website
from app.services.research import openweb

logger = logging.getLogger(__name__)

CITY_REACH_M = 45_000
SECTOR_REACH_M = 3_000  # a street of the same name farther from its sector is another street
_AREA_KINDS = {"district", "locality", "city", "county", "state", "suburb", "neighbourhood", "quarter", "residential",
               "city_district", "town", "village", "postcode", "municipality", "state_district"}
MAX_BRANCHES = 10  # pages per operator and city

_STREET = re.compile(
    r"\b(?:road|rd|street|st|boulevard|blvd|avenue|ave|block|phase|sector|plot|floor|plaza|tower|towers|building|"
    r"highway|shahrah|town|commercial area|gulberg|dha|clifton|[ef]-\d{1,2})\b", re.I)
_NOT_ADDRESS = re.compile(
    r"\b(?:is|are|our|we|you|your|offers?|with|that|connects?|located|explore|discover|where|whether|coworking|"
    r"workspaces?|offices?|copyright|startup|yes|reserved)\b|[?!@]", re.I)
_LINK_NOISE = re.compile(r"\b(?:view|more|details?|explore|book|tour|learn|visit|read|see|now|location|"
                         r"co-?working|spaces?|office|at|in)\b", re.I)
_ROAD = re.compile(r"((?:[A-Z][\w.'’-]* ?){1,4}(?:Road|Rd|Street|St|Boulevard|Blvd|Avenue|Ave)\b)")
_PIN = re.compile(r"!2d(-?\d+\.\d+)!3d(-?\d+\.\d+)")


@dataclass
class Found:
    name: str
    category: str
    kind: str
    address: str
    lat: float
    lon: float
    url: str
    snippet: str
    offers_rent: bool
    address_source: str = "listed"


@lru_cache
def _data() -> dict:
    return json.loads(Path(__file__).with_name("directory.json").read_text(encoding="utf-8"))


def _is_prose(text: str) -> bool:
    """Addresses are names and numbers; a sentence is mostly lower-case words."""
    words = re.findall(r"[A-Za-z]{3,}", text)
    return sum(w.islower() for w in words) > len(words) * 0.4


def page_city(blocks: list[str]) -> str | None:
    """The city a page talks about most: operators link branches of every city from each page."""
    text = " ".join(blocks).lower()
    count = {c: len(re.findall(rf"\b{c}\b", text)) for c in _data()["cities"]}
    top = max(count, key=lambda c: count[c])
    return top if count[top] and list(count.values()).count(count[top]) == 1 else None


def page_address(blocks: list[str], city: str, repeated: set[str] = frozenset(), branch: str = "") -> str | None:
    """The block of the page that reads most like a street address, as it is written.

    ``repeated`` holds blocks that other branches' pages carry too (a head office in the
    footer): those are this branch's address only when they carry its name ("Vogue Towers").
    """
    best: tuple[int, str] | None = None
    for block in blocks:
        if block in repeated and not (branch and branch.lower() in block.lower()):
            continue
        text = re.sub(r"^\W*(?:address|location|pin)\b\W*", "", block.replace("\u200b", ""), flags=re.I).strip(" .,")
        if not 10 <= len(text) <= 130 or _NOT_ADDRESS.search(text) or not _STREET.search(text) or _is_prose(text):
            continue
        if "," not in text and not re.search(r"\d", text):
            continue
        score = len(_STREET.findall(text)) + 2 * bool(_ROAD.search(text))
        if best is None or score > best[0]:
            best = (score, text)
    if best is None:
        return None
    return best[1] if city.lower() in best[1].lower() else f"{best[1]}, {city.title()}"


def branch_name(operator: str, link_text: str, url: str, city: str) -> str:
    """"COLABS Johar Town": the operator plus the branch as its own link names it."""
    def tidy(text: str) -> str:
        text = re.sub(rf"{re.escape(operator)}|\||\b{re.escape(city)}\b", " ", _LINK_NOISE.sub(" ", text), flags=re.I)
        return " ".join(text.split()).strip(" -–:,")

    label = tidy(link_text)
    if not 3 <= len(label) <= 40:
        label = tidy(urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")).title()
    if label.isupper():
        label = label.title()
    return f"{operator} {label}".strip()


def _sector(address: str, city: str) -> str:
    """The sector or scheme an address names: "Gulberg III", "DHA Phase 6", "Lake City"."""
    parts = [p.strip() for p in address.split(",") if p.strip()]
    known = next((p for p in parts if re.search(r"gulberg|dha|phase|clifton|\btown\b|sector", p, re.I)), "")
    if known:
        return known
    rest = [p for p in parts if p.lower() not in (city, "pakistan") and not _ROAD.search(p) and not re.search(r"\d", p)]
    return rest[-1] if rest else ""


def _queries(address: str, branch: str, city: str) -> list[str]:
    """What to look up, most likely match first: the street in its sector, the street, the branch's
    own name, the whole address. Few, because each one costs a second (Nominatim's limit)."""
    parts = [p.strip() for p in address.split(",") if p.strip()]
    sector = _sector(address, city)
    road = _ROAD.search(address)
    out: list[str] = []
    if road:
        out += [f"{road[1].strip()}, {sector}, {city}" if sector and sector not in road[1] else "", f"{road[1].strip()}, {city}"]
    out += [f"{branch}, {city}" if branch else "", address]
    if not sector:
        out += [", ".join(parts[i:]) for i in range(1, len(parts))]
    seen: set[str] = set()
    return [q for q in out if q and q.lower() != city and not (q.lower() in seen or seen.add(q.lower()))][:3]


def _locate(address: str, city: str, branch: str = "") -> GeoPlace | None:
    """The mapped street of an address near its city, else its sector."""
    centre = _data()["cities"][city]
    fallback = None
    sector = _sector(address, city)
    anchor = None
    if sector:
        named = re.search(r"(?:gulberg|dha phase|clifton|[a-z]+ town)(?: [ivx\d]+)?\b.*", sector, re.I)
        name = named[0] if named else sector
        broader = re.sub(r"\s+(?:[ivx]+|\d+)$", "", name, flags=re.I)
        for wanted in dict.fromkeys((name, broader)):  # "Gulberg II", else "Gulberg"
            try:
                near_by = geocoder.lookup(f"{wanted}, {city}", (centre[0], centre[1]))
            except geocoder.GeocoderDown:
                return None
            anchor = next((p for p in near_by if p.kind in _AREA_KINDS and p.kind != "city"
                           and _apart(centre, (p.lat, p.lon)) <= CITY_REACH_M), None)
            if anchor:
                break
        fallback = anchor
        if anchor is None and re.search(r"\bmain\b", address, re.I):
            return None  # every scheme has a "Main Boulevard": without its sector, any of them would match
    for query in _queries(address, branch, city):
        try:
            places = geocoder.lookup(query, (centre[0], centre[1]))
        except geocoder.GeocoderDown:
            return fallback
        for p in places:
            if _apart(centre, (p.lat, p.lon)) > CITY_REACH_M or not _shares_word(query, p.label, city):
                continue
            if anchor and _apart((anchor.lat, anchor.lon), (p.lat, p.lon)) > SECTOR_REACH_M:
                continue
            if p.kind not in _AREA_KINDS:
                return p
            fallback = fallback or (p if p.kind != "city" else None)
    return fallback


def _apart(a, b) -> int:
    from app.services.places.ecosystem import distance_m

    return distance_m(a[0], a[1], b[0], b[1])


def _shares_word(query: str, label: str, city: str) -> bool:
    words = {w for w in re.findall(r"[a-z0-9]{3,}", query.lower())} - {city, "road", "block", "pakistan", "main", "the"}
    return any(w in label.lower() for w in words)


def _branch(entry: dict, city: str, link_text: str, page: tuple, repeated: set[str]) -> Found | None:
    final, blocks, _, body = page
    operator = entry["operator"]
    if operator.lower() not in " ".join(blocks).lower():
        return None
    own = [b for b in blocks if b not in repeated] or blocks
    if page_city(own) != city:
        return None
    proof = classify.best_sentence(own, entry["category"], entry["kind"], operator, {city})
    if not proof:
        return None
    name = branch_name(operator, link_text, final, city)
    label = name.removeprefix(operator).strip()
    address = page_address(blocks, city, repeated, label)
    pin = _PIN.search(body)
    spot = (float(pin[2]), float(pin[1])) if pin else None
    if spot and _apart(_data()["cities"][city], spot) > CITY_REACH_M:
        spot = None
    source = "listed"
    if spot is None and address:
        at = _locate(address, city, label)
        spot = (at.lat, at.lon) if at else None
    elif spot and not address:  # a map on the page but no written address: the address at its pin
        from app.services.places.ecosystem import build_address

        with openweb._client() as client:
            mapped = build_address({}, geocoder.point_address(client, *spot))
        address, source = mapped if mapped else (None, "mapped")
    if spot is None or not address:
        return None
    return Found(name, entry["category"], entry["kind"], address, spot[0], spot[1], final, proof[0], proof[1], source)


def _operator(entry: dict, city: str) -> list[Found]:
    index = website._read(entry["index"][city])
    if index is None:
        return []
    pattern = re.compile(entry["link"].replace("{city}", city), re.I)
    others = [c for c in _data()["cities"] if c != city]
    links: dict[str, str] = {}
    for href, text in index[2]:
        url = urljoin(index[0], href).split("#")[0]
        if urlsplit(url).hostname != urlsplit(index[0]).hostname or not pattern.search(urlsplit(url).path):
            continue
        if any(c in f"{url} {text}".lower() for c in others):
            continue
        if url not in links or len(links[url]) < len(text) <= 60:
            links[url] = text
    pages = {url: website._read(url, raw=True) for url in list(links)[:MAX_BRANCHES]}
    read = {url: page for url, page in pages.items() if page}
    count = Counter(b for page in read.values() for b in set(page[1]))
    repeated = {b for b, n in count.items() if n >= max(2, len(read) // 2 + 1)} if len(read) > 1 else set()
    found = (_branch(entry, city, links[url], page, repeated) for url, page in read.items())
    return [f for f in found if f]


def _single(entry: dict) -> list[Found]:
    page = website._read(entry["url"])
    if page is None:
        return []
    final, blocks, _ = page
    housed = next((b for b in blocks if entry["housed"].lower() in b.lower() and not classify.NOISE.search(b)), None)
    if housed is None:  # the page no longer says where it is
        return []
    proof = classify.best_sentence(blocks, entry["category"], entry["kind"], entry["name"], {entry["city"]})
    located = _locate(entry["find"], entry["city"])
    if located is None:
        return []
    # street and sector of the mapped place, without its state, country and tax divisions
    parts = [p for p in located.label.split(", ")[:-2] if p.lower() != entry["housed"].lower() and "Tehsil" not in p]
    if entry["city"] not in ", ".join(parts).lower():
        parts.append(entry["city"].title())
    written = page_address(blocks, entry["city"])  # the page's own words beat the map's divisions
    street = written if written else ", ".join(parts)
    address = street if entry["housed"].lower() in street.lower() else f"{entry['housed']}, {street}"
    snippet = housed if not proof or proof[0] == housed else f"{housed} … {proof[0]}"
    return [Found(entry["name"], entry["category"], entry["kind"], address[:260], located.lat, located.lon,
                  final, snippet[:420], False)]


# one pool and one job per page for the whole process: areas of the same city share the reading
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="place-directory")
_running: dict[str, Future] = {}
_running_lock = threading.Lock()


def near(lat: float, lon: float, seconds: float) -> tuple[list[Found], bool]:
    """Everything the official pages state for the cities in reach; and whether all pages were read in time.

    Work that is not ready in time goes on in the background and is remembered, so the next
    request finds it.
    """
    data = _data()
    cities = [c for c, at in data["cities"].items() if _apart(at, (lat, lon)) <= CITY_REACH_M]
    jobs = {f"d|{e['operator']}|{c}": (_operator, (e, c)) for c in cities for e in data["branches"] if c in e["index"]}
    jobs |= {f"d|{e['name']}": (_single, (e,)) for e in data["pages"] if e["city"] in cities}

    def run(key: str, fn, args) -> list[Found]:
        found = fn(*args)
        if found:
            geocoder.memory.put(key, found)
        with _running_lock:
            _running.pop(key, None)
        return found

    out: list[Found] = []
    todo = {}
    for key, (fn, args) in jobs.items():
        known = geocoder.memory.get(key)
        if known is not None:
            out += known
        else:
            with _running_lock:
                job = _running.get(key)
                if job is None or job.done():
                    job = _running[key] = _pool.submit(run, key, fn, args)
            todo[job] = key
    done, late = wait(todo, timeout=seconds)
    for future in done:
        try:
            out += future.result()
        except Exception as exc:  # noqa: BLE001 - one changed site never loses the others
            logger.info("directory %s failed: %s", todo[future], type(exc).__name__)
    logger.info("directory: %s places from %s sources, %s late", len(out), len(jobs), len(late))
    return out, not late
