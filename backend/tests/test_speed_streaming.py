"""Speed and live progress: slow open APIs never hold a query, cached pages are not fetched
again, a slow page has a time budget, and ``GET /runs/{id}/stream`` sends ordered events."""

from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.config import get_settings
from app.models.agent import AgentRun
from app.services import run_events
from app.services.research import sources
from app.services.research.openweb import OpenWebProvider
from app.services.scrapers.fetcher import fetch
from tests.test_research import FakeFetcher, FakeRobots, _crawler, _page, project_row  # noqa: F401
from app.services.scrapers.crawler import CrawlTarget


# ------------------------------------------------------------------ open APIs side by side


def _found(name: str) -> list[sources.Found]:
    return [sources.Found(url=f"https://{name}.test/a", title=f"{name} tutoring", snippet="", score=1.0,
                          published_date=None, origin=name)]


def test_one_slow_api_does_not_hold_the_query(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "search_source_timeout_seconds", 0.3)
    monkeypatch.setattr(settings, "search_source_max_wait_seconds", 0.0)
    monkeypatch.setattr(settings, "search_source_max_cooldown_seconds", 0.0)
    release = threading.Event()

    def slow(client, words, limit):
        release.wait(5)  # a hung API
        return _found("slow")

    def broken(client, words, limit):
        raise httpx.ConnectError("down")

    monkeypatch.setitem(sources.SOURCES, "wikipedia", lambda c, w, n: _found("wikipedia"))
    monkeypatch.setitem(sources.SOURCES, "hackernews", slow)
    monkeypatch.setitem(sources.SOURCES, "github", broken)
    started = time.monotonic()
    try:
        found, counts, answered = sources.search_all(None, "tutor booking", 6,
                                                     ["wikipedia", "hackernews", "github"])
    finally:
        release.set()
    assert time.monotonic() - started < 2.0
    assert answered and [f.origin for f in found] == ["wikipedia"]
    assert counts == {"wikipedia": 1, "hackernews": 0, "github": 0}


def test_a_source_without_a_free_slot_is_skipped_not_waited_for(monkeypatch):
    monkeypatch.setattr(get_settings(), "search_source_max_wait_seconds", 1.0)
    monkeypatch.setattr(get_settings(), "search_source_max_cooldown_seconds", 1.0)
    waited: list[float] = []
    monkeypatch.setattr(sources, "_sleep", waited.append)
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    sources.polite_get(client, sources.GITHUB_API)  # takes the slot; the next one is 6.5 s away
    with pytest.raises(sources.SourceBusy):
        sources.polite_get(client, sources.GITHUB_API)
    assert waited == []


def test_a_short_rate_limit_is_waited_out_and_asked_again(monkeypatch):
    monkeypatch.setattr(get_settings(), "search_source_max_wait_seconds", 1.0)
    monkeypatch.setattr(get_settings(), "search_source_max_cooldown_seconds", 15.0)
    waited: list[float] = []
    monkeypatch.setattr(sources, "_sleep", waited.append)
    answers = iter([httpx.Response(429, headers={"Retry-After": "8"}), httpx.Response(200, json={"ok": 1})])
    client = httpx.Client(transport=httpx.MockTransport(lambda r: next(answers)))
    assert sources.polite_get(client, sources.WIKI_API).json() == {"ok": 1}
    assert waited and 7 < waited[-1] <= 8  # Wikipedia's pause was respected, then the query went on


def test_queries_run_side_by_side_and_hit_the_cache_on_a_rerun(db_session, monkeypatch):
    calls: list[str] = []
    lock = threading.Lock()

    def handle(request: httpx.Request) -> httpx.Response:
        with lock:
            calls.append(request.url.params.get("srsearch") or request.url.params.get("query") or "")
        time.sleep(0.2)
        if request.url.host == "en.wikipedia.org":
            return httpx.Response(200, json={"query": {"search": [
                {"title": f"Tutoring {request.url.params.get('srsearch')}", "snippet": "tutoring market"}]}})
        return httpx.Response(200, json={"hits": []})

    provider = OpenWebProvider(transport=httpx.MockTransport(handle), sources_=["wikipedia", "hackernews"])
    queries = ["tutoring market islamabad", "tutoring prices pakistan", "tutoring apps", "tutoring rules"]
    started = time.monotonic()
    first = provider.search_many(db_session, queries, max_results=3, category="business")
    took = time.monotonic() - started
    assert all(len(h) >= 1 for h in first)
    assert took < 4 * 0.2 * 2  # four queries x two APIs one after another would take 1.6 s
    n = len(calls)
    again = provider.search_many(db_session, queries, max_results=3, category="business")
    assert len(calls) == n  # every query answered from search_cache: no network request
    assert all(h[0].origin == "cache" for h in again)


# ------------------------------------------------------------------ pages


def test_cached_page_is_not_fetched_again(db_session, project_row, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "crawl_cache_ttl_hours", 24)
    url = "https://tutors.test/market"
    fetcher = FakeFetcher({url: _page("Tutor market")})
    crawler, _ = _crawler(db_session, project_row, FakeRobots(), fetcher)
    assert crawler.crawl([CrawlTarget(url)]).stored == 1
    db_session.commit()
    assert fetcher.calls == [url]

    again = FakeFetcher({url: _page("Tutor market")})
    crawler, _ = _crawler(db_session, project_row, FakeRobots(), again)
    stats = crawler.crawl([CrawlTarget(url)])
    db_session.commit()
    assert again.calls == []  # served from the page cache
    assert stats.fetched == 1 and stats.duplicates == 1  # same text: no second source


