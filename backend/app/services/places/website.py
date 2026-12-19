"""Read the official website of a mapped place and copy the sentence that proves what it offers.

Same rules as the research crawler: public addresses only (netguard), robots.txt, one request
per domain at a time with a delay, an honest User-Agent, and no attempt to get around a site
that refuses automated visitors.
"""

from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urljoin, urlsplit

from app.config import get_settings
from app.services.places import classify, geocoder
from app.services.scrapers.fetcher import fetch
from app.services.scrapers.guard import DomainRateLimiter, RobotsCache, domain_of

logger = logging.getLogger(__name__)

CONCURRENCY = 8
SNIPPET_CHARS = 280
# links worth one extra request: the page that says what can be rented or joined
_OFFER_LINK = re.compile(
    r"\brent|\blease|to-let|pricing|\bplans\b|membership|co-?work|workspace|private-office|office-space|"
    r"\boffices\b|commercial|incubat|accelerat|\bprogram", re.I)
_SKIP_LINK = re.compile(r"\.(?:pdf|jpe?g|png|zip|docx?)$|privacy|terms|login|signup|career", re.I)


@dataclass
class PageProof:
    url: str
    snippet: str
    offers_rent: bool


@lru_cache
def _robots() -> RobotsCache:
    return RobotsCache(get_settings().crawler_user_agent)


@lru_cache
def _limiter() -> DomainRateLimiter:
    return DomainRateLimiter(get_settings().scraper_min_delay_seconds)


def clean_url(raw: str) -> str:
    """A usable http(s) address from a map tag ("www.x.pk; www.y.pk"), or ""."""
    url = re.split(r"[;\s]", (raw or "").strip())[0]
    if url and "://" not in url:
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    return url[:300] if parts.scheme in ("http", "https") and "." in (parts.hostname or "") else ""


# country domains used worldwide, so they say nothing about where a place is
_WORLDWIDE = {"io", "co", "ai", "me", "tv", "cc", "ly", "gg", "so", "to", "eu", "sh", "fm", "im", "vc", "gl", "pw", "ws"}


def in_country(url: str, country_code: str) -> bool:
    """False for a site under another country's domain: the map entry has the wrong link."""
    tld = (urlsplit(url).hostname or "").rsplit(".", 1)[-1].lower()
    if len(tld) != 2 or not country_code or tld in _WORLDWIDE:
        return True
    return tld == {"gb": "uk"}.get(country_code.lower(), country_code.lower())


