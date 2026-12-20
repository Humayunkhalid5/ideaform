"""IdeaForm's own web-discovery scraper: open, official APIs only, no paid search key.

Each source is an official, documented API whose terms allow automated use. The APIs
only say *which* pages are worth reading; IdeaForm's crawler then fetches those pages
through the robots.txt / rate-limit / quality guard like every other page.

=================  ==========================================  ===============================
Source             API (terms)                                  What it adds
=================  ==========================================  ===============================
``wikipedia``      MediaWiki Action API (Wikimedia API          Background on the subject,
                   etiquette: descriptive User-Agent with a     market, regulation. CC BY-SA.
                   contact, serial requests)
``hackernews``     HN Search by Algolia (public, no key)        Founders' write-ups, launches,
                                                                real-world experience.
``github``         GitHub REST search (unauthenticated:         Open-source alternatives and
                   10 searches/minute)                          competitors (README is read).
``arxiv``          arXiv API (export.arxiv.org, at most one     Studies and case studies; the
                   request every 3 seconds)                     abstract page is read.
``wikidata``       Wikidata API (CC0)                           A company's official website
                                                                (property P856).
=================  ==========================================  ===============================

Google, Bing, DuckDuckGo, Reddit and Stack Overflow are deliberately not used: their
terms or robots.txt forbid automated access without an agreement.

Politeness: one shared HTTP client per call site with an honest User-Agent (plus the
``SCRAPER_CONTACT`` from settings), a minimum interval per API host, and a cool-down when
an API answers 403/429 (``Retry-After`` honoured), so a busy service is left alone for
the rest of the run instead of being retried.

Run it by hand (no database needed)::

    cd backend
    .venv\\Scripts\\python -m app.services.research.cli "coffee pickup app" --fetch
"""

from __future__ import annotations

import html
import logging
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from typing import Callable
from urllib.parse import quote, urlparse

import httpx

from app.config import get_settings
from app.services.knowledge.focus import terms_of

logger = logging.getLogger(__name__)

WIKI_API = "https://en.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
HN_API = "https://hn.algolia.com/api/v1/search"
GITHUB_API = "https://api.github.com/search/repositories"
ARXIV_API = "https://export.arxiv.org/api/query"
TIMEOUT = 15

ALL_SOURCES = ("wikipedia", "hackernews", "github", "arxiv")
DEFAULT_SOURCES = "wikipedia,hackernews,github"  # arXiv is opt-in: some networks get 403 from its API

# minimum seconds between two requests to the same API host (each API's published limit, rounded up)
MIN_INTERVAL = {
    "en.wikipedia.org": 0.5,
    "www.wikidata.org": 0.5,
    "hn.algolia.com": 0.5,
    "api.github.com": 6.5,  # 10 unauthenticated searches per minute
    "export.arxiv.org": 3.1,  # "no more than one request every three seconds"
}
COOL_DOWN_SECONDS = 600  # after a 403/429 without Retry-After

_lock = threading.Lock()
_last_call: dict[str, float] = {}
_cool_until: dict[str, float] = {}
_sleep = time.sleep  # replaced in tests


def user_agent() -> str:
    """API lookups, not crawling: a descriptive agent (Overpass refuses "Bot" agents)."""
    # Wikimedia's User-Agent policy refuses (403) an agent with no URL or contact, which made
    # Wikipedia, the main open source, skip every run; the agent names where the policy is kept.
    contact = get_settings().scraper_contact
    return ("IdeaForm/1.0 (startup idea analysis; open-data lookups; "
            "follows https://www.mediawiki.org/wiki/API:Etiquette)") + (f" contact: {contact}" if contact else "")


def make_client(transport: httpx.BaseTransport | None = None, timeout: float | None = None) -> httpx.Client:
    if timeout is None:  # each API request gets the per-source budget (SEARCH_SOURCE_TIMEOUT_SECONDS)
        budget = get_settings().search_source_timeout_seconds
        timeout = min(TIMEOUT, budget) if budget and budget > 0 else TIMEOUT
    return httpx.Client(timeout=timeout, transport=transport, follow_redirects=True,
                        headers={"User-Agent": user_agent()})


class SourceBusy(RuntimeError):
    """The API asked us to slow down; the source is skipped until its cool-down ends."""


