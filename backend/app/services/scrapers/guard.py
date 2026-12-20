"""Permission guard: robots.txt (cached per domain), Crawl-delay, per-domain rate limit.

FR-RES-8: robots.txt, terms and per-domain rate limits are checked before every
fetch and the decision is recorded. A URL is never fetched when robots.txt
disallows it for our User-Agent (AI_DESIGN 10.2: zero violations).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.config import get_settings
from app.services.scrapers.netguard import check_request

# Hosts we never fetch: search-engine result pages (against their terms) and
# auth-walled social networks.
BLOCKED_HOSTS = (
    "google.", "bing.com", "duckduckgo.com", "search.yahoo.", "yandex.",
    "facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com",
    "tiktok.com",
)
ROBOTS_TTL_SECONDS = 24 * 3600
ROBOTS_RETRY_SECONDS = 600  # an unreachable robots.txt is asked again after 10 minutes, not a day


@dataclass
class Decision:
    allowed: bool
    reason: str | None = None  # why it was blocked, for crawl_pages.skip_reason
    crawl_delay: float | None = None


def domain_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def host_blocked(host: str) -> bool:
    return any(host == b.rstrip(".") or host.startswith(b) or f".{b}" in f".{host}"
               for b in BLOCKED_HOSTS)


class RobotsCache:
    def __init__(self, user_agent: str, fetch=None, ttl: float = ROBOTS_TTL_SECONDS) -> None:
        self.user_agent = user_agent
        self.ttl = ttl
        self._fetch = fetch or self._http_fetch
        self._cache: dict[str, tuple[float, RobotFileParser | None, str | None]] = {}
        self._lock = threading.Lock()
        self._host_locks: dict[str, threading.Lock] = {}  # one robots.txt download per host at a time

    def _http_fetch(self, robots_url: str) -> tuple[int, str]:
        settings = get_settings()
        budget = settings.scraper_page_budget_seconds
        with httpx.Client(
            # robots.txt is tiny: a server that cannot send it in a page's budget is "unreachable"
            timeout=min(settings.scraper_timeout_seconds, budget) if budget and budget > 0
            else settings.scraper_timeout_seconds,
            follow_redirects=True,
            headers={"User-Agent": self.user_agent},
            event_hooks={"request": [check_request]},
        ) as client:
            resp = client.get(robots_url)
            return resp.status_code, resp.text

    def _load(self, scheme: str, host: str) -> tuple[RobotFileParser | None, str | None]:
        """Parser, or None meaning "everything allowed"; second item is a block reason."""
        robots_url = f"{scheme}://{host}/robots.txt"
        try:
            status, body = self._fetch(robots_url)
        except Exception:  # noqa: BLE001 - unreachable robots: be conservative
            return None, "robots.txt unreachable"
        if status in (401, 403):
            return None, f"robots.txt returned {status}"
        if status >= 500:
            return None, f"robots.txt returned {status}"
        if status >= 400:  # 404 etc.: no robots file, crawling allowed
            return None, None
        parser = RobotFileParser()
        parser.parse(body.splitlines())
        return parser, None

    def _fresh(self, cached) -> bool:
        if cached is None:
            return False
        ttl = min(self.ttl, ROBOTS_RETRY_SECONDS) if cached[2] and "unreachable" in cached[2] else self.ttl
        return time.monotonic() - cached[0] <= ttl

    def check(self, url: str) -> Decision:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return Decision(False, "not an http(s) URL")
        host = parts.hostname.lower()
        if host_blocked(host):
            return Decision(False, "host excluded by terms policy")

        key = f"{parts.scheme}://{host}"
        with self._lock:
            cached = self._cache.get(key)
            host_lock = self._host_locks.setdefault(key, threading.Lock())
        if not self._fresh(cached):
            with host_lock:  # pages of one host prepared side by side wait for a single download
                with self._lock:
                    cached = self._cache.get(key)
                if not self._fresh(cached):
                    parser, reason = self._load(parts.scheme, host)
                    cached = (time.monotonic(), parser, reason)
                    with self._lock:
                        self._cache[key] = cached
        _, parser, reason = cached

        if reason:
            return Decision(False, reason)
        if parser is None:
            return Decision(True)
        if not parser.can_fetch(self.user_agent, url):
            return Decision(False, "disallowed by robots.txt")
        delay = parser.crawl_delay(self.user_agent)
        return Decision(True, crawl_delay=float(delay) if delay else None)


_shared: dict[str, RobotsCache] = {}
_shared_lock = threading.Lock()


def shared_robots(user_agent: str) -> RobotsCache:
    """One robots.txt cache per User-Agent for the whole process, so each run does not
    download the same robots files again (they are kept ``ROBOTS_TTL_SECONDS``)."""
    with _shared_lock:
        cache = _shared.get(user_agent)
        if cache is None:
            cache = _shared[user_agent] = RobotsCache(user_agent)
        return cache


def parse_domain_delays(raw: str | None) -> dict[str, float]:
    """``"wikipedia.org=0.5,example.com=1"`` -> {domain suffix: seconds}."""
    out: dict[str, float] = {}
    for part in (raw or "").split(","):
        name, _, value = part.partition("=")
        try:
            if name.strip() and value.strip():
                out[name.strip().lower().lstrip(".")] = max(0.0, float(value))
        except ValueError:
            continue
    return out


class DomainRateLimiter:
    """At most one request per ``delay`` seconds per domain (token bucket of size 1).

    ``overrides`` sets the interval of domains (and their subdomains) that publish a higher
    allowed rate; a robots.txt Crawl-delay still wins when it is longer.
    """

    def __init__(self, min_delay: float, clock=time.monotonic, sleep=time.sleep,
                 overrides: dict[str, float] | None = None) -> None:
        self.min_delay = min_delay
        self.overrides = overrides or {}
        self._clock = clock
        self._sleep = sleep
        self._next_ok: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, domain: str, crawl_delay: float | None = None, max_wait: float | None = None) -> float | None:
        """Block until ``domain`` may be hit again; return the seconds waited.

        With ``max_wait``, a slot further away than that is not taken: nothing is reserved and
        None is returned, so the caller can skip the page instead of holding a crawl slot.
        """
        base = self.min_delay
        for suffix, seconds in self.overrides.items():
            if domain == suffix or domain.endswith("." + suffix):
                base = seconds
                break
        delay = max(base, crawl_delay or 0.0)
        with self._lock:
            now = self._clock()
            ready_at = self._next_ok.get(domain, now)
            wait = max(0.0, ready_at - now)
            if max_wait is not None and wait > max_wait:
                return None
            self._next_ok[domain] = max(now, ready_at) + delay
        if wait:
            self._sleep(wait)
        return wait
