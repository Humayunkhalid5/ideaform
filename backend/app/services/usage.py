"""Per-user daily usage (``usage_daily``) and plan limits.

Usage is recorded by a session hook, so no analysis code had to change: when an
``agent_runs`` row gets its ``finished_at`` (and it is a top-level run; analysis steps are
summed into their parent run), its tokens and one run are added to the owner's row for that
UTC day. A finished scrape job adds its fetched pages.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import event, func, inspect, select, text
from sqlalchemy.orm import Session

from app.models.agent import AgentRun
from app.models.billing import Plan, UsageDaily
from app.models.project import Project
from app.models.scrape import ScrapeJob
from app.models.user import User

logger = logging.getLogger(__name__)

_UPSERT = text(
    """
    INSERT INTO usage_daily (user_id, day, tokens_in, tokens_out, runs, research_pages)
    SELECT p.user_id, :day, :tin, :tout, :runs, :pages FROM projects p WHERE p.id = :pid
    ON CONFLICT (user_id, day) DO UPDATE SET
        tokens_in = usage_daily.tokens_in + EXCLUDED.tokens_in,
        tokens_out = usage_daily.tokens_out + EXCLUDED.tokens_out,
        runs = usage_daily.runs + EXCLUDED.runs,
        research_pages = usage_daily.research_pages + EXCLUDED.research_pages
    """
)


def _just_finished(obj) -> bool:
    if obj.finished_at is None:
        return False
    state = inspect(obj)
    if state.pending:
        return True
    history = state.attrs.finished_at.history
    return bool(history.added) and not any(v is not None for v in history.deleted)


def _day(moment: datetime) -> date:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).date()


@event.listens_for(Session, "before_flush")
def _record_usage(session: Session, _flush_context, _instances) -> None:
    rows = []
    for obj in list(session.new) + list(session.dirty):
        if isinstance(obj, AgentRun) and obj.parent_run_id is None and obj.project_id and _just_finished(obj):
            rows.append({"pid": obj.project_id, "day": _day(obj.finished_at), "tin": int(obj.tokens_in or 0),
                         "tout": int(obj.tokens_out or 0), "runs": 1, "pages": 0})
        elif isinstance(obj, ScrapeJob) and obj.project_id and _just_finished(obj) and obj.pages_fetched:
            rows.append({"pid": obj.project_id, "day": _day(obj.finished_at), "tin": 0, "tout": 0,
                         "runs": 0, "pages": int(obj.pages_fetched)})
    if not rows:
        return
    try:
        conn = session.connection()
        with conn.begin_nested():
            for row in rows:
                conn.execute(_UPSERT, row)
    except Exception as exc:  # noqa: BLE001 - usage accounting must never break a run
        logger.warning("could not record usage: %s", exc)


# ------------------------------------------------------------------ reading usage


def month_start(today: date | None = None) -> date:
    today = today or datetime.now(timezone.utc).date()
    return today.replace(day=1)


def runs_this_month(db: Session, user_id) -> int:
    return int(
        db.scalar(
            select(func.coalesce(func.sum(UsageDaily.runs), 0))
            .where(UsageDaily.user_id == user_id, UsageDaily.day >= month_start())
        )
        or 0
    )


def usage_series(db: Session, user_id, days: int = 30) -> list[dict]:
    start = datetime.now(timezone.utc).date() - timedelta(days=days - 1)
    rows = {
        r.day: r
        for r in db.scalars(
            select(UsageDaily).where(UsageDaily.user_id == user_id, UsageDaily.day >= start).order_by(UsageDaily.day)
        )
    }
    out = []
    for i in range(days):
        day = start + timedelta(days=i)
        r = rows.get(day)
        out.append({
            "day": day.isoformat(),
            "tokens_in": r.tokens_in if r else 0,
            "tokens_out": r.tokens_out if r else 0,
            "tokens": (r.tokens_in + r.tokens_out) if r else 0,
            "runs": r.runs if r else 0,
            "research_pages": r.research_pages if r else 0,
        })
    return out


def user_plan(db: Session, user: User) -> Plan | None:
    if user.plan_id is None:
        return None
    return db.get(Plan, user.plan_id)


def next_month_reset() -> datetime:
    start = month_start()
    nxt = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return datetime.combine(nxt, time.min, tzinfo=timezone.utc)


def ensure_plan_run_limit(db: Session, user: User) -> None:
    """429 when the plan's monthly run allowance is used up."""
    plan = user_plan(db, user)
    if plan is None or not plan.max_runs_per_month:
        return
    used = runs_this_month(db, user.id)
    if used >= plan.max_runs_per_month:
        reset = next_month_reset()
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Your {plan.name} plan includes {plan.max_runs_per_month} runs a month and all are used. "
            f"It resets on {reset:%d %b %Y} (UTC).",
            headers={"Retry-After": str(int((reset - datetime.now(timezone.utc)).total_seconds()))},
        )


def ensure_plan_project_limit(db: Session, user: User) -> None:
    plan = user_plan(db, user)
    if plan is None or not plan.max_projects:
        return
    count = db.scalar(select(func.count()).select_from(Project).where(Project.user_id == user.id)) or 0
    if count >= plan.max_projects:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Your {plan.name} plan allows {plan.max_projects} projects. Delete one or change plan to add more.",
        )


def limits_summary(db: Session, user: User) -> dict:
    """What /auth/me and the usage meter show."""
    from app.services.quota import daily_limit, tokens_used_today

    plan = user_plan(db, user)
    projects = db.scalar(select(func.count()).select_from(Project).where(Project.user_id == user.id)) or 0
    return {
        "plan": {"key": plan.key, "name": plan.name} if plan else None,
        "daily_token_limit": daily_limit(user, plan),
        "tokens_today": tokens_used_today(db, user.id),
        "max_runs_per_month": plan.max_runs_per_month if plan else None,
        "runs_this_month": runs_this_month(db, user.id),
        "max_projects": plan.max_projects if plan else None,
        "projects": int(projects),
    }


__all__ = ["AgentRun", "ensure_plan_project_limit", "ensure_plan_run_limit", "limits_summary", "usage_series"]