def polite_get(client: httpx.Client, url: str, *, _retried: bool = False, **kwargs) -> httpx.Response:
    """GET with the per-host interval and cool-down applied; raises for HTTP errors.

    With ``SEARCH_SOURCE_MAX_WAIT_SECONDS`` set, a short cool-down (an API's 429 with a small
    Retry-After) is waited out and the request is made once more, so a brief rate limit does not
    drop the source from every query; a longer one skips the source as before.
    """
    host = urlparse(url).hostname or ""
    settings = get_settings()
    max_wait = settings.search_source_max_wait_seconds
    limited = bool(max_wait and max_wait > 0)
    # a short 429 pause (Wikipedia asks for ~8 s) is worth waiting for; a slow rate-limit queue is not
    max_cool = max(max_wait, settings.search_source_max_cooldown_seconds) if limited else 0
    with _lock:
        now = time.monotonic()
        cooling = _cool_until.get(host, 0) - now
        if cooling > 0 and (not limited or cooling > max_cool):
            raise SourceBusy(f"{host} is cooling down")
        slot = _last_call.get(host, -1e9) + MIN_INTERVAL.get(host, 1.0) - now
        wait = max(cooling, slot, 0.0)
        if limited and slot > max_wait:
            # its next slot is too far away: leave this source out of the query instead of waiting
            raise SourceBusy(f"{host} has no free slot for {int(wait)} s")
        _last_call[host] = now + max(wait, 0)
    if wait > 0:
        _sleep(wait)
    resp = client.get(url, **kwargs)
    if resp.status_code in (403, 429):
        retry = resp.headers.get("Retry-After", "")
        reset = resp.headers.get("X-RateLimit-Reset", "")
        pause = float(retry) if retry.isdigit() else (
            max(float(reset) - time.time(), 1.0) if reset.isdigit() else COOL_DOWN_SECONDS)
        with _lock:
            _cool_until[host] = max(_cool_until.get(host, 0), time.monotonic() + min(pause, 3600))
        if limited and not _retried and pause <= max_cool:
            return polite_get(client, url, _retried=True, **kwargs)
        raise SourceBusy(f"{host} answered {resp.status_code}; pausing {int(pause)} s")
    resp.raise_for_status()
    return resp


def reset_politeness() -> None:
    """Forget intervals and cool-downs (tests)."""
    with _lock:
        _last_call.clear()
        _cool_until.clear()
        _github_memo.clear()


# ------------------------------------------------------------------ helpers

_TAG = re.compile(r"<[^>]+>")


@dataclass
class Found:
    url: str
    title: str
    snippet: str = ""
    score: float = 0.0
    published_date: str | None = None
    origin: str = ""


def clean(text: str) -> str:
    return " ".join(html.unescape(_TAG.sub("", text or "")).split())


def keywords(query: str, limit: int = 6) -> list[str]:
    """The meaningful words of a planner query, as written ("pickup", "allergen", "lahore")."""
    seen: list[str] = []
    for word in re.findall(r"[A-Za-z][A-Za-z0-9+#-]{2,}", query):
        low = word.lower()
        if terms_of(low) and low not in seen:
            seen.append(low)
    return seen[:limit]


# words the research planner adds to every query ("... market size demand growth trends"):
# they say what to look for, not what the project is about, so they do not count as a match
INTENT_WORDS = frozenset(
    """market size demand growth trend trends competitor competitors alternative alternatives similar
    pricing price revenue model subscription commission cost costs budget team hiring regulation
    compliance risk risks failure reason reasons case study studies implementation architecture
    technology infrastructure integration operations scale step steps how register""".split()
)


def subject_words(words: list[str]) -> list[str]:
    return [w for w in words if w not in INTENT_WORDS] or words


def on_topic(text: str, words: list[str]) -> bool:
    """Does a title (+ intro) share enough of the query's key terms to be worth crawling?

    The search APIs match loosely ("barber shop booking market" finds an insurance company
    that mentions a market), so a hit must contain the subject word or two of the terms."""
    need = terms_of(" ".join(w for w in words if w not in INTENT_WORDS)) or terms_of(" ".join(words))
    if not need:
        return True
    have = set(terms_of(text))
    return need[0] in have or len(have & set(need)) >= min(2, len(need))


def _covers(text: str, subject: list[str]) -> bool:
    """Stricter than ``on_topic``: two subject terms (or the only one) must appear."""
    need = terms_of(" ".join(subject))
    if not need:
        return True
    return len(set(terms_of(text)) & set(need)) >= min(2, len(need))


# ------------------------------------------------------------------ Wikipedia


