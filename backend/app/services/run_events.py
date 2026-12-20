"""Live run events for ``GET /runs/{run_id}/stream`` (Server-Sent Events).

How it works, in both job modes:

* The orchestrator already mirrors its state on the analysis run row (``output_ref``) after
  every step change. Each write also calls :func:`notify`, which wakes every stream of that run
  in this process at once (``JOBS_INLINE=true``: the analysis runs in the API process).
* A stream re-reads the run from the database when woken, and at least every
  ``POLL_SECONDS`` otherwise. With Celery the analysis runs in another process, so the wake-up
  never arrives and the poll alone carries the events, with at most one second of delay. No
  Redis pub/sub is needed, and nothing here uses Unix-only APIs.
* :func:`diff_events` turns two snapshots into the structured events the web app renders
  (one per step change, plus research progress while pages are read). It is a pure function,
  so the event order is tested without a server.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

POLL_SECONDS = 1.0
HEARTBEAT_SECONDS = 10.0
TERMINAL = ("succeeded", "failed", "cancelled")

# the four phases the web app shows, and the pipeline steps inside each
PHASE_OF = {
    "understanding": "understand",
    "first_sources": "research",
    "research": "research",
    "knowledge_insights": "research",
    "preliminary_evaluation": "evaluate",
    "evaluation": "evaluate",
    "evidence_validation": "evaluate",
    "improvement": "evaluate",
    "business": "blueprint",
    "product_design": "blueprint",
    "technical_architect": "blueprint",
    "documentation": "blueprint",
}
# relative weight of each step in the progress bar (roughly its share of a typical run's time)
WEIGHT = {
    "understanding": 1, "first_sources": 1, "research": 4, "knowledge_insights": 1,
    "preliminary_evaluation": 1, "evaluation": 3, "evidence_validation": 1, "improvement": 3,
    "business": 2, "product_design": 2, "technical_architect": 3, "documentation": 3,
}
RUNNING_TEXT = {
    "understanding": "Reading your idea: category, users, features and requirements.",
    "first_sources": "Searching open sources with your own words while the idea is read.",
    "research": "Planning searches, then reading and indexing the pages they point to.",
    "knowledge_insights": "Reranking passages from every source and quoting them word for word.",
    "preliminary_evaluation": "Drafting quick scores from what is known so far.",
    "evaluation": "Scoring six dimensions, each with cited evidence.",
    "evidence_validation": "Checking every citation and claim label.",
    "improvement": "Applying the improvement plan and scoring the new version.",
    "business": "Working out customers, pricing and revenue.",
    "product_design": "Designing flows and screens.",
    "technical_architect": "Choosing the stack, then the architecture, schema and API.",
    "documentation": "Writing the PRD, roadmap and reports.",
}
STATUS_OUT = {"running": "running", "queued": "running", "succeeded": "completed", "failed": "failed",
              "skipped": "skipped"}


# ------------------------------------------------------------------ in-process wake-ups


class _Bus:
    """Wakes the streams of a run from any thread (the analysis runs in worker threads)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = {}

    def subscribe(self, run_id: str) -> asyncio.Event:
        event = asyncio.Event()
        loop = asyncio.get_running_loop()
        with self._lock:
            self._subs.setdefault(run_id, []).append((loop, event))
        return event

    def unsubscribe(self, run_id: str, event: asyncio.Event) -> None:
        with self._lock:
            subs = [s for s in self._subs.get(run_id, []) if s[1] is not event]
            if subs:
                self._subs[run_id] = subs
            else:
                self._subs.pop(run_id, None)

    def notify(self, run_id: str) -> None:
        with self._lock:
            subs = list(self._subs.get(run_id, []))
        for loop, event in subs:
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:  # the stream's loop has closed
                self.unsubscribe(run_id, event)

    def subscribers(self, run_id: str) -> int:
        with self._lock:
            return len(self._subs.get(run_id, []))


bus = _Bus()


