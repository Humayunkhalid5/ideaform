"""Daily LLM token budget per user (SRS: DAILY_TOKEN_LIMIT_PER_USER)."""

from __future__ import annotations

from datetime import datetime, time, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.agent import AgentRun
from app.models.project import Project
from app.models.user import User


def _start_of_utc_day(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return datetime.combine(now.date(), time.min, tzinfo=timezone.utc)


def tokens_used_today(db: Session, user_id) -> int:
    """Tokens (in + out) spent by the user's runs since 00:00 UTC."""
    total = db.scalar(
        select(
            func.coalesce(
                func.sum(
                    func.coalesce(AgentRun.tokens_in, 0) + func.coalesce(AgentRun.tokens_out, 0)
                ),
                0,
            )
        )
        .join(Project, Project.id == AgentRun.project_id)
        .where(Project.user_id == user_id)
        .where(func.coalesce(AgentRun.started_at, AgentRun.finished_at) >= _start_of_utc_day())
    )
    return int(total or 0)


def daily_limit(user: User, plan=None) -> int:
    """The user's own limit (set at sign-up or by an admin), else the plan's limit, else the
    default scaled by the number of Groq keys: each extra key brings its own daily budget, so
    the app's budget grows with it."""
    if user.daily_token_limit:
        return user.daily_token_limit
    if plan is None and getattr(user, "plan_id", None) is not None:
        plan = user.plan
    if plan is not None and plan.daily_token_limit:
        return plan.daily_token_limit
    from app.services.llm.groq import _all_keys

    settings = get_settings()
    return settings.daily_token_limit_per_user * max(1, len(_all_keys(settings)))


def ensure_within_quota(db: Session, user: User) -> None:
    """Raise 429 when the user has used up today's token budget or the plan's monthly runs."""
    from app.services.usage import ensure_plan_run_limit

    ensure_plan_run_limit(db, user)
    limit = daily_limit(user)
    if limit <= 0:
        return
    used = tokens_used_today(db, user.id)
    if used >= limit:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Daily AI token limit reached ({used:,} of {limit:,}). It resets at 00:00 UTC.",
        )
