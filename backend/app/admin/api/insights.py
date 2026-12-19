"""Metrics for the overview, system health and the audit log (with CSV export)."""

from __future__ import annotations

import csv
import io
import json
import time
import uuid
from datetime import date, datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.admin.core.deps import AdminContext, Page, paginate, require
from app.config import get_settings
from app.db.session import get_db
from app.models.admin import AdminUser
from app.models.agent import AgentRun
from app.models.audit import AuditLog
from app.models.billing import Plan, UsageDaily
from app.models.project import Project
from app.models.support import SupportTicket
from app.models.user import User
from app.services.audit import snapshot

router = APIRouter(tags=["admin insights"])
OPEN_STATES = ("open", "pending", "on_hold")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _day_series(rows: dict, days: int) -> list[dict]:
    start = _now().date() - timedelta(days=days - 1)
    return [{"day": (start + timedelta(days=i)).isoformat(), "value": int(rows.get(start + timedelta(days=i), 0))}
            for i in range(days)]


@router.get("/metrics/overview")
def overview(db: Session = Depends(get_db), ctx: AdminContext = Depends(require("dashboard.read"))) -> dict:
    now = _now()
    today = now.date()
    count = lambda q: int(db.scalar(q) or 0)  # noqa: E731
    users_total = count(select(func.count()).select_from(User).where(User.status != "deleted"))
    active_7d = count(select(func.count()).select_from(User).where(User.last_seen_at >= now - timedelta(days=7)))
    signups_7d = count(select(func.count()).select_from(User).where(User.created_at >= now - timedelta(days=7)))
    suspended = count(select(func.count()).select_from(User).where(User.status == "suspended"))
    runs_today = count(select(func.count()).select_from(AgentRun).where(
        AgentRun.parent_run_id.is_(None), AgentRun.started_at >= datetime.combine(today, datetime.min.time(), timezone.utc)))
    failed_24h = count(select(func.count()).select_from(AgentRun).where(
        AgentRun.parent_run_id.is_(None), AgentRun.status == "failed", AgentRun.finished_at >= now - timedelta(hours=24)))
    running = count(select(func.count()).select_from(AgentRun).where(
        AgentRun.parent_run_id.is_(None), AgentRun.status.in_(("queued", "running"))))
    tokens_today = count(select(func.coalesce(func.sum(UsageDaily.tokens_in + UsageDaily.tokens_out), 0))
                         .where(UsageDaily.day == today))
    open_tickets = count(select(func.count()).select_from(SupportTicket).where(SupportTicket.status.in_(OPEN_STATES)))
    breaching = count(select(func.count()).select_from(SupportTicket).where(
        SupportTicket.status.in_(OPEN_STATES), SupportTicket.first_response_at.is_(None), SupportTicket.sla_due_at <= now))
    paid = count(select(func.count()).select_from(User).join(Plan, Plan.id == User.plan_id)
                 .where(Plan.price_cents > 0, User.status == "active"))
    mrr = count(select(func.coalesce(func.sum(Plan.price_cents), 0)).select_from(User)
                .join(Plan, Plan.id == User.plan_id).where(Plan.price_cents > 0, User.status == "active",
                                                           Plan.interval == "month"))
    failed = db.execute(
        select(AgentRun, Project.title, User.email).join(Project, Project.id == AgentRun.project_id)
        .join(User, User.id == Project.user_id)
        .where(AgentRun.parent_run_id.is_(None), AgentRun.status == "failed")
        .order_by(AgentRun.finished_at.desc().nulls_last()).limit(6)).all()
    sla = db.execute(
        select(SupportTicket, User.email).outerjoin(User, User.id == SupportTicket.user_id)
        .where(SupportTicket.status.in_(OPEN_STATES), SupportTicket.first_response_at.is_(None),
               SupportTicket.sla_due_at <= now)
        .order_by(SupportTicket.sla_due_at).limit(6)).all()
    return {
        "kpis": {
            "users": users_total, "active_7d": active_7d, "signups_7d": signups_7d, "suspended": suspended,
            "runs_today": runs_today, "runs_in_progress": running, "failed_runs_24h": failed_24h,
            "tokens_today": tokens_today, "open_tickets": open_tickets, "sla_breaching": breaching,
            "paid_users": paid, "mrr_cents": mrr,
        },
        "failed_runs": [{"id": str(r.id), "project_id": str(r.project_id), "project_title": t, "user_email": e,
                         "agent_name": r.agent_name, "error_message": r.error_message,
                         "finished_at": r.finished_at.isoformat() if r.finished_at else None} for r, t, e in failed],
        "sla_breaches": [{"id": str(t.id), "number": t.number, "subject": t.subject, "priority": t.priority,
                          "user_email": e, "sla_due_at": t.sla_due_at.isoformat() if t.sla_due_at else None}
                         for t, e in sla],
    }


