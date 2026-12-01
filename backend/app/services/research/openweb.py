"""Keyless URL discovery: open, official APIs instead of a paid search key.

IdeaForm's own crawler reads the pages (robots.txt, rate limits and quality checks
apply as for every page); these APIs only say *which* pages to read:

* **Wikipedia** (MediaWiki search API): encyclopaedic background on the idea's subject,
  market and regulation. Licence CC BY-SA, attributed by the crawler's adapter.
* **Hacker News** (Algolia search API): founders' and builders' write-ups, launch posts and
  the articles people discuss, i.e. real-world experience with similar products.
* **OpenStreetMap** (Nominatim + Overpass): places near the founder: coworking spaces,
  shared offices, incubators and technology parks, with address and website. Used by the
  startup launch plan ("where can I rent a desk cheaply", "which incubator is near me").

Every call is cached in ``search_cache`` (provider ``openweb`` / ``osm``) for the Tavily TTL,
so repeated runs cost nothing and never hammer the services. Failures never raise: the
caller gets cached results, then the curated seed URLs.

Reddit and Google are deliberately not used: their terms forbid automated access without
an agreement, and scraping their HTML would need bot-detection workarounds.
"""

from __future__ import annotations

import hashlib
import html
import logging
import re
import threading
import time
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.search import SearchCache
from app.services.knowledge.focus import terms_of
from app.services.research.discovery import SearchHit, SearchProvider, seed_hits

logger = logging.getLogger(__name__)

WIKI_API = "https://en.wikipedia.org/w/api.php"
HN_API = "https://hn.algolia.com/api/v1/search"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
PHOTON = "https://photon.komoot.io/api/"
# the main server and the public mirrors listed on wiki.openstreetmap.org (busy servers answer 429/502)
OVERPASS_ENDPOINTS = (  # the mirror that answered fastest in testing first
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)
OVERPASS_BUDGET_SECONDS = 100
TIMEOUT = 15
_TAG = re.compile(r"<[^>]+>")
# Nominatim allows at most one request per second per application
_nominatim_lock = threading.Lock()
_nominatim_last = [0.0]


def user_agent() -> str:
    """API lookups, not crawling: a descriptive agent (Overpass refuses "Bot" agents)."""
    contact = get_settings().scraper_contact
    return "IdeaForm/1.0 (startup idea analysis; open-data lookups)" + (f" contact: {contact}" if contact else "")


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, headers={"User-Agent": user_agent()}, follow_redirects=True)


def _clean(text: str) -> str:
    return " ".join(html.unescape(_TAG.sub("", text or "")).split())


def keywords(query: str, limit: int = 6) -> list[str]:
    """The meaningful words of a planner query, as written ("pickup", "allergen", "lahore")."""
    seen: list[str] = []
    for word in re.findall(r"[A-Za-z][A-Za-z0-9+#-]{2,}", query):
        low = word.lower()
        if terms_of(low) and low not in seen:
            seen.append(low)
    return seen[:limit]


def _key(provider: str, query: str, n: int) -> str:
    norm = " ".join(query.lower().split())
    return hashlib.sha256(f"{provider}|{n}|{norm}".encode()).hexdigest()


def _cached(db: Session, provider: str, query: str, n: int) -> tuple[SearchCache | None, bool]:
    row = db.get(SearchCache, _key(provider, query, n))
    if row is None:
        return None, False
    ttl = timedelta(hours=get_settings().tavily_cache_ttl_hours)
    return row, datetime.now(timezone.utc) - row.created_at < ttl


def _store(db: Session, provider: str, query: str, n: int, payload: list[dict], row: SearchCache | None) -> None:
    if row is None:
        db.add(SearchCache(cache_key=_key(provider, query, n), provider=provider, query=query[:1000],
                           results=payload))
    else:
        row.results = payload
        row.created_at = datetime.now(timezone.utc)
    db.flush()


# ------------------------------------------------------------------ Wikipedia and Hacker News


# words the research planner adds to every query ("... market size demand growth trends"):
# they say what to look for, not what the project is about, so they do not count as a match
INTENT_WORDS = frozenset(
    """market size demand growth trend trends competitor competitors alternative alternatives similar
    pricing price revenue model subscription commission cost costs budget team hiring regulation
    compliance risk risks failure reason reasons case study studies implementation architecture
    technology infrastructure integration operations scale step steps how register""".split()
)


def on_topic(text: str, words: list[str]) -> bool:
    """Does a title (+ intro) share enough of the query's key terms to be worth crawling?

    The search APIs match loosely ("barber shop booking market" finds an insurance company
    that mentions a market), so a hit must contain the subject word or two of the terms."""
    need = terms_of(" ".join(w for w in words if w not in INTENT_WORDS)) or terms_of(" ".join(words))
    if not need:
        return True
    have = set(terms_of(text))
    return need[0] in have or len(have & set(need)) >= min(2, len(need))


