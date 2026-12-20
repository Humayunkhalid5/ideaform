"""Keyless URL discovery and places, built on IdeaForm's own scraper (``research.sources``).

IdeaForm's crawler reads the pages (robots.txt, rate limits and quality checks apply as
for every page); the official APIs in ``research.sources`` only say *which* pages to read:
Wikipedia, Hacker News, GitHub and arXiv for research, Wikidata for official websites.

* **OpenStreetMap** (Nominatim/Photon + Overpass): places near the founder: coworking spaces,
  shared offices, incubators and technology parks, with address and website. Used by the
  startup launch plan ("where can I rent a desk cheaply", "which incubator is near me").

Every call is cached in ``search_cache`` (provider ``openweb`` / ``osm`` / ``wikidata``) for
``SEARCH_CACHE_TTL_HOURS``, so repeated runs cost nothing and never hammer the services.
Failures never raise: the caller gets cached results, then the curated seed URLs.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.search import SearchCache
from app.services.research import sources
from app.services.research.discovery import SearchHit, SearchProvider, record_lookups, seed_hits
from app.services.research.sources import keywords, on_topic, user_agent  # noqa: F401 - re-exported

logger = logging.getLogger(__name__)

NOMINATIM = "https://nominatim.openstreetmap.org/search"
PHOTON = "https://photon.komoot.io/api/"
# the main server and the public mirrors listed on wiki.openstreetmap.org (busy servers answer 429/502)
OVERPASS_ENDPOINTS = (  # the mirror that answered fastest in testing first
    "https://overpass.openstreetmap.fr/api/interpreter",  # OpenStreetMap France
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
OVERPASS_BUDGET_SECONDS = 100
TIMEOUT = 15
# Nominatim allows at most one request per second per application
_nominatim_lock = threading.Lock()
_nominatim_last = [0.0]


def _client() -> httpx.Client:
    return sources.make_client(timeout=TIMEOUT)  # places lookups keep their longer timeout


def _key(provider: str, query: str, n: int) -> str:
    norm = " ".join(query.lower().split())
    return hashlib.sha256(f"{provider}|{n}|{norm}".encode()).hexdigest()


def _cached(db: Session, provider: str, query: str, n: int) -> tuple[SearchCache | None, bool]:
    row = db.get(SearchCache, _key(provider, query, n))
    if row is None:
        return None, False
    ttl = timedelta(hours=get_settings().search_cache_ttl_hours)
    return row, datetime.now(timezone.utc) - row.created_at < ttl


def _store(db: Session, provider: str, query: str, n: int, payload: list[dict], row: SearchCache | None) -> None:
    if row is None:
        # another run (or the same query asked twice) may have stored this key meanwhile:
        # insert inside a savepoint and fall back to updating that row instead of failing the run
        try:
            with db.begin_nested():
                db.add(SearchCache(cache_key=_key(provider, query, n), provider=provider, query=query[:1000],
                                   results=payload))
                db.flush()
            return
        except IntegrityError:
            row = db.get(SearchCache, _key(provider, query, n), populate_existing=True)
            if row is None:
                return
    row.results = payload
    row.created_at = datetime.now(timezone.utc)
    db.flush()


# ------------------------------------------------------------------ research discovery

MAX_PARALLEL_QUERIES = 2  # research queries whose API calls run at the same time (more trips Wikipedia's 429)


class OpenWebProvider(SearchProvider):
    """Wikipedia, Hacker News, GitHub and arXiv discovery through official APIs, no key needed."""

    name = "openweb"

    def __init__(self, transport: httpx.BaseTransport | None = None, sources_: list[str] | None = None) -> None:
        self._transport = transport
        self._sources = sources_

    def _client(self) -> httpx.Client:
        return sources.make_client(self._transport)

    def search(self, db: Session, query: str, *, max_results: int, category: str | None = None) -> list[SearchHit]:
        row, fresh = _cached(db, self.name, query, max_results)
        if row is not None and fresh:
            return [SearchHit(**{**h, "origin": "cache"}) for h in row.results]
        found, counts, answered = self._discover(query, max_results)
        return self._finish(db, query, max_results, category, row, found, counts, answered)

    def _discover(self, query: str, max_results: int) -> tuple[list, dict, bool]:
        """The network half of a search (no database access, so it can run in a thread)."""
        try:
            with self._client() as client:
                return sources.search_all(client, query, max_results, self._sources)
        except Exception as exc:  # noqa: BLE001 - discovery never stops research
            logger.warning("open-web discovery failed for %r: %s", query[:80], exc)
            return [], {}, False

    def search_many(self, db: Session, queries: list[str], *, max_results: int,
                    category: str | None = None) -> list[list[SearchHit]]:
        """Several queries at once: cache reads and writes stay on this thread, the API calls of
        the queries that missed the cache run side by side. Same results as one ``search`` per
        query (each API host keeps its own interval)."""
        out: list[list[SearchHit] | None] = [None] * len(queries)
        rows: dict[int, SearchCache | None] = {}
        for i, query in enumerate(queries):
            row, fresh = _cached(db, self.name, query, max_results)
            if row is not None and fresh:
                out[i] = [SearchHit(**{**h, "origin": "cache"}) for h in row.results]
            else:
                rows[i] = row
        todo = list(rows)
        if todo:
            with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_QUERIES, len(todo)),
                                    thread_name_prefix="discover") as pool:
                found = list(pool.map(lambda i: self._discover(queries[i], max_results), todo))
            for i, (hits, counts, answered) in zip(todo, found):
                out[i] = self._finish(db, queries[i], max_results, category, rows[i], hits, counts, answered)
        return [hits or [] for hits in out]

    def _finish(self, db: Session, query: str, max_results: int, category: str | None,
                row: SearchCache | None, found: list, counts: dict, answered: bool) -> list[SearchHit]:
        record_lookups(db, counts)
        hits = [SearchHit(url=f.url, title=f.title, snippet=f.snippet, score=f.score,
                          published_date=f.published_date, origin=f.origin) for f in found]
        if hits:
            _store(db, self.name, query, max_results, [asdict(h) for h in hits], row)
            return hits
        if row is not None:
            return [SearchHit(**{**h, "origin": "stale-cache"}) for h in row.results]
        if answered:
            return []  # the services answered, nothing was about the project: add nothing
        return seed_hits(category, max_results)

    def official_website(self, db: Session, name: str) -> tuple[str, str] | None:
        """(website, source page) from Wikidata, cached; None when unknown or unreachable."""
        row, fresh = _cached(db, "wikidata", name, 1)
        if row is not None and fresh:
            return tuple(row.results[0]) if row.results else None
        try:
            with self._client() as client:
                found = sources.official_website(client, name)
        except Exception as exc:  # noqa: BLE001 - enrichment is optional
            logger.info("wikidata lookup failed for %r: %s", name, exc)
            return tuple(row.results[0]) if row is not None and row.results else None
        record_lookups(db, {"wikidata": 1})
        _store(db, "wikidata", name, 1, [list(found)] if found else [], row)
        return found


# ------------------------------------------------------------------ OpenStreetMap: places near the founder

# what the launch plan looks for, as OpenStreetMap tags
# "innovation" alone also names ordinary firms ("NexTech Innovations"), so only its centre/hub forms
INCUBATOR_NAMES = ("incubat|accelerat|startup|start-up|innovation (centre|center|hub|lab|park)|"
                   "technology park|tech park|software park|science park|launchpad")
# a regex over every object of a city times out, so each name pattern is limited to a tag key
PLACE_SELECTORS = [
    '["amenity"="coworking_space"]',
    '["office"="coworking"]',
    '["office"]["name"~"business cent(re|er)|executive suites|shared office|' + INCUBATOR_NAMES + '",i]',
    '["landuse"~"commercial|industrial"]["name"~"technology park|tech park|software park|science park",i]',
]


def _nominatim(client: httpx.Client, place: str) -> dict | None:
    with _nominatim_lock:  # Nominatim usage policy: max 1 request per second
        wait = 1.1 - (time.monotonic() - _nominatim_last[0])
        if wait > 0:
            time.sleep(wait)
        try:
            resp = client.get(NOMINATIM, params={"q": place, "format": "jsonv2", "limit": 1})
        finally:
            _nominatim_last[0] = time.monotonic()
    resp.raise_for_status()
    rows = resp.json()
    return rows[0] if rows else None


def _photon(client: httpx.Client, place: str) -> dict | None:
    """Photon geocoder (OpenStreetMap data): the best city/region match as Nominatim-shaped dict."""
    resp = client.get(PHOTON, params={"q": place, "limit": 5, "lang": "en"})
    resp.raise_for_status()
    features = resp.json().get("features") or []
    ranked = sorted(features, key=lambda f: (f.get("properties", {}).get("osm_type") != "R",
                                              f.get("properties", {}).get("type") not in ("city", "state", "county", "district")))
    for f in ranked:
        props = f.get("properties") or {}
        ext = props.get("extent")  # [min lon, max lat, max lon, min lat]
        kind = {"R": "relation", "W": "way", "N": "node"}.get(props.get("osm_type"), "")
        if kind == "relation" or ext:
            box = [str(ext[3]), str(ext[1]), str(ext[0]), str(ext[2])] if ext else None
            return {"osm_type": kind, "osm_id": props.get("osm_id"), "boundingbox": box}
    return None


def geocode(client: httpx.Client, place: str) -> dict | None:
    for fn in (_photon, _nominatim):
        try:
            geo = fn(client, place)
        except Exception as exc:  # noqa: BLE001 - try the next geocoder
            logger.info("%s geocoding failed for %r: %s", fn.__name__, place, exc)
            continue
        if geo:
            return geo
    return None


def _area_filter(geo: dict) -> tuple[str, str]:
    """The place's bounding box (fast), else an Overpass area for its relation."""
    if geo.get("boundingbox"):
        south, north, west, east = (float(x) for x in geo["boundingbox"])
        return "", f"({south},{west},{north},{east})"
    return f"area(id:{3600000000 + int(geo['osm_id'])})->.a;", "(area.a)"


