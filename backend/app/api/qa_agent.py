"""QA & Status agent: live diagnostics, visual end-to-end checks and AI fix proposals.

Off unless ``ENABLE_QA_AGENT=true``: while off every route answers 404 before anything else
runs, so production users pay nothing. When on, only product users whose email is in
``QA_AGENT_ADMIN_EMAILS`` or matches an active admin portal account may use it.

Nothing here changes code or real data. ``/analyze-fix`` returns a proposal (root cause,
improvements, a unified diff) for a person to review and apply; the visual test creates its
own ``[QA_TEST]`` user and deletes it, with everything it made, when the run ends.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.config import get_settings
from app.db.session import get_db
from app.models.agent import AgentRun
from app.models.project import Project
from app.models.user import User
from app.services import visual_qa

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent


def require_qa_agent_enabled() -> None:
    if not get_settings().enable_qa_agent:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


def require_qa_admin(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> User:
    settings = get_settings()
    email = (current_user.email or "").lower()
    allowed = {e.strip().lower() for e in settings.qa_agent_admin_emails.split(",") if e.strip()}
    if email in allowed:
        return current_user
    from app.models.admin import AdminUser

    admin = db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == email))
    if admin is not None and admin.status == "active":
        return current_user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "The QA agent is for admins only.")


router = APIRouter(
    prefix="/qa-agent",
    tags=["qa-agent"],
    dependencies=[Depends(require_qa_agent_enabled)],  # runs first: 404 while off
)


# --------------------------------------------------------------------------- status


def _database(db: Session) -> dict:
    started = time.perf_counter()
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        db.rollback()
        return {"ok": False, "detail": str(exc)[:300]}
    out: dict = {"ok": True, "latency_ms": round((time.perf_counter() - started) * 1000, 1)}
    try:
        column = db.execute(text(
            "SELECT data_type, udt_name FROM information_schema.columns "
            "WHERE table_name = 'embeddings' AND column_name = 'embedding' LIMIT 1"
        )).first()
        extension = db.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
        udt = column.udt_name if column else None
        out["vector_store"] = (
            "pgvector" if udt == "vector" else "REAL[] fallback" if udt == "_float4" else "missing"
        )
        out["pgvector_version"] = extension
        out["embeddings"] = int(db.scalar(text("SELECT count(*) FROM embeddings")) or 0)
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        out["vector_store"] = "unknown"
        out["vector_detail"] = str(exc)[:200]
    return out


def _worker() -> dict:
    settings = get_settings()
    if settings.jobs_inline:
        return {"mode": "inline", "ok": True, "detail": "JOBS_INLINE=true: jobs run inside the API process."}
    out: dict = {"mode": "celery"}
    try:
        from redis import Redis

        Redis.from_url(settings.redis_url, socket_timeout=1, socket_connect_timeout=1).ping()
        out["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        return {**out, "ok": False, "redis": "error", "detail": f"Redis: {type(exc).__name__}"}
    try:
        from app.worker.celery_app import celery_app

        replies = celery_app.control.ping(timeout=1.0) or []
        out["workers"] = len(replies)
        out["ok"] = bool(replies)
        out["detail"] = f"{len(replies)} worker(s) answered" if replies else "No Celery worker answered."
    except Exception as exc:  # noqa: BLE001
        out.update(ok=False, detail=f"Celery: {type(exc).__name__}")
    return out


def _llm(db: Session, user: User, probe: bool) -> dict:
    from app.services.llm import get_llm
    from app.services.llm.groq import _all_keys, rate_limit_stats
    from app.services.quota import _start_of_utc_day, daily_limit, tokens_used_today

    settings = get_settings()
    keys = len(_all_keys(settings))
    out: dict = {
        "provider": "groq",
        "fast_model": settings.llm_model_fast,
        "smart_model": settings.llm_model_strong,
        "keys_configured": keys,
        "ok": keys > 0,
        **rate_limit_stats(),
    }
    if probe and keys:
        try:
            ok, detail = get_llm().health()
            out["ok"], out["probe"] = ok, detail
        except Exception as exc:  # noqa: BLE001
            out["ok"], out["probe"] = False, type(exc).__name__
    used = tokens_used_today(db, user.id)
    limit = daily_limit(user)
    platform_today = db.scalar(
        select(func.coalesce(func.sum(func.coalesce(AgentRun.tokens_in, 0) + func.coalesce(AgentRun.tokens_out, 0)), 0))
        .where(AgentRun.parent_run_id.is_(None))
        .where(func.coalesce(AgentRun.started_at, AgentRun.finished_at) >= _start_of_utc_day())
    )
    out["tokens"] = {
        "used_today": used,
        "daily_limit": limit,
        "percent": round(100 * used / limit, 1) if limit else None,
        "platform_today": int(platform_today or 0),
    }
    return out


def _duration(run: AgentRun) -> float | None:
    if run.started_at is None:
        return None
    end = run.finished_at or datetime.now(timezone.utc)
    return round((end - run.started_at).total_seconds(), 1)


def _step(run: AgentRun) -> dict:
    return {
        "id": str(run.id),
        "agent_name": run.agent_name,
        "status": run.status,
        "duration_seconds": _duration(run),
        "error_message": (run.error_message or "")[:600] or None,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "tokens": int(run.tokens_in or 0) + int(run.tokens_out or 0),
    }


def _runs(db: Session) -> dict:
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    started = func.coalesce(AgentRun.started_at, AgentRun.finished_at)
    counts = dict(db.execute(
        select(AgentRun.status, func.count())
        .where(AgentRun.parent_run_id.is_(None))
        .where(started >= since)
        .group_by(AgentRun.status)
    ).all())
    active = db.scalars(
        select(AgentRun)
        .where(AgentRun.parent_run_id.is_(None))
        .where(AgentRun.status.in_(("queued", "running", "retrying")))
        .order_by(AgentRun.started_at.desc().nulls_first())
        .limit(5)
    ).all()
    titles = dict(db.execute(
        select(Project.id, Project.title).where(Project.id.in_([r.project_id for r in active]))
    ).all()) if active else {}
    active_out = []
    for run in active:
        steps = db.scalars(
            select(AgentRun).where(AgentRun.parent_run_id == run.id)
            .order_by(AgentRun.started_at.asc().nulls_last(), AgentRun.id)
        ).all()
        active_out.append({**_step(run), "project_title": titles.get(run.project_id),
                           "steps": [_step(s) for s in steps]})
    failed = db.scalars(
        select(AgentRun)
        .where(AgentRun.status == "failed")
        .where(started >= since)
        .order_by(started.desc())
        .limit(8)
    ).all()
    finished = db.scalars(
        select(AgentRun)
        .where(AgentRun.status == "succeeded")
        .where(AgentRun.started_at.is_not(None), AgentRun.finished_at.is_not(None))
        .where(started >= since)
        .order_by((AgentRun.finished_at - AgentRun.started_at).desc())
        .limit(5)
    ).all()
    return {
        "last_24h": {name: int(counts.get(name, 0)) for name in ("queued", "running", "retrying", "succeeded", "failed")},
        "active": active_out,
        "recent_failures": [_step(r) for r in failed],
        "slowest_steps": [_step(r) for r in finished],
    }


@router.get("/status")
def qa_status(
    probe_llm: bool = Query(False, description="Also call Groq's /models (one network round trip)."),
    db: Session = Depends(get_db),
    user: User = Depends(require_qa_admin),
) -> dict:
    """A quick health snapshot: API, database and vector store, worker, Groq, runs."""
    started = time.perf_counter()
    settings = get_settings()
    out = {
        "api": {"ok": True, "environment": settings.environment, "version": "0.5.0"},
        "database": _database(db),
        "worker": _worker(),
        "llm": _llm(db, user, probe_llm),
        "runs": _runs(db),
        "visual_test": _current_test_summary(),
        "checked_at": datetime.now(timezone.utc),
    }
    out["api"]["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return out


# --------------------------------------------------------------------------- visual test

_TESTS: dict[str, visual_qa.VisualTestReport] = {}
_TESTS_LOCK = threading.Lock()
_KEEP_REPORTS = 5


class VisualTestRequest(BaseModel):
    include_pipeline: bool = False  # Understanding + Research: real Groq calls, a few minutes
    mobile: bool = True
    wait: bool = False  # run inside the request and return the finished report


def _running() -> visual_qa.VisualTestReport | None:
    return next((r for r in _TESTS.values() if r.status == "running"), None)


def _current_test_summary() -> dict | None:
    latest = max(_TESTS.values(), key=lambda r: r.started_at, default=None)
    if latest is None:
        return None
    return {"id": latest.id, "status": latest.status, "started_at": latest.started_at,
            "finished_at": latest.finished_at, "summary": latest.summary.model_dump()}


def execute_visual_test(report_id: str, options: visual_qa.VisualTestOptions) -> visual_qa.VisualTestReport:
    settings = get_settings()
    report_dir = Path(settings.qa_agent_report_dir)
    if not report_dir.is_absolute():
        report_dir = BACKEND_DIR / report_dir
    try:
        report = visual_qa.run_in_subprocess(options, report_id, report_dir, settings.qa_agent_timeout_seconds)
    except Exception as exc:  # noqa: BLE001 - surface it in the report instead
        logger.exception("visual test crashed")
        report = visual_qa.VisualTestReport(
            id=report_id, base_url=options.base_url, started_at=datetime.now(timezone.utc),
            status="error", error=f"{type(exc).__name__}: {exc}",
        ).finish()
    with _TESTS_LOCK:
        _TESTS[report_id] = report
        for old in sorted(_TESTS.values(), key=lambda r: r.started_at)[:-_KEEP_REPORTS]:
            _TESTS.pop(old.id, None)
    return report


@router.post("/visual-test", status_code=status.HTTP_202_ACCEPTED)
def start_visual_test(
    payload: VisualTestRequest | None = None,
    _user: User = Depends(require_qa_admin),
) -> dict:
    """Start the headless visual suite; poll ``GET /qa-agent/visual-test/{id}`` for the report."""
    payload = payload or VisualTestRequest()
    settings = get_settings()
    options = visual_qa.VisualTestOptions(
        base_url=settings.qa_agent_web_url, api_url=settings.qa_agent_api_url,
        include_pipeline=payload.include_pipeline, mobile=payload.mobile,
    )
    with _TESTS_LOCK:
        if _running() is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "A visual test is already running.")
        report_id = uuid.uuid4().hex[:12]
        _TESTS[report_id] = visual_qa.VisualTestReport(
            id=report_id, base_url=options.base_url, include_pipeline=options.include_pipeline,
            started_at=datetime.now(timezone.utc),
        )
    if payload.wait:
        return execute_visual_test(report_id, options).model_dump(mode="json")
    # a thread works with JOBS_INLINE and with Celery alike; the browser runs in a child process
    threading.Thread(target=execute_visual_test, args=(report_id, options), daemon=True,
                     name=f"visual-qa-{report_id}").start()
    return {"id": report_id, "status": "running"}


@router.get("/visual-test/{report_id}")
def read_visual_test(report_id: str, _user: User = Depends(require_qa_admin)) -> dict:
    report = _TESTS.get(report_id)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such visual test.")
    return report.model_dump(mode="json")


# --------------------------------------------------------------------------- analyze & fix


class FailureReport(BaseModel):
    step_name: str = Field(min_length=1, max_length=200)
    url: str | None = Field(default=None, max_length=500)
    console_errors: list[str] = Field(default_factory=list, max_length=30)
    network_failures: list[str] = Field(default_factory=list, max_length=30)
    layout_issues: list[str] = Field(default_factory=list, max_length=30)
    dom_snippet: str | None = Field(default=None, max_length=6000)
    pipeline_error: str | None = Field(default=None, max_length=4000)
    duration_seconds: float | None = None
    notes: str | None = Field(default=None, max_length=2000)


class Improvement(BaseModel):
    priority: int = Field(ge=1, le=10, description="1 is the most important")
    title: str
    detail: str
    file: str | None = None


class FixSuggestion(BaseModel):
    root_cause: str = Field(min_length=1)
    severity: Literal["low", "medium", "high", "critical"]
    ux_or_code_improvements: list[Improvement] = Field(min_length=1, max_length=8)
    suggested_patch: str = Field(description="A unified git diff, or exact file-level code to change")


# where the code behind a page lives, so the model sees the file it is asked to fix
ROUTE_FILES: list[tuple[str, str]] = [
    ("/login", "frontend/components/auth/AuthForm.tsx"),
    ("/register", "frontend/components/auth/AuthForm.tsx"),
    ("/dashboard", "frontend/app/(app)/dashboard/page.tsx"),
    ("/understand", "frontend/app/(app)/projects/[id]/understand/page.tsx"),
    ("/research", "frontend/app/(app)/projects/[id]/research/page.tsx"),
    ("/evaluation", "frontend/app/(app)/projects/[id]/evaluation/page.tsx"),
    ("/blueprint", "frontend/app/(app)/projects/[id]/blueprint/page.tsx"),
    ("/run", "frontend/app/(app)/projects/[id]/run/page.tsx"),
    ("/projects/", "frontend/app/(app)/projects/[id]/page.tsx"),
]
# pipeline steps (agent_runs.agent_name) and the code that runs them; most specific first
AGENT_FILES = {
    "knowledge_insights": "backend/app/services/nlp/enrichment.py",
    "enrichment": "backend/app/services/nlp/enrichment.py",
    "first_sources": "backend/app/services/research/agent.py",
    "research": "backend/app/services/research/agent.py",
    "understanding": "backend/app/services/nlp/pipeline.py",
    "requirements": "backend/app/services/nlp/pipeline.py",
    "evaluation": "backend/app/services/evaluation/agent.py",
    "improve": "backend/app/services/evaluation/improve.py",
    "blueprint": "backend/app/services/blueprint/agent.py",
    "export": "backend/app/services/export/__init__.py",
    "analysis": "backend/app/services/orchestrator/graph.py",
}
EXCERPT_CHARS = 2500  # Groq's free tier counts prompt + reply against ~8k tokens a minute


def related_file(report: FailureReport) -> str | None:
    """The repository file most likely behind the failure (read only, never written)."""
    url = report.url or ""
    for marker, path in ROUTE_FILES:
        if marker in url:
            return path
    name = report.step_name.lower()
    for marker, path in AGENT_FILES.items():
        if marker in name:
            return path
    return None


def _excerpt(path: str | None) -> str | None:
    if not path:
        return None
    file = (REPO_DIR / path).resolve()
    if REPO_DIR.resolve() not in file.parents or not file.is_file():
        return None
    return file.read_text(encoding="utf-8", errors="replace")[:EXCERPT_CHARS]


SYSTEM_PROMPT = (
    "You are a senior engineer reviewing a failed end-to-end check of IdeaForm, a Next.js 15 web app "
    "(frontend/, Tailwind v4, design tokens in globals.css) with a FastAPI backend (backend/app, "
    "SQLAlchemy, PostgreSQL + pgvector, LangGraph orchestration in backend/app/services/orchestrator/graph.py, "
    "Groq LLM on a free tier of about 8k tokens a minute). A full analysis runs understanding, research "
    "(open-web discovery, crawling, embedding), evaluation and blueprint steps. Diagnose the most likely "
    "root cause from the evidence only and say when the evidence is thin; never invent files or config: "
    "name only paths shown to you or listed here. Rate severity: critical = users blocked or data at risk, high = a core flow broken, "
    "medium = degraded or misleading, low = cosmetic. List concrete improvements, most important first. "
    "suggested_patch is a proposal a human will review: prefer a minimal unified diff against the file "
    "shown (paths relative to the repository root); if you cannot write a safe diff, give the exact code "
    "to change and where."
)


def _prompt(report: FailureReport, path: str | None, excerpt: str | None) -> str:
    def block(title: str, items: list[str] | str | None) -> str:
        if not items:
            return ""
        body = "\n".join(f"- {i[:400]}" for i in items[:12]) if isinstance(items, list) else items
        return f"\n## {title}\n{body}\n"

    parts = [f"# Failed step: {report.step_name}", f"URL: {report.url or 'n/a'}"]
    if report.duration_seconds is not None:
        parts.append(f"Duration: {report.duration_seconds} s")
    text_ = "\n".join(parts)
    text_ += block("Console errors", report.console_errors)
    text_ += block("Failed network requests", report.network_failures)
    text_ += block("Layout issues", report.layout_issues)
    text_ += block("Pipeline (LangGraph) step error", report.pipeline_error)
    text_ += block("Notes", report.notes)
    if report.dom_snippet:
        text_ += f"\n## DOM snippet\n```html\n{report.dom_snippet[:2000]}\n```\n"
    if excerpt:
        text_ += f"\n## Start of {path}\n```\n{excerpt}\n```\n"
    return text_


@router.post("/analyze-fix")
def analyze_fix(report: FailureReport, _user: User = Depends(require_qa_admin)) -> dict:
    """Ask Groq's smart tier for a diagnosis and a patch proposal. Nothing is written to disk."""
    from app.services.llm import ChatMessage, generate_json, get_llm
    from app.services.llm.base import LLMError, LLMNotConfigured, LLMTier

    path = related_file(report)
    excerpt = _excerpt(path)
    messages = [ChatMessage.system(SYSTEM_PROMPT), ChatMessage.user(_prompt(report, path, excerpt))]
    try:
        suggestion, result = generate_json(
            get_llm(), messages, FixSuggestion, tier=LLMTier.STRONG,
            max_tokens=2500, reasoning_effort="low",
        )
    except LLMNotConfigured as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc))
    except LLMError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"The model did not return a usable fix: {str(exc)[:300]}")
    suggestion.ux_or_code_improvements.sort(key=lambda i: i.priority)
    return {
        **suggestion.model_dump(),
        "related_file": path,
        "model": result.model,
        "tokens": result.tokens_in + result.tokens_out,
        "applied": False,  # a proposal only: a person reviews and applies it
    }
