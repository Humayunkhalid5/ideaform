"""Crawl a list of URLs through guard -> fetch -> extract -> quality -> dedupe -> ingest.

Every URL gets a ``crawl_pages`` row (FR-RES-9) with the robots decision, HTTP
status, timing and content hash, whether or not it was stored.
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.scrape import CrawlPage, ScrapeJob
from app.models.search import SearchCache
from app.services.knowledge.ingest import DocumentIn, ingest_document
from app.services.knowledge.text import clean_text, content_hash, jaccard, shingles
from app.services.scrapers import adapters, netguard
from app.services.scrapers.fetcher import FetchResult, fetch
from app.services.scrapers.guard import (DomainRateLimiter, RobotsCache, domain_of, parse_domain_delays,
                                         shared_robots)
from app.services.scrapers.quality import check_quality

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class CrawlTarget:
    url: str
    discovery_source: str = "seed"  # wikipedia | hackernews | github | arxiv | seed | user | cache
    title_hint: str | None = None
    published_hint: str | None = None


# pages fetched at the same time; the database work stays on the calling thread, so this is
# network latency that overlaps, not extra load
FETCH_CONCURRENCY = 8
PAGE_CACHE = "crawl_page"  # search_cache provider for pages already read (CRAWL_CACHE_TTL_HOURS)
PAGE_CACHE_CHARS = 200_000


@dataclass
class _Prepared:
    """One target after the network half of the crawl (guard, robots, fetch, extract, quality).

    Nothing here touches the database, so several pages can be prepared at the same time and
    stored one by one in the original order.
    """

    target: "CrawlTarget"
    outcome: str  # robots | rejected | page
    fetched: bool = False
    skip_reason: str | None = None
    error_message: str | None = None
    common: dict = field(default_factory=dict)
    text: str | None = None
    digest: str | None = None
    extracted: object | None = None
    adapter: object | None = None
    domain: str | None = None
    cached: bool = False  # read from the page cache, not downloaded
    raw_size: int = 0


@dataclass
class CrawlStats:
    requested: int = 0
    fetched: int = 0
    stored: int = 0
    skipped_robots: int = 0
    rejected: int = 0
    duplicates: int = 0
    source_ids: list[uuid.UUID] = field(default_factory=list)


def _maybe_render(url: str, result: FetchResult) -> FetchResult:
    """Re-fetch a JS-rendered page with Playwright when it is installed and enabled."""
    settings = get_settings()
    if not settings.scraper_playwright_enabled:
        return result
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return result
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(user_agent=settings.crawler_user_agent)
            page.goto(url, timeout=settings.scraper_timeout_seconds * 1000)
            html = page.content()
            browser.close()
        result.body = html.encode("utf-8")
        result.content_type = "text/html"
        return result
    except Exception as exc:  # noqa: BLE001
        logger.info("playwright render failed for %s: %s", url, exc)
        return result


class Crawler:
    def __init__(
        self,
        db: Session,
        job: ScrapeJob,
        *,
        kb: str,
        user_id: uuid.UUID | None = None,
        project_id: uuid.UUID | None = None,
        category: str | None = None,
        topic_terms: list[str] | None = None,
        robots: RobotsCache | None = None,
        limiter: DomainRateLimiter | None = None,
        fetcher=fetch,
        deadline: float | None = None,
    ) -> None:
        settings = get_settings()
        self.db = db
        self.job = job
        self.kb = kb
        self.user_id = user_id
        self.project_id = project_id
        self.category = category
        self.topic_terms = topic_terms
        self.robots = robots or shared_robots(settings.crawler_user_agent)
        self.limiter = limiter or DomainRateLimiter(
            settings.scraper_min_delay_seconds,
            overrides=parse_domain_delays(settings.scraper_domain_delays) if settings.scraper_min_delay_seconds else {},
        )
        self.fetch = fetcher
        self.deadline = deadline
        self.max_pages = settings.scraper_max_pages_per_run
        self.min_words = settings.scraper_min_words
        self.respect_robots = settings.scraper_respect_robots
        self.max_link_density = settings.scraper_max_link_density
        self._domain_sigs: dict[str, list[set[str]]] = {}
        self._digests: set[str] = set()  # exact page texts already handled in this crawl
        self._cache: dict[str, dict] = {}

    def _log(self, target: CrawlTarget, **fields) -> CrawlPage:
        page = CrawlPage(
            job_id=self.job.id,
            url=target.url[:2000],
            domain=domain_of(target.url) or "unknown",
            discovery_source=target.discovery_source,
            **fields,
        )
        self.db.add(page)
        self.db.flush()
        return page

    def crawl(self, targets: list[CrawlTarget]) -> CrawlStats:
        """Read the pages in windows of ``FETCH_CONCURRENCY``.

        The network half of a page (robots, fetch, extract, quality) runs in its own thread,
        so up to eight pages download at the same time; the database half (ingest, chunks,
        embeddings, crawl note) stays on this thread, one page after another, in the order
        the pages were planned. Each stored page is committed at once, so the Research tab
        still fills page by page.
        """
        stats = CrawlStats()
        seen: set[str] = set()
        queue: list[CrawlTarget] = []
        for target in targets:
            if target.url in seen:
                continue
            seen.add(target.url)
            queue.append(target)
        self.job.status = "running"
        self.job.started_at = self.job.started_at or _utcnow()
        # counters were set by an earlier crawl of this job; keep adding to them
        base = {
            "requested": self.job.pages_requested or 0,
            "fetched": self.job.pages_fetched or 0,
            "robots": self.job.pages_skipped_robots or 0,
            "rejected": self.job.pages_rejected or 0,
        }

        def publish() -> None:
            """Save each stored page and the crawl counters now, so the Research tab fills in
            while the crawl runs instead of only when it ends."""
            self.job.pages_requested = base["requested"] + stats.requested
            self.job.pages_fetched = base["fetched"] + stats.fetched
            self.job.pages_skipped_robots = base["robots"] + stats.skipped_robots
            self.job.pages_rejected = base["rejected"] + stats.rejected
            try:
                self.db.commit()
            except Exception:  # noqa: BLE001 - progress must never stop the crawl
                self.db.rollback()

        self._cache = self._load_cache(queue)
        # a sliding window: up to FETCH_CONCURRENCY pages download at once and a finished slot is
        # refilled at once (no waiting for the slowest page of a batch); pages are still stored in
        # the planned order, and every page has its own time budget (fetcher.fetch)
        pool = ThreadPoolExecutor(max_workers=FETCH_CONCURRENCY, thread_name_prefix="crawl")
        pending: deque = deque()
        position = 0
        try:
            while True:
                while (position < len(queue) and len(pending) < FETCH_CONCURRENCY
                       and stats.fetched + len(pending) < self.max_pages
                       and not (self.deadline is not None and time.monotonic() > self.deadline)):
                    pending.append(pool.submit(self._prepare, queue[position]))
                    position += 1
                if not pending:
                    if position < len(queue) and self.deadline is not None and time.monotonic() > self.deadline:
                        logger.info("crawl deadline reached; stopping with partial results")
                    break
                item = pending.popleft().result()
                stats.requested += 1
                self._store(item, stats)
                publish()
        finally:
            pool.shutdown(wait=True, cancel_futures=True)

        publish()
        return stats

    # ------------------------------------------------------------ page cache

    @staticmethod
    def _cache_key(url: str) -> str:
        return hashlib.sha256(f"{PAGE_CACHE}|{url}".encode()).hexdigest()

    def _load_cache(self, queue: list[CrawlTarget]) -> dict[str, dict]:
        """Pages read in the last ``CRAWL_CACHE_TTL_HOURS`` (any project), by URL."""
        ttl = get_settings().crawl_cache_ttl_hours
        if ttl <= 0 or not queue:
            return {}
        keys = {self._cache_key(t.url): t.url for t in queue}
        try:
            rows = self.db.scalars(select(SearchCache).where(SearchCache.provider == PAGE_CACHE,
                                                             SearchCache.cache_key.in_(list(keys)))).all()
        except Exception:  # noqa: BLE001 - the cache is an optimisation only
            self.db.rollback()
            return {}
        fresh_after = _utcnow() - timedelta(hours=ttl)
        out = {}
        for row in rows:
            if row.created_at >= fresh_after and row.results:
                out[keys[row.cache_key]] = row.results[0]
        return out

    def _save_cache(self, item: _Prepared) -> None:
        ex = item.extracted
        if get_settings().crawl_cache_ttl_hours <= 0 or item.cached or ex is None:
            return
        payload = {
            "title": ex.title, "text": item.text[:PAGE_CACHE_CHARS], "publisher": ex.publisher,
            "published_at": ex.published_at.isoformat() if ex.published_at else None,
            "licence_note": ex.licence_note, "source_type": ex.source_type,
            "link_density": getattr(ex, "link_density", 0.0), "raw_size": item.raw_size,
            "common": item.common,
        }
        try:
            with self.db.begin_nested():
                self.db.merge(SearchCache(cache_key=self._cache_key(item.target.url), provider=PAGE_CACHE,
                                          query=item.target.url[:1000], results=[payload], created_at=_utcnow()))
        except Exception as exc:  # noqa: BLE001
            logger.info("page cache write failed for %s: %s", item.target.url, exc)

    def _from_cache(self, item: _Prepared, hit: dict) -> _Prepared:
        published = hit.get("published_at")
        item.extracted = adapters.Extracted(
            title=hit.get("title") or "", text=hit.get("text") or "",
            published_at=date.fromisoformat(published) if published else None,
            publisher=hit.get("publisher"), licence_note=hit.get("licence_note") or "",
            source_type=hit.get("source_type") or "web", link_density=hit.get("link_density") or 0.0,
        )
        item.fetched, item.cached = True, True
        item.common = dict(hit.get("common") or {}, fetch_ms=0)
        text = clean_text(item.extracted.text)
        item.digest = content_hash(text)
        item.raw_size = hit.get("raw_size") or len(text)
        # the topic check depends on the project, so it runs again on the cached text
        reason = check_quality(text, raw_size=item.raw_size, min_words=self.min_words, topic_terms=self.topic_terms,
                               link_density=item.extracted.link_density, max_link_density=self.max_link_density)
        if reason:
            item.skip_reason = reason
            return item
        item.outcome, item.text = "page", text
        return item

    def _prepare(self, target: CrawlTarget) -> _Prepared:
        """The network half of one page: guard, robots.txt, fetch, extract, quality, dedupe.

        No database access, so this runs in a worker thread. The robots check, the per-domain
        interval and the SSRF guard are the same calls, in the same order, as before.
        """
        adapter = adapters.select(target.url)
        fetch_url = adapter.fetch_url(target.url)
        domain = domain_of(fetch_url)
        item = _Prepared(target=target, outcome="rejected", adapter=adapter, domain=domain)

        blocked = netguard.blocked_reason(fetch_url)  # SSRF: the public web only
        if blocked:
            item.outcome = "robots"
            item.skip_reason = f"blocked: {blocked}"
            return item

        hit = self._cache.get(target.url)
        if hit is not None:
            return self._from_cache(item, hit)

        decision = self.robots.check(fetch_url)
        if not decision.allowed and (self.respect_robots or decision.reason != "disallowed by robots.txt"):
            item.outcome = "robots"
            item.skip_reason = decision.reason
            return item

        max_wait = get_settings().scraper_max_domain_wait_seconds
        waited = self.limiter.wait(domain, decision.crawl_delay, max_wait=max_wait if max_wait > 0 else None)
        if waited is None:
            # the site's Crawl-delay (Hacker News asks for 30 s) puts its next allowed request too far
            # away: skip the page rather than hold the crawl; the delay itself is never shortened
            item.skip_reason = f"crawl delay: next allowed request more than {max_wait:g} s away"
            return item
        result = self.fetch(fetch_url)
        item.fetched = True
        if result.ok and result.content_type in (None, "text/html") and len(result.body) < 3_000:
            result = _maybe_render(fetch_url, result)

        item.common = dict(
            robots_allowed=True,
            final_url=result.final_url,
            http_status=result.status,
            content_type=result.content_type,
            fetch_ms=result.fetch_ms,
        )
        if not result.ok:
            item.skip_reason = "fetch failed"
            item.error_message = result.error
            return item

        try:
            extracted = adapter.extract(target.url, result.body, result.content_type)
        except Exception as exc:  # noqa: BLE001 - one bad page must not stop the job
            extracted = None
            logger.info("extract failed for %s: %s", target.url, exc)
        if extracted is None:
            item.skip_reason = "no main text"
            return item

        text = clean_text(extracted.text)
        digest = content_hash(text)
        item.raw_size = len(result.body)
        reason = check_quality(
            text, raw_size=len(result.body), min_words=self.min_words, topic_terms=self.topic_terms,
            link_density=getattr(extracted, "link_density", 0.0), max_link_density=self.max_link_density,
        )
        if reason:
            item.skip_reason = reason
            item.digest = digest
            return item

        item.outcome = "page"
        item.text = text
        item.digest = digest
        extracted.content_hash = digest
        item.extracted = extracted
        item.common["final_url"] = result.final_url
        return item

    def _store(self, item: _Prepared, stats: CrawlStats) -> None:
        """The database half of one page: the crawl note, then ingest and its chunks.

        The near-duplicate check happens here, on the calling thread and in the planned order,
        so which of two similar pages is kept does not depend on which download finished first.
        """
        target = item.target
        if item.fetched:
            stats.fetched += 1
        if item.outcome == "robots":
            stats.skipped_robots += 1
            self._log(target, robots_allowed=False, skip_reason=item.skip_reason)
            return
        if item.outcome == "rejected":
            stats.rejected += 1
            self._log(target, skip_reason=item.skip_reason, error_message=item.error_message,
                      content_hash=item.digest, **item.common)
            return

        # exact duplicate of a page already handled in this crawl (mirrors, ?ref= variants):
        # skipped before shingling, ingest, chunking or any model call
        if item.digest in self._digests:
            stats.duplicates += 1
            self._log(target, skip_reason="duplicate content", content_hash=item.digest, **item.common)
            return
        self._digests.add(item.digest)

        extracted, adapter, domain = item.extracted, item.adapter, item.domain
        sig = shingles(item.text[:20_000])
        seen_sigs = self._domain_sigs.setdefault(domain, [])
        if any(jaccard(sig, other) > 0.8 for other in seen_sigs):
            stats.rejected += 1
            self._log(target, skip_reason="near-duplicate of another page on this domain",
                      content_hash=item.digest, **item.common)
            return
        seen_sigs.append(sig)
        self._save_cache(item)
        outcome = ingest_document(
            self.db,
            DocumentIn(
                title=extracted.title or target.title_hint or target.url,
                text=item.text,
                kb=self.kb,
                url=item.common.get("final_url") or target.url,
                source_type=extracted.source_type,
                publisher=extracted.publisher,
                published_at=extracted.published_at,
                licence_note=extracted.licence_note,
                attribution=f"{extracted.publisher or domain}, retrieved {_utcnow():%Y-%m-%d}",
                category=self.category,
                adapter=adapter.name,
                user_id=self.user_id,
                project_id=self.project_id,
            ),
            min_words=self.min_words,
        )
        if outcome.status == "duplicate":
            stats.duplicates += 1
        if outcome.status == "rejected":
            stats.rejected += 1
            self._log(target, skip_reason=outcome.reason, content_hash=item.digest, **item.common)
            return
        if outcome.status == "created":
            stats.stored += 1
        if outcome.source_id and outcome.source_id not in stats.source_ids:
            stats.source_ids.append(outcome.source_id)
        self._log(
            target,
            content_hash=item.digest,
            source_id=outcome.source_id,
            skip_reason="duplicate content" if outcome.status == "duplicate" else None,
            **item.common,
        )