@router.get("/metrics/signups")
def signups(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db),
            ctx: AdminContext = Depends(require("metrics.read"))) -> list[dict]:
    start = _now() - timedelta(days=days)
    day = func.date(func.timezone("UTC", User.created_at))
    rows = dict(db.execute(select(day, func.count()).where(User.created_at >= start).group_by(day)).all())
    return _day_series(rows, days)


@router.get("/metrics/usage")
def usage(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db),
          ctx: AdminContext = Depends(require("metrics.read"))) -> list[dict]:
    start = _now().date() - timedelta(days=days - 1)
    rows = {r.day: r for r in db.execute(
        select(UsageDaily.day, func.sum(UsageDaily.tokens_in + UsageDaily.tokens_out).label("tokens"),
               func.sum(UsageDaily.runs).label("runs"), func.count(func.distinct(UsageDaily.user_id)).label("users"))
        .where(UsageDaily.day >= start).group_by(UsageDaily.day)).all()}
    out = []
    for i in range(days):
        d: date = start + timedelta(days=i)
        r = rows.get(d)
        out.append({"day": d.isoformat(), "tokens": int(r.tokens or 0) if r else 0, "runs": int(r.runs or 0) if r else 0,
                    "active_users": int(r.users or 0) if r else 0})
    return out


@router.get("/metrics/runs")
def runs(days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db),
         ctx: AdminContext = Depends(require("metrics.read"))) -> dict:
    start = _now() - timedelta(days=days)
    base = select(AgentRun).where(AgentRun.parent_run_id.is_(None), AgentRun.started_at >= start).subquery()
    by_status = dict(db.execute(select(base.c.status, func.count()).group_by(base.c.status)).all())
    by_agent = db.execute(select(base.c.agent_name, func.count(), func.avg(
        func.extract("epoch", base.c.finished_at - base.c.started_at))).group_by(base.c.agent_name)).all()
    return {"by_status": {k: int(v) for k, v in by_status.items()},
            "by_agent": [{"agent_name": a, "runs": int(n), "avg_seconds": round(float(s), 1) if s else None}
                         for a, n, s in by_agent]}


# ------------------------------------------------------------------ system


def _probe(fn) -> dict:
    started = time.perf_counter()
    try:
        detail = fn()
        return {"status": "ok", "ms": round((time.perf_counter() - started) * 1000, 1), **(detail or {})}
    except Exception as exc:  # noqa: BLE001 - shown on the system page
        return {"status": "down", "ms": round((time.perf_counter() - started) * 1000, 1), "error": str(exc)[:200]}


@router.get("/system/health")
def system_health(db: Session = Depends(get_db), ctx: AdminContext = Depends(require("system.read"))) -> dict:
    settings = get_settings()

    def postgres() -> dict:
        version = db.execute(text("SHOW server_version")).scalar()
        size = db.execute(text("SELECT pg_size_pretty(pg_database_size(current_database()))")).scalar()
        rev = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
        return {"version": version, "size": size, "migration": rev}

    def redis_check() -> dict:
        import redis

        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=0.5, socket_timeout=0.5)
        client.ping()
        return {"queues": {q: int(client.llen(q)) for q in ("ideaform", "admin")}}

    def product_api() -> dict:
        url = settings.main_api_internal_url.rstrip("/") + "/health"
        r = httpx.get(url, timeout=3)
        r.raise_for_status()
        return {"url": settings.main_api_internal_url}

    def groq() -> dict:
        from app.services.llm.groq import _all_keys

        keys = len(_all_keys(settings))
        if not keys:
            raise RuntimeError("no Groq API key configured")
        r = httpx.get("https://status.groq.com/api/v2/status.json", timeout=4)
        indicator = r.json().get("status", {}).get("description") if r.status_code == 200 else f"HTTP {r.status_code}"
        return {"keys_configured": keys, "provider_status": indicator}  # never the keys themselves

    redis_state = _probe(redis_check)
    if settings.jobs_inline and redis_state["status"] == "down":
        redis_state = {**redis_state, "status": "not_used", "note": "JOBS_INLINE=true: jobs run inside the API"}
    return {
        "checked_at": _now().isoformat(),
        "services": {
            "admin_api": {"status": "ok", "environment": settings.environment},
            "product_api": _probe(product_api),
            "postgres": _probe(postgres),
            "redis": redis_state,
            "llm_provider": _probe(groq),
        },
        "jobs_inline": settings.jobs_inline,
    }