def notify(run_id: uuid.UUID | str | None) -> None:
    """Tell open streams of ``run_id`` that the run row changed. Never raises."""
    if run_id is None:
        return
    try:
        bus.notify(str(run_id))
    except Exception:  # noqa: BLE001 - progress events must never break a run
        pass


# ------------------------------------------------------------------ snapshots


def _domain(url: str | None) -> str:
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _publisher(url: str | None, publisher: str | None) -> str:
    host = _domain(url)
    for key, name in (("wikipedia.org", "Wikipedia"), ("ycombinator.com", "Hacker News"),
                      ("github.com", "GitHub"), ("arxiv.org", "arXiv"), ("wikidata.org", "Wikidata"),
                      ("openstreetmap.org", "OpenStreetMap")):
        if host.endswith(key):
            return name
    return publisher or host or "web"


def read_snapshot(db: Session, run_id: uuid.UUID) -> dict | None:
    """Everything a stream needs about a run, read in one short session. None if it is gone."""
    from app.models.agent import AgentRun
    from app.models.evaluation import Evaluation
    from app.models.project import Project, ProjectRequirement, ProjectVersion
    from app.models.research import ResearchSource
    from app.services.evaluation.agent import is_preliminary

    run = db.get(AgentRun, run_id, populate_existing=True)
    if run is None:
        return None
    out = run.output_ref if isinstance(run.output_ref, dict) else {}
    steps = out.get("steps") if isinstance(out.get("steps"), list) else []
    if run.agent_name != "analysis":  # a single-agent run is one step
        steps = [{"step": run.agent_name, "status": run.status, "label": run.agent_name.title()}]
    snap: dict[str, Any] = {
        "run_id": str(run.id),
        "agent_name": run.agent_name,
        "status": run.status,
        "error": run.error_message,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "steps": steps,
        "depth": out.get("depth"),
        "tokens": out.get("tokens"),
        "notices": out.get("notices") or [],
        "errors": out.get("errors") or [],
        "low_confidence": out.get("low_confidence") or [],
        "stopped": out.get("stopped"),
        "seconds": out.get("seconds"),
        "overall_score": out.get("overall_score"),
    }
    done = {s.get("step") for s in steps if s.get("status") == "succeeded"}
    names = {s.get("step") for s in steps}

    version = db.get(ProjectVersion, run.version_id) if run.version_id else None
    if version is not None and "understanding" in done and isinstance(version.structured_idea, dict):
        idea = version.structured_idea
        reqs = db.scalars(select(ProjectRequirement).where(ProjectRequirement.version_id == version.id)).all()
        project = db.get(Project, run.project_id)
        snap["understanding"] = {
            "category": idea.get("category") or (project.category if project else None),
            "problem": (idea.get("problem") or "")[:400],
            "location": idea.get("location") or (project.location if project else None) or None,
            "target_users": (idea.get("target_users") or [])[:5],
            "key_features": (idea.get("key_features") or [])[:6],
            "requirements": sum(1 for r in reqs if r.req_type in ("functional", "non_functional")),
            "assumptions": [r.description for r in reqs if r.req_type in ("assumption", "constraint")][:8],
        }

    if names & {"first_sources", "research", "knowledge_insights"}:
        rows = db.execute(
            select(ResearchSource.id, ResearchSource.title, ResearchSource.url, ResearchSource.publisher,
                   ResearchSource.verified, ResearchSource.retrieved_at)
            .where(ResearchSource.kb == "C", ResearchSource.project_id == run.project_id)
            .order_by(ResearchSource.retrieved_at.desc())
        ).all()
        by: dict[str, int] = {}
        for r in rows:
            name = _publisher(r.url, r.publisher)
            by[name] = by.get(name, 0) + 1
        snap["research"] = {
            "sources_count": len(rows),
            "verified_count": sum(1 for r in rows if r.verified),
            "by_publisher": dict(sorted(by.items(), key=lambda kv: -kv[1])),
            "items": [
                {"id": str(r.id), "title": (r.title or r.url or "")[:160], "url": r.url,
                 "publisher": _publisher(r.url, r.publisher), "verified": bool(r.verified)}
                for r in rows[:12]
            ],
        }

    if version is not None and names & {"preliminary_evaluation", "evaluation"}:
        ev = db.scalar(select(Evaluation).where(Evaluation.version_id == version.id)
                       .order_by(Evaluation.created_at.desc()).limit(1))
        if ev is not None:
            snap["evaluation"] = {
                "overall_score": ev.overall_score,
                "preliminary": is_preliminary(ev),
            }

    if version is not None and names & {"product_design", "technical_architect", "documentation", "business"}:
        from app.models.agent import ProjectArtifact

        types = db.scalars(select(ProjectArtifact.artifact_type).where(ProjectArtifact.version_id == version.id)
                           .group_by(ProjectArtifact.artifact_type)).all()
        snap["artifacts"] = sorted(types)
        snap["artifact_count"] = int(db.scalar(select(func.count(func.distinct(ProjectArtifact.artifact_type)))
                                                .where(ProjectArtifact.version_id == version.id)) or 0)
    return snap