def test_slow_page_gives_up_within_its_budget():
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)  # retryable: without a budget this backs off 1 s, then 2 s

    client = httpx.Client(transport=httpx.MockTransport(handle))
    started = time.monotonic()
    result = fetch("https://slow.example.com/page", client=client, budget=0.5)
    assert not result.ok and time.monotonic() - started < 0.9


# ------------------------------------------------------------------ events


def _snap(status="running", steps=(), **extra) -> dict:
    return {"run_id": "r1", "status": status, "started_at": "2026-12-20T10:00:00+00:00", "finished_at": None,
            "steps": [dict(s) for s in steps], "depth": "everything", **extra}


def test_diff_events_in_order_with_partial_results():
    now = datetime(2026, 12, 20, 10, 0, 5, tzinfo=timezone.utc)
    a = _snap(steps=[{"step": "understanding", "status": "running", "label": "Understanding"}])
    b = _snap(steps=[{"step": "understanding", "status": "succeeded", "label": "Understanding", "seconds": 4.2},
                     {"step": "research", "status": "running", "label": "Research"}],
              understanding={"category": "business", "location": "Islamabad", "requirements": 7, "assumptions": []},
              research={"sources_count": 3, "verified_count": 1,
                        "by_publisher": {"Wikipedia": 2, "GitHub": 1}, "items": []})
    first = run_events.diff_events(None, a, now=now)
    assert [(e["step"], e["status"]) for e in first] == [("understanding", "running")]
    assert first[0]["phase"] == "understand" and first[0]["elapsed_ms"] == 5000

    second = run_events.diff_events(a, b, now=now)
    assert [(e["step"], e["status"]) for e in second] == [
        ("understanding", "completed"), ("research", "running"), ("crawling_sources", "running")]
    assert second[0]["partial_payload"]["understanding"]["location"] == "Islamabad"
    assert "Islamabad" in second[0]["message"]
    assert second[2]["message"].startswith("Found 3 sources across Wikipedia & GitHub")
    assert all(set(e) >= {"run_id", "phase", "step", "status", "progress_pct", "message",
                          "partial_payload", "elapsed_ms"} for e in second)
    assert run_events.diff_events(b, b, now=now) == []  # nothing changed, nothing sent

    done = _snap(status="succeeded", steps=b["steps"], finished_at="2026-12-20T10:01:00+00:00")
    final = run_events.diff_events(b, done)
    assert final[-1]["step"] == "analysis" and final[-1]["progress_pct"] == 100


def _events(body: str) -> list[tuple[str, dict]]:
    out = []
    for block in body.split("\n\n"):
        name, data = "message", None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if data is not None:
            out.append((name, data))
    return out


def test_stream_sends_ordered_events_and_closes_when_done(client, auth, project, db_session):
    run = AgentRun(project_id=uuid.UUID(project["id"]), agent_name="analysis", status="running", started_at=datetime.now(timezone.utc) - timedelta(seconds=3),
                   output_ref={"steps": [{"step": "understanding", "status": "running", "label": "Understanding"}],
                               "depth": "everything"})
    db_session.add(run)
    db_session.commit()
    run_id = run.id

    def advance():
        time.sleep(0.4)
        r = db_session.get(AgentRun, run_id)
        r.output_ref = {"steps": [{"step": "understanding", "status": "succeeded", "label": "Understanding",
                                   "seconds": 1.0},
                                  {"step": "research", "status": "running", "label": "Research"}],
                        "depth": "everything"}
        db_session.commit()
        run_events.notify(run_id)  # what the orchestrator does after each write
        time.sleep(0.4)
        r.status, r.finished_at = "succeeded", datetime.now(timezone.utc)
        db_session.commit()
        run_events.notify(run_id)

    worker = threading.Thread(target=advance)
    worker.start()
    started = time.monotonic()
    with client.stream("GET", f"/runs/{run_id}/stream", headers=auth) as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert resp.headers["cache-control"] == "no-cache" and resp.headers["x-accel-buffering"] == "no"
        body = "".join(resp.iter_text())
    worker.join()
    assert time.monotonic() - started < 6

    events = _events(body)
    progress = [(d["step"], d["status"]) for name, d in events if name == "progress"]
    assert progress == [("understanding", "running"), ("understanding", "completed"), ("research", "running"),
                        ("analysis", "completed")]
    assert events[-1][0] == "end" and events[-1][1]["status"] == "succeeded"
    assert any(name == "snapshot" for name, _ in events)
    assert run_events.bus.subscribers(str(run_id)) == 0  # closed cleanly


def test_stream_is_owner_only(client, auth, other_auth, project, db_session):
    run = AgentRun(project_id=uuid.UUID(project["id"]), agent_name="analysis", status="running")
    db_session.add(run)
    db_session.commit()
    assert client.get(f"/runs/{run.id}/stream", headers=other_auth).status_code == 404