def wikipedia(client: httpx.Client, words: list[str], limit: int) -> list[SearchHit]:
    """On-topic articles: the full query first, then fewer words down to the subject alone."""
    out: list[SearchHit] = []
    seen: set[str] = set()
    for size in sorted({min(s, len(words)) for s in (len(words), 3, 2)} - {0}, reverse=True):
        resp = client.get(WIKI_API, params={
            "action": "query", "list": "search", "srsearch": " ".join(words[:size]), "srlimit": limit * 2,
            "srnamespace": 0, "format": "json", "srprop": "snippet",
        })
        resp.raise_for_status()
        rows = [r for r in resp.json().get("query", {}).get("search", []) if r["title"] not in seen]
        if not rows:
            continue
        intros = _intros(client, [r["title"] for r in rows])
        for r in rows:
            seen.add(r["title"])
            text = intros.get(r["title"]) or _clean(r.get("snippet", ""))
            if not on_topic(f"{r['title']} {text[:600]}", words):
                continue
            out.append(SearchHit(
                url=f"https://en.wikipedia.org/wiki/{quote(r['title'].replace(' ', '_'))}",
                title=r["title"], snippet=text[:900], score=1.0 - len(out) / (limit * 2),
                origin="wikipedia",
            ))
        if len(out) >= limit:
            break
    return out[:limit]


def _intros(client: httpx.Client, titles: list[str]) -> dict[str, str]:
    """The plain-text lead section of each article, in one request (search snippets are ~30 words)."""
    try:
        resp = client.get(WIKI_API, params={
            "action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1, "exlimit": "max",
            "titles": "|".join(titles[:20]), "format": "json", "redirects": 1,
        })
        resp.raise_for_status()
        pages = resp.json().get("query", {}).get("pages", {})
    except Exception as exc:  # noqa: BLE001 - the short snippet is still usable
        logger.info("wikipedia extracts failed: %s", exc)
        return {}
    return {pg.get("title", ""): " ".join((pg.get("extract") or "").split()) for pg in pages.values()}


def hackernews(client: httpx.Client, words: list[str], limit: int) -> list[SearchHit]:
    """Stories about the query; every word optional so the best partial matches still rank."""
    if not words:
        return []
    resp = client.get(HN_API, params={
        "query": " ".join(words), "tags": "story", "hitsPerPage": limit * 2,
        "optionalWords": " ".join(words), "numericFilters": "points>5",
    })
    resp.raise_for_status()
    out: list[SearchHit] = []
    for i, r in enumerate(resp.json().get("hits", [])):
        title = (r.get("title") or "").strip()
        if not title or not on_topic(title, words):
            continue
        url = r.get("url") or f"https://news.ycombinator.com/item?id={r.get('objectID')}"
        out.append(SearchHit(url=url, title=title, snippet="", score=0.8 - i / (limit * 4),
                             published_date=(r.get("created_at") or "")[:10] or None,
                             origin="hackernews"))
        if len(out) >= limit:
            break
    return out


class OpenWebProvider(SearchProvider):
    """Wikipedia + Hacker News discovery, no API key needed."""

    name = "openweb"

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport

    def _client(self) -> httpx.Client:
        if self._transport is None:
            return _client()
        return httpx.Client(transport=self._transport, timeout=TIMEOUT)

    def search(self, db: Session, query: str, *, max_results: int, category: str | None = None) -> list[SearchHit]:
        row, fresh = _cached(db, self.name, query, max_results)
        if row is not None and fresh:
            return [SearchHit(**{**h, "origin": "cache"}) for h in row.results]
        words = keywords(query)
        hits: list[SearchHit] = []
        answered = False
        try:
            with self._client() as client:
                half = max(2, (max_results + 1) // 2)
                wiki, ok_wiki = _safe(wikipedia, client, words, half)
                news, ok_news = _safe(hackernews, client, words, half)
                answered = ok_wiki or ok_news
            # alternate the two sources so neither crowds out the other
            for pair in zip(wiki + [None] * len(news), news + [None] * len(wiki)):
                hits += [h for h in pair if h is not None]
        except Exception as exc:  # noqa: BLE001 - discovery never stops research
            logger.warning("open-web discovery failed for %r: %s", query[:80], exc)
        seen: set[str] = set()
        hits = [h for h in hits if not (h.url in seen or seen.add(h.url))][:max_results]
        if hits:
            _store(db, self.name, query, max_results, [asdict(h) for h in hits], row)
            return hits
        if row is not None:
            return [SearchHit(**{**h, "origin": "stale-cache"}) for h in row.results]
        if answered:
            return []  # the services answered, nothing was about the project: add nothing
        return seed_hits(category, max_results)


def _safe(fn, client, words, limit) -> tuple[list[SearchHit], bool]:
    """(hits, answered): a source failing leaves the other."""
    try:
        return fn(client, words, limit), True
    except Exception as exc:  # noqa: BLE001
        logger.info("%s search failed: %s", fn.__name__, exc)
        return [], False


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
            return resp.json().get("elements", [])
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