# ------------------------------------------------------------------ events


def progress_pct(snap: dict) -> int:
    if snap.get("status") == "succeeded":
        return 100
    steps = [s for s in snap.get("steps", []) if s.get("status") != "skipped"]
    if not steps:
        return 2
    # steps not reached yet are not in the list; assume the usual full run so the bar does not jump back
    planned = sum(WEIGHT.get(s.get("step"), 1) for s in steps)
    expected = sum(WEIGHT.values()) if snap.get("depth") in (None, "everything", "blueprint") else planned
    total = max(planned, expected * 0.8)
    got = 0.0
    for s in steps:
        w = WEIGHT.get(s.get("step"), 1)
        if s.get("status") in ("succeeded", "failed"):
            got += w
        elif s.get("status") == "running":
            got += w * 0.4
    return max(2, min(99, round(got / total * 100)))


def _elapsed_ms(snap: dict, now: datetime | None = None) -> int:
    started = snap.get("started_at")
    if not started:
        return 0
    try:
        t0 = datetime.fromisoformat(started)
    except ValueError:
        return 0
    end = snap.get("finished_at")
    t1 = datetime.fromisoformat(end) if end else (now or datetime.now(timezone.utc))
    return max(0, int((t1 - t0).total_seconds() * 1000))


def _join(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " & " + names[-1]


def _research_message(r: dict) -> str:
    n = r.get("sources_count", 0)
    where = _join(list(r.get("by_publisher", {}))[:3])
    if not n:
        return "Looking for sources about your idea."
    verified = r.get("verified_count", 0)
    tail = f", {verified} with verified quotes" if verified else ", verifying quotes"
    return f"Found {n} source{'s' if n != 1 else ''} across {where}{tail}."


def _completed_message(step: str, rec: dict, snap: dict) -> tuple[str, dict]:
    label = rec.get("label") or step
    secs = rec.get("seconds")
    took = f" in {secs:g} s" if isinstance(secs, (int, float)) else ""
    payload: dict = {}
    if step == "understanding" and snap.get("understanding"):
        u = snap["understanding"]
        payload = {"understanding": u}
        where = f" in {u['location']}" if u.get("location") else ""
        return (f"Understood a {u.get('category') or 'new'} idea{where} with {u.get('requirements', 0)} "
                f"requirements{took}."), payload
    if step in ("first_sources", "research", "knowledge_insights") and snap.get("research"):
        r = snap["research"]
        payload = {"sources_count": r["sources_count"], "verified_items": r["items"][:6]}
        return f"{label} done{took}: {r['sources_count']} sources so far.", payload
    if step in ("preliminary_evaluation", "evaluation") and snap.get("evaluation"):
        e = snap["evaluation"]
        payload = {"overall_score": e["overall_score"], "preliminary": step == "preliminary_evaluation"}
        kind = "Quick score" if step == "preliminary_evaluation" else "Overall score"
        return f"{kind} {e['overall_score']}/100{took}.", payload
    if PHASE_OF.get(step) == "blueprint" and snap.get("artifacts") is not None:
        payload = {"artifacts": snap["artifacts"]}
    return f"{label} done{took}.", payload


def event(snap: dict, *, step: str, status: str, message: str, payload: dict | None = None,
          now: datetime | None = None) -> dict:
    return {
        "run_id": snap["run_id"],
        "phase": PHASE_OF.get(step, "run"),
        "step": step,
        "status": status,
        "progress_pct": progress_pct(snap),
        "message": message,
        "partial_payload": payload or {},
        "elapsed_ms": _elapsed_ms(snap, now),
    }


def diff_events(prev: dict | None, cur: dict, *, now: datetime | None = None) -> list[dict]:
    """The events that take a client from snapshot ``prev`` (None: nothing seen) to ``cur``."""
    out: list[dict] = []
    before = {s.get("step"): s for s in (prev or {}).get("steps", [])}
    for rec in cur.get("steps", []):
        step = rec.get("step")
        old = before.get(step)
        changed = old is None or old.get("status") != rec.get("status") or old.get("attempt") != rec.get("attempt")
        if not changed:
            continue
        status = STATUS_OUT.get(rec.get("status"), "running")
        if status == "running":
            msg = RUNNING_TEXT.get(step, f"{rec.get('label') or step} is running.")
            if (rec.get("attempt") or 1) > 1:
                msg = f"Retrying: {msg[0].lower()}{msg[1:]}"
            out.append(event(cur, step=step, status="running", message=msg, now=now))
        elif status == "completed":
            msg, payload = _completed_message(step, rec, cur)
            item = event(cur, step=step, status="completed", message=msg, payload=payload, now=now)
            if prev is None:
                item["elapsed_ms"] = 0  # finished before this client connected: no arrival time to show
            out.append(item)
        elif status == "failed":
            out.append(event(cur, step=step, status="failed", now=now,
                             message=f"{rec.get('label') or step} failed: {(rec.get('error') or 'unknown error')[:200]}"))
        else:
            out.append(event(cur, step=step, status="skipped", now=now,
                             message=f"{rec.get('label') or step} skipped: {rec.get('reason') or 'not needed'}."))

    # research progress while pages are read (a step change already carried the same numbers)
    research = cur.get("research")
    old_r = (prev or {}).get("research")
    running = {s.get("step") for s in cur.get("steps", []) if s.get("status") == "running"}
    if research and research.get("sources_count") and research.get("sources_count") != (old_r or {}).get("sources_count") \
            and running & {"first_sources", "research", "knowledge_insights"}:
        out.append(event(cur, step="crawling_sources", status="running", message=_research_message(research),
                         payload={"sources_count": research["sources_count"],
                                  "by_publisher": research["by_publisher"],
                                  "verified_items": research["items"][:6]}, now=now))

    if cur.get("status") in TERMINAL and (prev or {}).get("status") != cur.get("status"):
        ok = cur["status"] == "succeeded"
        payload = {k: cur[k] for k in ("understanding", "research", "evaluation", "artifacts") if cur.get(k)}
        out.append(event(cur, step="analysis", status="completed" if ok else "failed", payload=payload, now=now,
                         message="Analysis complete." if ok else f"The run stopped: {(cur.get('error') or 'see the steps')[:200]}"))
    return out


def sse(data: dict, *, event_name: str | None = None, event_id: int | None = None) -> str:
    import json

    lines = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    if event_name:
        lines.append(f"event: {event_name}")
    lines.append("data: " + json.dumps(data, default=str, separators=(",", ":")))
    return "\n".join(lines) + "\n\n"
