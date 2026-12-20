# Faster runs and live run progress

How a full analysis was made faster, and how the web app shows it while it runs.

## Where the time went

A baseline analysis (technical project, help level "everything", LLM cache and search cache off)
took 367 s. The research step alone took 178 s, and inside it:

| Part of research | Time | Cause |
| --- | --- | --- |
| Discovery (8 queries) | 46 s | queries asked one after another; GitHub allows one search per 6.5 s |
| Crawl (35 pages) | 100 s | 2 s per-domain interval on 22 Wikipedia pages; robots.txt timeouts of 20 s; Hacker News `Crawl-delay: 30`; each window of 8 pages waited for its slowest page |
| Evidence searches | 13 s | 8 hybrid searches with rerank |
| Requirement findings | 17 s | one LLM call, after the evidence searches |

The LLM side was already in good shape: one Groq semaphore (`LLM_MAX_CONCURRENCY`), 429 backoff with
key rotation, the fast tier for triage, query planning and extraction, the strong tier for scoring and
blueprints, and the evaluation's score batches, competitors and business model already run side by side.
Embeddings and rerankers are already loaded once per process (`lru_cache`) and embedded in batches.

## What changed

| Change | Where |
| --- | --- |
| Research queries' API calls run two at a time; cache reads and writes stay on the request thread | `research/openweb.py` `search_many`, `research/agent.py` |
| Each discovery request has a 5 s timeout; a source whose rate-limit slot is more than 15 s away is left out of that query; a source that has not answered by then is dropped, the others are kept | `research/sources.py` (`SEARCH_SOURCE_TIMEOUT_SECONDS`, `SEARCH_SOURCE_MAX_WAIT_SECONDS`) |
| Identical GitHub searches within an hour are answered from memory | `research/sources.py` |
| Each page has a 6 s wall-clock budget over all its attempts | `scrapers/fetcher.py` (`SCRAPER_PAGE_BUDGET_SECONDS`) |
| Sliding crawl window: a finished download slot is refilled at once; pages are still stored in planned order | `scrapers/crawler.py` |
| A page whose site's next allowed request is more than 10 s away (robots.txt `Crawl-delay`) is skipped instead of waited for; the delay is never shortened | `scrapers/guard.py`, `crawler.py` (`SCRAPER_MAX_DOMAIN_WAIT_SECONDS`) |
| Wikipedia/Wikimedia pages use a 1 s interval instead of 2 s; robots.txt `Crawl-delay` still wins | `SCRAPER_DOMAIN_DELAYS` |
| robots.txt is cached per process (24 h, unreachable ones retried after 10 min), downloaded once per host, with the page budget as timeout | `scrapers/guard.py` |
| Pages read in the last 24 h are not downloaded again (table `search_cache`, provider `crawl_page`; works without Redis) | `scrapers/crawler.py` (`CRAWL_CACHE_TTL_HOURS`) |
| Requirement findings run on their own session beside the evidence searches | `research/agent.py` |
| The launch plan's OpenStreetMap lookup (Overpass, up to 100 s) runs beside the PRD and roadmap | `blueprint/agent.py` |

Redis is not needed for any of this. The existing `search_cache` table is the cache in both job modes.

## Live progress: `GET /runs/{run_id}/stream`

Server-Sent Events (`text/event-stream`, `Cache-Control: no-cache`, `X-Accel-Buffering: no`), owner only.

* The orchestrator mirrors its state on the analysis run row after every step change and then calls
  `run_events.notify(run_id)`. With `JOBS_INLINE=true` that wakes the open streams in the same process
  at once. With Celery the analysis runs in another process, so the stream also re-reads the row every
  second; no Redis pub/sub is needed.
* Events: `progress` (one per step change, plus research progress while pages are read), `snapshot`
  (the whole run state, for hydrating the page), `heartbeat` (after 10 s of silence), and `end`.
* A `progress` event:

```json
{"run_id": "...", "phase": "research", "step": "crawling_sources", "status": "running",
 "progress_pct": 45, "message": "Found 14 sources across Wikipedia, GitHub & Hacker News, 3 with verified quotes.",
 "partial_payload": {"sources_count": 14, "by_publisher": {...}, "verified_items": [...]}, "elapsed_ms": 3420}
```

`GET /runs/{run_id}` is unchanged and stays the polling fallback.

## Web app

* `lib/use-run-stream.ts`: `useRunStream(runId)` reads the stream with `fetch` (an `EventSource` cannot
  send the Authorization header, and a token in the URL would land in server logs). If the stream drops
  it polls `GET /runs/{run_id}` every 2.5 s and keeps reconnecting with a growing pause.
* `components/run/PipelineLiveTracker.tsx`: four-phase stepper (Understand, Research, Evaluate,
  Blueprint) with the current message, an elapsed timer and progress bar; result cards that fill in as
  each phase lands (understanding summary, source counts, quick then full score, finished sections);
  an activity feed; and "While you wait": the latest sources with pin buttons (kept in the browser) and
  the assumptions IdeaForm made.
* `components/run/AnalysisProgress.tsx` uses the hook instead of its own polling.

## Tests

`backend/tests/test_speed_streaming.py`: a hung or failing open API does not hold a query; a source
without a free rate-limit slot is skipped; queries run side by side and a re-run hits the cache; a
cached page is not fetched again; a slow page gives up within its budget; event diffs are ordered and
carry partial results; the stream sends ordered events, closes on completion and is owner only.