def wikipedia(client: httpx.Client, words: list[str], limit: int) -> list[Found]:
    """On-topic articles: the full query first, then fewer words down to the subject alone."""
    out: list[Found] = []
    seen: set[str] = set()
    for size in sorted({min(s, len(words)) for s in (len(words), 3, 2)} - {0}, reverse=True):
        resp = polite_get(client, WIKI_API, params={
            "action": "query", "list": "search", "srsearch": " ".join(words[:size]), "srlimit": limit * 2,
            "srnamespace": 0, "format": "json", "srprop": "snippet",
        })
        rows = [r for r in resp.json().get("query", {}).get("search", []) if r["title"] not in seen]
        if not rows:
            continue
        intros = _intros(client, [r["title"] for r in rows])
        for r in rows:
            seen.add(r["title"])
            text = intros.get(r["title"]) or clean(r.get("snippet", ""))
            # "Agriculture in Pakistan", "Healthcare in Pakistan": the country's own overview of
            # the sector is the most authentic local source, so it is kept and ranked first
            local = _place_overview(r["title"], words)
            if not local and not on_topic(f"{r['title']} {text[:600]}", words):
                continue
            found = Found(
                url=f"https://en.wikipedia.org/wiki/{quote(r['title'].replace(' ', '_'))}",
                title=r["title"], snippet=text[:900],
                score=1.0 if local else 1.0 - (len(out) + 1) / (limit * 2), origin="wikipedia",
            )
            if local:
                out.insert(0, found)
            else:
                out.append(found)
        if len(out) >= limit:
            break
    return out[:limit]


class _SectorHints:
    """Everyday words in an idea -> the sector names Wikipedia's country overviews use."""

    MAP = {
        "agriculture": "farm farmer vegetable crop harvest mandi fruit dairy livestock grain seed fertiliser",
        "health healthcare medicine": "clinic patient doctor hospital pharmacy medical nurse appointment",
        "education": "school student tutor teacher university college course learning",
        "transport": "delivery rickshaw ride taxi logistics courier truck bus",
        "retail": "shop grocery store kiryana market seller",
        "banking finance": "bank loan payment wallet microfinance credit remittance",
        "tourism": "hotel travel tourist booking",
        "telecommunications internet": "mobile app smartphone internet sms whatsapp",
        "cuisine food": "restaurant food cafe meal kitchen",
        "textile": "garment clothing fabric textile tailor",
    }

    def __init__(self) -> None:
        self._by_word: dict[str, set[str]] = {}
        for sectors, everyday in self.MAP.items():
            for word in terms_of(everyday):
                self._by_word.setdefault(word, set()).update(terms_of(sectors))

    def get_terms(self, query_terms: set[str]) -> set[str]:
        out: set[str] = set()
        for term in query_terms:
            out |= self._by_word.get(term, set())
        return out


SECTOR_HINTS = _SectorHints()


def _place_overview(title: str, words: list[str]) -> bool:
    """A "<topic> in <Place>" article whose place is one of the query's words and whose topic
    shares a term with the query ("Agriculture in Pakistan" for "vegetable farmers Pakistan"
    matches on the place; the topic check keeps "Sport in Pakistan" out)."""
    head, sep, place = title.rpartition(" in ")
    if not sep or place.lower() not in words:
        return False
    topic = set(terms_of(head))
    query = set(terms_of(" ".join(w for w in words if w != place.lower())))
    return bool(topic & query) or bool(topic & SECTOR_HINTS.get_terms(query))


def _intros(client: httpx.Client, titles: list[str]) -> dict[str, str]:
    """The plain-text lead section of each article, in one request (search snippets are ~30 words)."""
    try:
        resp = polite_get(client, WIKI_API, params={
            "action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1, "exlimit": "max",
            "titles": "|".join(titles[:20]), "format": "json", "redirects": 1,
        })
        pages = resp.json().get("query", {}).get("pages", {})
    except Exception as exc:  # noqa: BLE001 - the short snippet is still usable
        logger.info("wikipedia extracts failed: %s", exc)
        return {}
    return {pg.get("title", ""): " ".join((pg.get("extract") or "").split()) for pg in pages.values()}


# ------------------------------------------------------------------ Hacker News


