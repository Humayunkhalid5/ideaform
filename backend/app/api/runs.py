"""Background run status and run tracking (FR-ORC-2, FR-ORC-3)."""

from __future__ import annotations

import asyncio
import json
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import SessionLocal, get_db
from app.models.agent import AgentRun
from app.models.project import Project
from app.models.user import User
from app.services import run_events

router = APIRouter(prefix="/runs", tags=["runs"])


def run_dict(run: AgentRun) -> dict:
    seconds = None
    if run.started_at and run.finished_at:
        seconds = round((run.finished_at - run.started_at).total_seconds(), 1)
    return {
        "id": str(run.id),
        "project_id": str(run.project_id),
        "version_id": str(run.version_id) if run.version_id else None,
        "parent_run_id": str(run.parent_run_id) if run.parent_run_id else None,
        "agent_name": run.agent_name,
        "status": run.status,
        "model_name": run.model_name,
        "prompt_version": run.prompt_version,
        "tokens_in": run.tokens_in,
        "tokens_out": run.tokens_out,
        "error_message": run.error_message,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "duration_seconds": seconds,
        "input": run.input_ref,
        "output": run.output_ref,
    }


# kept for older imports
_run_dict = run_dict


STREAM_MAX_SECONDS = 15 * 60  # the client reconnects after this; keeps stuck sockets from piling up


def _owned_run(db: Session, run_id: uuid.UUID, user: User) -> AgentRun:
    run = db.get(AgentRun, run_id)
    project = db.get(Project, run.project_id) if run is not None else None
    if run is None or project is None or project.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found.")
    return run


def _snapshot(run_id: uuid.UUID) -> dict | None:
    with SessionLocal() as db:
        return run_events.read_snapshot(db, run_id)


async def _event_stream(run_id: uuid.UUID, request: Request):
    """Snapshots on every change (woken by the orchestrator, or polled each second), the step
    events between them, a heartbeat every 10 s of silence, and ``end`` when the run is over."""
    key = str(run_id)
    wake = run_events.bus.subscribe(key)
    opened = time.monotonic()
    last_sent = opened
    seq = 0
    prev: dict | None = None
    prev_json = ""
    try:
        yield "retry: 3000\n\n"
        while True:
            wake.clear()
            snap = await asyncio.to_thread(_snapshot, run_id)
            if snap is None:
                yield run_events.sse({"run_id": key, "message": "Run not found."}, event_name="error")
                return
            for item in run_events.diff_events(prev, snap):
                seq += 1
                yield run_events.sse(item, event_name="progress", event_id=seq)
                last_sent = time.monotonic()
            as_json = json.dumps(snap, sort_keys=True, default=str)
            if as_json != prev_json:
                seq += 1
                yield run_events.sse({**snap, "progress_pct": run_events.progress_pct(snap)},
                                     event_name="snapshot", event_id=seq)
                last_sent = time.monotonic()
                prev_json = as_json
            prev = snap
            if snap["status"] in run_events.TERMINAL:
                yield run_events.sse({"run_id": key, "status": snap["status"]}, event_name="end")
                return
            if time.monotonic() - opened > STREAM_MAX_SECONDS or await request.is_disconnected():
                return
            try:
                await asyncio.wait_for(wake.wait(), timeout=run_events.POLL_SECONDS)
                await asyncio.sleep(0.15)  # a burst of writes becomes one read
            except asyncio.TimeoutError:
                pass
            if time.monotonic() - last_sent >= run_events.HEARTBEAT_SECONDS:
                yield run_events.sse({"run_id": key, "t": round(time.monotonic() - opened, 1)},
                                     event_name="heartbeat")
                last_sent = time.monotonic()
    finally:
        run_events.bus.unsubscribe(key, wake)


@router.get("/{run_id}/stream")
def stream_run(
    run_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    """Live progress of a run as Server-Sent Events (``progress``, ``snapshot``, ``heartbeat``, ``end``).

    Works with ``JOBS_INLINE=true`` (instant, woken in-process) and with Celery (polled once a
    second). ``GET /runs/{run_id}`` stays the polling fallback with the same data.
    """
    _owned_run(db, run_id, current_user)
    return StreamingResponse(
        _event_stream(run_id, request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


@router.get("/{run_id}")
def read_run(
    run_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    run = db.get(AgentRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found.")

    project = db.get(Project, run.project_id)
    if project is None or project.user_id != current_user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found.")

    out = run_dict(run)
    children = db.scalars(
        select(AgentRun).where(AgentRun.parent_run_id == run.id)
        .order_by(AgentRun.started_at.asc().nulls_last(), AgentRun.id)
    ).all()
    out["steps"] = [run_dict(c) for c in children]
    return out


@router.get("/project/{project_id}")
def list_project_runs(
    project_id: uuid.UUID,
    agent_name: str | None = None,
    limit: int = 10,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[dict]:
    """Recent runs of one project (newest first), optionally for one agent."""
    project = db.get(Project, project_id)
    if project is None or project.user_id != current_user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    stmt = select(AgentRun).where(AgentRun.project_id == project_id)
    if agent_name:
        stmt = stmt.where(AgentRun.agent_name == agent_name)
    stmt = stmt.order_by(AgentRun.started_at.desc().nulls_last(), AgentRun.id).limit(min(max(limit, 1), 50))
    return [run_dict(r) for r in db.scalars(stmt)]