def _overpass(client: httpx.Client, query: str) -> list[dict]:
    """Run the query on the first server that answers within the time budget."""
    started, last = time.monotonic(), "no server tried"
    for url in OVERPASS_ENDPOINTS:
        left = OVERPASS_BUDGET_SECONDS - (time.monotonic() - started)
        if left < 5:
            break
        try:
            resp = client.post(url, data={"data": query}, timeout=min(35.0, left))
            resp.raise_for_status()
            data = resp.json()
            if not data.get("elements") and "error" in str(data.get("remark", "")).lower():
                raise RuntimeError("query failed on the server")  # HTTP 200 with a runtime error inside
            return data.get("elements", [])
        except Exception as exc:  # noqa: BLE001 - busy or unreachable: try the next mirror
            last = f"{url.split('/')[2]}: {type(exc).__name__}"
            logger.info("overpass %s", last)
    raise RuntimeError(f"no Overpass server answered ({last})")


def _address(tags: dict) -> str:
    parts = [tags.get("addr:housenumber", ""), tags.get("addr:street", ""), tags.get("addr:suburb", ""),
             tags.get("addr:city", "")]
    return ", ".join(p for p in (" ".join(parts[:2]).strip(), *parts[2:]) if p)


def local_places(db: Session, place: str, *, limit: int = 12,
                 transport: httpx.BaseTransport | None = None) -> list[dict]:
    """Coworking spaces, shared offices, incubators and tech parks mapped in OpenStreetMap.

    Returns dicts ``{kind, name, address, website, osm_url}``: real, mapped places only.
    An empty list when the place is unknown or the services are unreachable.
    """
    place = (place or "").strip()
    if not place:
        return []
    row, fresh = _cached(db, "osm", place, limit)
    if row is not None and fresh:
        return list(row.results)
    try:
        client = httpx.Client(transport=transport, timeout=40) if transport else _client()
        with client:
            geo = geocode(client, place)
            if not geo or not (geo.get("boundingbox") or geo.get("osm_id")):
                return []
            prefix, where = _area_filter(geo)
            selectors = "".join(f"nwr{sel}{where};" for sel in PLACE_SELECTORS)
            query = f"[out:json][timeout:25];{prefix}({selectors});out center tags 80;"
            elements = _overpass(client, query)
    except Exception as exc:  # noqa: BLE001 - a launch plan without places is still a plan
        logger.warning("OpenStreetMap lookup failed for %r: %s", place, exc)
        return list(row.results) if row is not None else []

    incubator = re.compile(INCUBATOR_NAMES, re.I)
    out: list[dict] = []
    seen: set[str] = set()
    for el in elements:
        tags = el.get("tags") or {}
        name = (tags.get("name:en") or tags.get("name") or "").strip()
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        kind = "incubator" if incubator.search(name) else "workspace"
        out.append({
            "kind": kind,
            "name": name[:120],
            "address": _address(tags)[:200],
            "website": (tags.get("website") or tags.get("contact:website") or "")[:300],
            "osm_url": f"https://www.openstreetmap.org/{el.get('type', 'node')}/{el.get('id')}",
        })
    # places with a website and an address first: the founder can act on them
    out.sort(key=lambda p: (not p["website"], not p["address"], p["kind"] != "incubator"))
    out = out[:limit]
    _store(db, "osm", place, limit, out, row)
    return out
