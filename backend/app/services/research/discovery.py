"""URL discovery behind a ``SearchProvider`` interface.

Discovery runs on IdeaForm's own scraper (``research.sources`` through
``research.openweb.OpenWebProvider``): official, keyless APIs (Wikipedia, Hacker News,
GitHub, arXiv) say which pages to read, and the crawler reads them under robots.txt.
No paid search API and no API key is involved.

* Results are cached per (query, options) for ``SEARCH_CACHE_TTL_HOURS`` (7 days).
* On an outage the provider falls back to cached results (even expired), then to curated
  seed URLs (FR-RES-12).
* Lookups per source per UTC day are counted in ``search_usage`` (shown in /knowledge/stats).
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.search import SearchCache, SearchUsage

SEEDS_FILE = Path(__file__).resolve().parents[3] / "seed_urls.json"


@dataclass
class SearchHit:
    url: str
    title: str
    snippet: str = ""
    score: float = 0.0
    published_date: str | None = None
    origin: str = "openweb"  # wikipedia | hackernews | github | arxiv | cache | stale-cache | seed


class DiscoveryError(RuntimeError):
    pass


class SearchProvider(ABC):
    name: str

    @abstractmethod
    def search(self, db: Session, query: str, *, max_results: int, category: str | None = None) -> list[SearchHit]:
        """Return candidate URLs for ``query``. Never raises for quota/outage."""


def _today():
    return datetime.now(timezone.utc).date()


def lookups_today(db: Session, provider: str | None = None) -> int:
    """API lookups made today, for one source or all of them."""
    stmt = select(func.coalesce(func.sum(SearchUsage.requests), 0)).where(SearchUsage.day == _today())
    if provider:
        stmt = stmt.where(SearchUsage.provider == provider)
    return int(db.scalar(stmt) or 0)


def record_lookups(db: Session, counts: dict[str, int]) -> None:
    """Count one lookup per source that was asked (``counts`` maps source -> results)."""
    for provider in counts:
        row = db.get(SearchUsage, (_today(), provider))
        if row is None:
            row = SearchUsage(day=_today(), provider=provider, credits=0, requests=0)
            db.add(row)
        row.requests = (row.requests or 0) + 1
    if counts:
        db.flush()


def seed_hits(category: str | None, limit: int) -> list[SearchHit]:
    """Curated fallback URLs per category (``backend/seed_urls.json``)."""
    try:
        seeds = json.loads(SEEDS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    urls = seeds.get(category or "", []) + seeds.get("general", [])
    return [SearchHit(url=u["url"], title=u.get("title", u["url"]), origin="seed") for u in urls[:limit]]


def get_search_provider() -> SearchProvider:
    """IdeaForm's own keyless discovery (official open APIs, see ``research.sources``)."""
    from app.services.research.openweb import OpenWebProvider

    return OpenWebProvider()


def cached_queries(db: Session, limit: int = 20) -> list[SearchCache]:
    return list(db.scalars(select(SearchCache).order_by(SearchCache.created_at.desc()).limit(limit)))