def page_blocks(body: str) -> tuple[list[str], list[tuple[str, str]]]:
    """(text blocks as written on the page, links) of an HTML page."""
    from lxml import html as lxml_html

    try:
        tree = lxml_html.fromstring(body.encode("utf-8", "replace"), parser=lxml_html.HTMLParser(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - an unreadable page proves nothing
        return [], []
    blocks: list[str] = []

    def add(text: str | None) -> None:
        flat = " ".join((text or "").split())
        if len(flat) > SNIPPET_CHARS:  # long paragraphs: judge each sentence on its own
            for part in re.split(r"(?<=[.!?])\s+", flat):
                if 25 <= len(part) <= SNIPPET_CHARS and part not in blocks:
                    blocks.append(part)
        elif len(flat) >= 25 and flat not in blocks:
            blocks.append(flat)

    for meta in tree.xpath("//meta[@name='description']/@content | //title/text()"):
        add(str(meta))
    links = [(str(a.get("href")), " ".join(a.text_content().split())[:80]) for a in tree.xpath("//a[@href]")]
    for junk in tree.xpath("//script|//style|//noscript|//nav|//select"):
        junk.drop_tree()
    for el in tree.xpath("//h1|//h2|//h3|//h4|//p|//li|//td"):
        if not el.xpath(".//p|.//li|.//td"):
            add(el.text_content())
        if len(blocks) >= 400:
            break
    return blocks, links


def _read(url: str, raw: bool = False):
    """(final address, text blocks, links) of a page, plus its HTML with ``raw``; None when it may not
    be read or did not answer."""
    decision = _robots().check(url)
    if get_settings().scraper_respect_robots and not decision.allowed:
        return None
    if (decision.crawl_delay or 0) > 5:
        return None  # the site asks for long pauses: not worth holding the user
    _limiter().wait(domain_of(url), decision.crawl_delay)
    result = fetch(url, attempts=1)
    if not result.ok or "html" not in (result.content_type or "html"):
        return None
    blocks, links = page_blocks(result.text)
    if not blocks:
        return None
    final = result.final_url or url
    return (final, blocks, links, result.text) if raw else (final, blocks, links)


def _offer_link(page: str, links: list[tuple[str, str]]) -> str | None:
    host = (urlsplit(page).hostname or "").removeprefix("www.")
    best: tuple[int, str] | None = None
    for href, text in links:
        try:
            url = urljoin(page, href).split("#")[0]
            parts = urlsplit(url)
        except ValueError:
            continue
        if (parts.hostname or "").removeprefix("www.") != host or url.rstrip("/") == page.rstrip("/"):
            continue
        if _SKIP_LINK.search(parts.path):
            continue
        both = f"{parts.path} {text}"
        score = len(_OFFER_LINK.findall(both)) + 2 * bool(re.search(r"\brent|\blease|to-let", both, re.I))
        if score and (best is None or score > best[0]):
            best = (score, url)
    return best[1] if best else None


def prove(url: str, *, name: str, category: str, kind: str, places: set[str]) -> PageProof | None:
    """The best sentence of the place's own site, or None when nothing there proves anything."""
    home = _read(url)
    if home is None:
        return None
    final, blocks, links = home
    text = " ".join(blocks)
    if classify.PARKED.search(text) or not classify.is_about(name, urlsplit(final).hostname or "", text):
        return None
    found = classify.best_sentence(blocks, category, kind, name, places)
    proof = PageProof(final, found[0], found[1]) if found else None
    if category in classify.CAN_OFFER_SPACE and not (proof and proof.offers_rent):
        link = _offer_link(final, links)
        page = _read(link) if link else None
        if page:
            offer = classify.best_sentence(page[1], category, kind, name, places)
            if offer and (offer[1] or proof is None):
                proof = PageProof(page[0], offer[0], offer[1])
    return proof


@dataclass
class Programme:
    name: str  # as the university's own page names it
    proof: PageProof


def campus_programme(links: list[tuple[str, str]], page: str) -> Programme | None:
    """The university's incubator or innovation centre, when its own site links to a page about it."""
    host = domain_of(page).removeprefix("www.")
    for href, text in links:
        name = classify.programme_name(text)
        if not name:
            continue
        try:
            url = urljoin(page, href).split("#")[0]
        except ValueError:
            continue
        target = domain_of(url).removeprefix("www.")
        # its own site or a subdomain of it ("bic.ucp.edu.pk")
        if not target or not (target == host or target.endswith(f".{host}")) or url.rstrip("/") == page.rstrip("/"):
            continue
        read = _read(url)
        sentence = classify.programme_sentence(read[1]) if read else None
        return Programme(name, PageProof(read[0], sentence, False)) if read and sentence else None
    return None


def prove_campus(url: str, *, name: str, category: str, kind: str, places: set[str]
                 ) -> tuple[PageProof | None, Programme | None]:
    """A university's own page, and the incubator it runs, from one visit to its site."""
    home = _read(url)
    if home is None:
        return None, None
    final, blocks, links = home
    text = " ".join(blocks)
    if classify.PARKED.search(text) or not classify.is_about(name, urlsplit(final).hostname or "", text):
        return None, None
    found = classify.best_sentence(blocks, category, kind, name, places)
    return PageProof(final, found[0], False) if found else None, campus_programme(links, final)


def prove_all(jobs: list[dict], seconds: float, *, fresh: bool = False
              ) -> dict[str, tuple[PageProof | None, Programme | None]]:
    """Run ``prove`` for several places at once; what is not ready in time is left out.

    A site read today is not read again for the next area, unless ``fresh`` asks for it.
    """
    known = {} if fresh else {j["id"]: hit for j in jobs if (hit := geocoder.memory.get(f"w|{j['category']}|{j['url']}"))}
    jobs = [j for j in jobs if j["id"] not in known]
    if not jobs:
        return known
    keys = {j["id"]: f"w|{j['category']}|{j['url']}" for j in jobs}
    pool = ThreadPoolExecutor(max_workers=CONCURRENCY, thread_name_prefix="place-site")
    started = time.monotonic()
    futures = {pool.submit(prove_campus if j["category"] == "university" else prove, j["url"], name=j["name"],
                           category=j["category"], kind=j["kind"], places=j["places"]): j["id"] for j in jobs}
    done, _ = wait(futures, timeout=seconds)
    pool.shutdown(wait=False, cancel_futures=True)
    out: dict[str, tuple[PageProof | None, Programme | None]] = dict(known)
    for future in done:
        try:
            found = future.result()
            pair = found if isinstance(found, tuple) else (found, None)
            out[futures[future]] = pair
            if pair != (None, None):
                geocoder.memory.put(keys[futures[future]], pair)
        except Exception as exc:  # noqa: BLE001 - one bad site never loses the others
            logger.info("website check failed: %s", type(exc).__name__)
            out[futures[future]] = (None, None)
    logger.info("checked %s of %s websites in %.1f s", len(out) - len(known), len(jobs), time.monotonic() - started)
    return out