@router.get("/system/queues")
def system_queues(db: Session = Depends(get_db), ctx: AdminContext = Depends(require("system.read"))) -> dict:
    stuck_after = _now() - timedelta(hours=2)
    by_status = dict(db.execute(select(AgentRun.status, func.count()).where(AgentRun.parent_run_id.is_(None),
                                AgentRun.status.in_(("queued", "running", "retrying"))).group_by(AgentRun.status)).all())
    stuck = int(db.scalar(select(func.count()).select_from(AgentRun).where(
        AgentRun.parent_run_id.is_(None), AgentRun.status.in_(("queued", "running")),
        func.coalesce(AgentRun.started_at, stuck_after) < stuck_after)) or 0)
    return {"runs": {k: int(v) for k, v in by_status.items()}, "stuck_runs": stuck}


# ------------------------------------------------------------------ audit


def _audit_query(actor_id: uuid.UUID | None, action: str | None, target_type: str | None, target_id: str | None,
                 date_from: date | None, date_to: date | None):
    query = select(AuditLog, AdminUser.email).outerjoin(
        AdminUser, (AdminUser.id == AuditLog.actor_id) & (AuditLog.actor_type == "admin")
    ).order_by(AuditLog.created_at.desc())
    if actor_id:
        query = query.where(AuditLog.actor_id == actor_id)
    if action:
        query = query.where(AuditLog.action.like(f"{action}%"))
    if target_type:
        query = query.where(AuditLog.target_type == target_type)
    if target_id:
        query = query.where(AuditLog.target_id == target_id)
    if date_from:
        query = query.where(AuditLog.created_at >= date_from)
    if date_to:
        query = query.where(func.date(AuditLog.created_at) <= date_to)
    return query


@router.get("/audit")
def audit_list(page: Page = Depends(), actor_id: uuid.UUID | None = None, action: str | None = None,
               target_type: str | None = None, target_id: str | None = None, date_from: date | None = None,
               date_to: date | None = None, db: Session = Depends(get_db),
               ctx: AdminContext = Depends(require("audit.read"))) -> dict:
    query = _audit_query(actor_id, action, target_type, target_id, date_from, date_to)
    return paginate(db, query, page, lambda row: {**snapshot(row[0]), "actor_email": row[1]})


@router.get("/audit/export")
def audit_export(actor_id: uuid.UUID | None = None, action: str | None = None, target_type: str | None = None,
                 target_id: str | None = None, date_from: date | None = None, date_to: date | None = None,
                 db: Session = Depends(get_db), ctx: AdminContext = Depends(require("audit.read"))) -> StreamingResponse:
    query = _audit_query(actor_id, action, target_type, target_id, date_from, date_to).limit(50_000)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["created_at", "actor_type", "actor_id", "actor_email", "action", "target_type", "target_id",
                     "reason", "ip", "before", "after"])
    for row, email in db.execute(query).all():
        writer.writerow([row.created_at.isoformat(), row.actor_type, row.actor_id or "", email or "", row.action,
                         row.target_type or "", row.target_id or "", row.reason or "", row.ip or "",
                         json.dumps(row.before) if row.before is not None else "",
                         json.dumps(row.after) if row.after is not None else ""])
    filename = f"ideaform-audit-{_now():%Y%m%d-%H%M}.csv"
    return StreamingResponse(iter([buffer.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})
