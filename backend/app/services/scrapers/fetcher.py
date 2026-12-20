"""HTTP fetcher: identifying User-Agent, size and type caps, 3 retries with backoff.

Each page also has a wall-clock budget (``SCRAPER_PAGE_BUDGET_SECONDS``, 6 s by default) over
all its attempts: httpx timeouts are per connect/read, so a slow server that trickles bytes, or
three timed-out attempts, could otherwise hold a crawl slot for a minute.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass

import httpx

from app.config import get_settings
from app.services.scrapers.netguard import blocked_reason, check_request

RETRYABLE = {408, 425, 429, 500, 502, 503, 504}
TEXT_TYPES = ("text/html", "application/xhtml+xml", "text/plain", "text/markdown")
PDF_TYPE = "application/pdf"


@dataclass
class FetchResult:
    url: str
    final_url: str | None = None
    status: int | None = None
    content_type: str | None = None
    body: bytes = b""
    fetch_ms: int = 0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.status is not None and 200 <= self.status < 300

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


def fetch(url: str, *, client: httpx.Client | None = None, attempts: int = 3,
          budget: float | None = None) -> FetchResult:
    settings = get_settings()
    budget = settings.scraper_page_budget_seconds if budget is None else budget
    deadline = time.perf_counter() + budget if budget and budget > 0 else None
    reason = blocked_reason(url)  # SSRF: never fetch internal or private addresses
    if reason:
        return FetchResult(url=url, error=f"blocked: {reason}")
    own = client is None
    timeout = min(settings.scraper_timeout_seconds, budget) if deadline else settings.scraper_timeout_seconds
    client = client or httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        event_hooks={"request": [check_request]},  # every redirect hop is checked too
        headers={
            "User-Agent": settings.crawler_user_agent,
            "Accept": "text/html,application/xhtml+xml,text/plain,application/pdf;q=0.8",
            "Accept-Language": "en",
        },
    )
    result = FetchResult(url=url)
    started = time.perf_counter()
    try:
        for attempt in range(1, attempts + 1):
            try:
                with client.stream("GET", url) as resp:
                    result.status = resp.status_code
                    result.final_url = str(resp.url)
                    ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                    result.content_type = ctype or None
                    if resp.status_code in RETRYABLE and attempt < attempts:
                        result.error = f"HTTP {resp.status_code}"
                    elif resp.status_code >= 400:
                        result.error = f"HTTP {resp.status_code}"
                        break
                    elif ctype and not (ctype in TEXT_TYPES or ctype == PDF_TYPE):
                        result.error = f"unsupported content-type {ctype}"
                        break
                    else:
                        declared = int(resp.headers.get("content-length") or 0)
                        if declared > settings.scraper_max_bytes_per_page:
                            result.error = f"page larger than {settings.scraper_max_bytes_per_page} bytes"
                            break
                        chunks, size = [], 0
                        for part in resp.iter_bytes():
                            if deadline is not None and time.perf_counter() > deadline:
                                result.error = f"page took longer than {budget:g} s"
                                break
                            size += len(part)
                            if size > settings.scraper_max_bytes_per_page:
                                result.error = (
                                    f"page larger than {settings.scraper_max_bytes_per_page} bytes"
                                )
                                break
                            chunks.append(part)
                        if result.error is None:
                            result.body = b"".join(chunks)
                        break
            except httpx.HTTPError as exc:
                result.error = f"{type(exc).__name__}: {exc}"[:300]
            if attempt < attempts:
                pause = min(2 ** (attempt - 1) + random.random(), 8)
                if deadline is not None and time.perf_counter() + pause >= deadline:
                    break  # no time left for another attempt: give up on this page
                time.sleep(pause)
                result.error = None
    finally:
        if own:
            client.close()
        result.fetch_ms = int((time.perf_counter() - started) * 1000)
    if result.error is None and not result.ok:
        result.error = f"HTTP {result.status}"
    return result