def hackernews(client: httpx.Client, words: list[str], limit: int) -> list[Found]:
    """Stories about the query; every word optional so the best partial matches still rank."""
    if not words:
        return []
    resp = polite_get(client, HN_API, params={
        "query": " ".join(words), "tags": "story", "hitsPerPage": limit * 2,
        "optionalWords": " ".join(words), "numericFilters": "points>5",
    })
    out: list[Found] = []
    for i, r in enumerate(resp.json().get("hits", [])):
        title = (r.get("title") or "").strip()
        if not title or not on_topic(title, words):
            continue
        url = r.get("url") or f"https://news.ycombinator.com/item?id={r.get('objectID')}"
        out.append(Found(url=url, title=title, snippet=clean(r.get("story_text") or "")[:600],
                         score=0.8 - i / (limit * 4),
                         published_date=(r.get("created_at") or "")[:10] or None, origin="hackernews"))
        if len(out) >= limit:
            break
    return out


# ------------------------------------------------------------------ GitHub


def github(client: httpx.Client, words: list[str], limit: int) -> list[Found]:
    """Maintained open-source projects about the subject (alternatives a founder competes with)."""
    subject = subject_words(words)[:4]
    if not subject:
        return []
    key = (" ".join(subject), limit)
    with _lock:
        hit = _github_memo.get(key)
    if hit and time.monotonic() - hit[0] < GITHUB_MEMO_SECONDS:
        return list(hit[1])  # several research queries often share the same subject words
    out = _github_search(client, subject, limit)
    with _lock:
        _github_memo[key] = (time.monotonic(), out)
    return out


GITHUB_MEMO_SECONDS = 3600
_github_memo: dict[tuple[str, int], tuple[float, list]] = {}


def _github_search(client: httpx.Client, subject: list[str], limit: int) -> list[Found]:
    resp = polite_get(client, GITHUB_API, params={
        "q": " ".join(subject) + " in:name,description,topics stars:>20 archived:false",
        "sort": "stars", "order": "desc", "per_page": min(limit * 3, 30),
    }, headers={"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    out: list[Found] = []
    for i, r in enumerate(resp.json().get("items", [])):
        desc = (r.get("description") or "").strip()
        name = r.get("full_name") or ""
        topics = " ".join(r.get("topics") or [])
        # a long description is usually pasted text (lyrics, film scripts), not a product summary
        if not name or not desc or len(desc) > 350 or not _covers(f"{name.replace('/', ' ')} {desc} {topics}", subject):
            continue
        out.append(Found(
            url=r.get("html_url") or f"https://github.com/{name}",
            title=f"{name}: {desc}"[:200],
            snippet=f"{desc} (open source, {r.get('stargazers_count', 0)} stars"
                    + (f", homepage {r['homepage']}" if r.get("homepage") else "") + ")",
            score=0.6 - i / (limit * 6), published_date=(r.get("pushed_at") or "")[:10] or None,
            origin="github",
        ))
        if len(out) >= limit:
            break
    return out


# ------------------------------------------------------------------ arXiv

_ATOM = {"a": "http://www.w3.org/2005/Atom"}


def arxiv(client: httpx.Client, words: list[str], limit: int) -> list[Found]:
    """Papers whose title or abstract is about the subject; the abstract page is crawled."""
    subject = subject_words(words)[:4]
    if not subject:
        return []
    query = " AND ".join(f"all:{w}" for w in subject[:3])
    resp = polite_get(client, ARXIV_API, params={
        "search_query": query, "start": 0, "max_results": limit * 3, "sortBy": "relevance",
    })
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError:
        return []
    out: list[Found] = []
    for i, entry in enumerate(root.findall("a:entry", _ATOM)):
        title = " ".join((entry.findtext("a:title", "", _ATOM) or "").split())
        summary = " ".join((entry.findtext("a:summary", "", _ATOM) or "").split())
        link = (entry.findtext("a:id", "", _ATOM) or "").replace("http://", "https://")
        if not title or "/abs/" not in link or not on_topic(f"{title} {summary[:400]}", words):
            continue
        out.append(Found(url=re.sub(r"v\d+$", "", link), title=title, snippet=summary[:900],
                         score=0.5 - i / (limit * 6),
                         published_date=(entry.findtext("a:published", "", _ATOM) or "")[:10] or None,
                         origin="arxiv"))
        if len(out) >= limit:
            break
    return out


# ------------------------------------------------------------------ Wikidata: official websites


def official_website(client: httpx.Client, name: str) -> tuple[str, str] | None:
    """(website, source page) for an organisation or product, from Wikidata property P856."""
    name = (name or "").strip()
    if not name:
        return None
    resp = polite_get(client, WIKIDATA_API, params={
        "action": "wbsearchentities", "search": name, "language": "en", "type": "item", "limit": 5,
        "format": "json",
    })
    wanted = " ".join(re.findall(r"[a-z0-9]+", name.lower()))
    ids = [r["id"] for r in resp.json().get("search", [])
           if " ".join(re.findall(r"[a-z0-9]+", (r.get("label") or "").lower())) == wanted]
    if not ids:
        return None
    resp = polite_get(client, WIKIDATA_API, params={
        "action": "wbgetclaims", "entity": ids[0], "property": "P856", "format": "json",
    })
    for claim in resp.json().get("claims", {}).get("P856", []):
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            return value, f"https://www.wikidata.org/wiki/{ids[0]}"
    return None


# ------------------------------------------------------------------ all sources together

SOURCES: dict[str, Callable[[httpx.Client, list[str], int], list[Found]]] = {
    "wikipedia": wikipedia, "hackernews": hackernews, "github": github, "arxiv": arxiv,
}
# share of a query's results each source may fill (Wikipedia and HN carry most evidence)
WEIGHT = {"wikipedia": 3, "hackernews": 3, "github": 2, "arxiv": 1}


def enabled_sources() -> list[str]:
    raw = get_settings().search_sources or ""
    names = [s.strip().lower() for s in raw.split(",") if s.strip()]
    return [s for s in names if s in SOURCES] or DEFAULT_SOURCES.split(",")


def run_source(name: str, client: httpx.Client, words: list[str], limit: int) -> tuple[list[Found], bool]:
    """(results, answered): a source failing or busy leaves the others."""
    try:
        return SOURCES[name](client, words, limit), True
    except SourceBusy as exc:
        logger.info("%s skipped: %s", name, exc)
    except Exception as exc:  # noqa: BLE001
        logger.info("%s search failed: %s", name, exc)
    return [], False


# one API per host, each with its own minimum interval, so several sources answer at the same
# time: a query costs one round trip instead of one per source
MAX_CONCURRENT_SOURCES = 4


def search_all(client: httpx.Client, query: str, max_results: int,
               sources: list[str] | None = None) -> tuple[list[Found], dict[str, int], bool]:
    """Search every enabled source at the same time and interleave the results.

    The sources are independent API hosts, so they run concurrently; the politeness rules
    (per-host interval, cool-down, User-Agent) still apply to each request. The order of
    the answer is unchanged, so results and ranking are the same as a serial run.

    Returns (results, results per source, whether any source answered).
    """
    words = keywords(query)
    names = sources or enabled_sources()
    total = sum(WEIGHT.get(n, 1) for n in names) or 1
    per_source: dict[str, list[Found]] = {}
    answered = False
    shares = {name: max(2, -(-max_results * WEIGHT.get(name, 1) // total)) for name in names}
    if not names:
        return [], {}, False
    # one slow API never holds the query: whatever has not answered by the deadline is left out
    settings = get_settings()
    budget = settings.search_source_timeout_seconds
    # a source may first wait for its own rate-limit slot (polite_get caps that wait), or for a
    # short 429 pause and one more request
    wait_cap = max(0.0, settings.search_source_max_wait_seconds, settings.search_source_max_cooldown_seconds)
    deadline = time.monotonic() + 2 * budget + wait_cap if budget and budget > 0 else None
    pool = ThreadPoolExecutor(max_workers=min(MAX_CONCURRENT_SOURCES, len(names)), thread_name_prefix="source")
    try:
        futures = {name: pool.submit(run_source, name, client, words, shares[name]) for name in names}
        for name in names:  # collected in plan order, so the mix is the same every run
            try:
                left = None if deadline is None else max(0.0, deadline - time.monotonic())
                found, ok = futures[name].result(timeout=left)
            except FutureTimeout:
                logger.info("%s did not answer within %.1f s; left out of this query", name, budget)
                found, ok = [], False
            except Exception as exc:  # noqa: BLE001 - one source must not lose the others
                logger.info("%s search failed: %s", name, exc)
                found, ok = [], False
            per_source[name] = found
            answered = answered or ok
    finally:
        pool.shutdown(wait=False, cancel_futures=True)  # a straggler finishes on its own
    out: list[Found] = []
    seen: set[str] = set()
    for i in range(max((len(v) for v in per_source.values()), default=0)):
        for name in names:
            rows = per_source.get(name, [])
            if i < len(rows) and rows[i].url not in seen:
                seen.add(rows[i].url)
                out.append(rows[i])
    return out[:max_results], {n: len(v) for n, v in per_source.items()}, answered
