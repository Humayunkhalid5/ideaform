"""Product user accounts as support and operations see them."""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.admin.core.deps import AdminContext, Page, audit_admin, paginate, require, require_reauth
from app.admin.schemas import NoteIn, ReasonIn, SetPlanIn, UserPatchIn
from app.config import get_settings
from app.core.security import create_impersonation_token
from app.db.session import get_db
from app.models.admin import AdminUser
from app.models.agent import AgentRun
from app.models.audit import AuditLog
from app.models.billing import Plan, Subscription
from app.models.platform import DataRequest, UserNote
from app.models.project import Project
from app.models.support import SupportTicket
from app.models.user import User
from app.services import accounts, jobs
from app.services.audit import snapshot
from app.services.email import send_email
from app.services.usage import limits_summary, usage_series

router = APIRouter(prefix="/users", tags=["admin users"])

USER_FIELDS = ("id", "email", "full_name", "status", "plan_id", "daily_token_limit", "token_version",
               "email_verified_at", "last_login_at", "last_seen_at", "suspended_reason", "deleted_at", "created_at")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def user_row(user: User, plan: Plan | None = None, projects: int | None = None) -> dict:
    plan = plan if plan is not None else user.plan
    return {
        "id": str(user.id), "email": user.email, "full_name": user.full_name, "status": user.status,
        "plan": {"id": str(plan.id), "key": plan.key, "name": plan.name} if plan else None,
        "created_at": user.created_at.isoformat(),
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "last_seen_at": user.last_seen_at.isoformat() if user.last_seen_at else None,
        "email_verified": user.email_verified_at is not None,
        **({"projects": projects} if projects is not None else {}),
    }


def _get_user(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    return user


@router.get("")
def list_users(
    page: Page = Depends(),
    q: str | None = None,
    status_: str | None = Query(None, alias="status"),
    plan: str | None = None,
    created_from: date | None = None,
    created_to: date | None = None,
    db: Session = Depends(get_db),
    ctx: AdminContext = Depends(require("users.read")),
) -> dict:
    projects = (select(func.count()).select_from(Project).where(Project.user_id == User.id)
                .correlate(User).scalar_subquery())
    query = select(User, projects.label("projects")).order_by(User.created_at.desc())
    if q:
        like = f"%{q.strip().lower()}%"
        conditions = [func.lower(User.email).like(like), func.lower(func.coalesce(User.full_name, "")).like(like)]
        try:
            conditions.append(User.id == uuid.UUID(q.strip()))
        except ValueError:
            pass
        query = query.where(or_(*conditions))
    if status_:
        query = query.where(User.status == status_)
    else:
        query = query.where(User.status != "deleted")
    if plan:
        query = query.join(Plan, Plan.id == User.plan_id).where(Plan.key == plan)
    if created_from:
        query = query.where(User.created_at >= created_from)
    if created_to:
        query = query.where(func.date(User.created_at) <= created_to)
    return paginate(db, query, page, lambda row: user_row(row[0], projects=int(row[1] or 0)))


@router.get("/{user_id}")
def user_detail(user_id: uuid.UUID, db: Session = Depends(get_db),
                ctx: AdminContext = Depends(require("users.read"))) -> dict:
    user = _get_user(db, user_id)
    open_tickets = db.scalar(select(func.count()).select_from(SupportTicket).where(
        SupportTicket.user_id == user.id, SupportTicket.status.in_(("open", "pending", "on_hold"))))
    failed_runs = db.scalar(select(func.count()).select_from(AgentRun).join(Project, Project.id == AgentRun.project_id)
                            .where(Project.user_id == user.id, AgentRun.status == "failed"))
    subscription = db.scalar(select(Subscription).where(Subscription.user_id == user.id)
                             .order_by(Subscription.created_at.desc()).limit(1))
    return {
        **user_row(user),
        "daily_token_limit": user.daily_token_limit,
        "suspended_reason": user.suspended_reason,
        "deleted_at": user.deleted_at.isoformat() if user.deleted_at else None,
        "limits": limits_summary(db, user),
        "open_tickets": int(open_tickets or 0),
        "failed_runs": int(failed_runs or 0),
        "subscription": snapshot(subscription) if subscription else None,
    }


@router.patch("/{user_id}")
def patch_user(user_id: uuid.UUID, payload: UserPatchIn, request: Request, db: Session = Depends(get_db),
               ctx: AdminContext = Depends(require("users.write"))) -> dict:
    user = _get_user(db, user_id)
    before = snapshot(user, USER_FIELDS)
    if payload.full_name is not None:
        user.full_name = payload.full_name or None
    if payload.clear_daily_token_limit:
        user.daily_token_limit = None
    elif payload.daily_token_limit is not None:
        user.daily_token_limit = payload.daily_token_limit
    audit_admin(db, request, ctx, "user.updated", "user", user.id, before=before, after=snapshot(user, USER_FIELDS))
    db.commit()
    return user_detail(user.id, db, ctx)


@router.post("/{user_id}/suspend")
def suspend(user_id: uuid.UUID, payload: ReasonIn, request: Request, db: Session = Depends(get_db),
            ctx: AdminContext = Depends(require("users.suspend"))) -> dict:
    user = _get_user(db, user_id)
    if user.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Only active accounts can be suspended (this one is {user.status}).")
    before = snapshot(user, USER_FIELDS)
    user.status = "suspended"
    user.suspended_reason = payload.reason
    user.token_version = (user.token_version or 0) + 1  # signed out everywhere now
    audit_admin(db, request, ctx, "user.suspended", "user", user.id, before=before,
                after=snapshot(user, USER_FIELDS), reason=payload.reason)
    db.commit()
    send_email(user.email, "Your IdeaForm account is suspended",
               "Your IdeaForm account has been suspended. Reply to this email or contact support if you think "
               "this is a mistake.\n")
    return user_detail(user.id, db, ctx)


@router.post("/{user_id}/reactivate")
def reactivate(user_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
               ctx: AdminContext = Depends(require("users.suspend"))) -> dict:
    user = _get_user(db, user_id)
    if user.status != "suspended":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only suspended accounts can be reactivated.")
    before = snapshot(user, USER_FIELDS)
    user.status = "active"
    user.suspended_reason = None
    audit_admin(db, request, ctx, "user.reactivated", "user", user.id, before=before, after=snapshot(user, USER_FIELDS))
    db.commit()
    return user_detail(user.id, db, ctx)


@router.post("/{user_id}/force-logout")
def force_logout(user_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                 ctx: AdminContext = Depends(require("users.force_logout"))) -> dict:
    user = _get_user(db, user_id)
    before = {"token_version": user.token_version}
    user.token_version = (user.token_version or 0) + 1
    audit_admin(db, request, ctx, "user.force_logout", "user", user.id, before=before,
                after={"token_version": user.token_version})
    db.commit()
    return {"ok": True}


@router.post("/{user_id}/send-password-reset")
def send_password_reset(user_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                        ctx: AdminContext = Depends(require("users.write"))) -> dict:
    from app.api.auth import send_reset_email

    user = _get_user(db, user_id)
    if user.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only active accounts can reset their password.")
    send_reset_email(user)
    audit_admin(db, request, ctx, "user.password_reset_sent", "user", user.id)
    db.commit()
    return {"ok": True, "email_configured": bool(get_settings().smtp_host)}


@router.post("/{user_id}/verify-email")
def verify_email(user_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                 ctx: AdminContext = Depends(require("users.write"))) -> dict:
    user = _get_user(db, user_id)
    if user.email_verified_at is None:
        user.email_verified_at = _now()
        audit_admin(db, request, ctx, "user.email_verified", "user", user.id,
                    after={"email_verified_at": user.email_verified_at.isoformat()})
        db.commit()
    return user_detail(user.id, db, ctx)


@router.post("/{user_id}/export", status_code=status.HTTP_202_ACCEPTED)
def export_user(user_id: uuid.UUID, payload: ReasonIn, request: Request, db: Session = Depends(get_db),
                ctx: AdminContext = Depends(require("users.export_data"))) -> dict:
    require_reauth(ctx)
    user = _get_user(db, user_id)
    req = accounts.request_export(db, user, f"admin:{ctx.id}")
    audit_admin(db, request, ctx, "user.data_export_requested", "user", user.id,
                after={"request_id": str(req.id)}, reason=payload.reason)
    db.commit()
    jobs.dispatch("export", req.id)
    return {"id": str(req.id), "status": req.status}


@router.get("/{user_id}/exports")
def list_exports(user_id: uuid.UUID, db: Session = Depends(get_db),
                 ctx: AdminContext = Depends(require("users.export_data"))) -> list[dict]:
    rows = db.scalars(select(DataRequest).where(DataRequest.user_id == user_id)
                      .order_by(DataRequest.created_at.desc()).limit(20))
    return [snapshot(r, ("id", "type", "status", "requested_by", "created_at", "completed_at", "expires_at", "error"))
            for r in rows]


@router.get("/{user_id}/exports/{request_id}/download")
def download_export(user_id: uuid.UUID, request_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                    ctx: AdminContext = Depends(require("users.export_data"))) -> FileResponse:
    req = db.get(DataRequest, request_id)
    if req is None or req.user_id != user_id or req.status != "completed" or not req.file_path \
            or not os.path.exists(req.file_path):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Export not available.")
    audit_admin(db, request, ctx, "user.data_export_downloaded", "user", user_id, after={"request_id": str(req.id)})
    db.commit()
    return FileResponse(req.file_path, media_type="application/zip", filename=f"ideaform-export-{user_id}.zip")


@router.delete("/{user_id}")
def delete_user(user_id: uuid.UUID, payload: ReasonIn, request: Request, db: Session = Depends(get_db),
                ctx: AdminContext = Depends(require("users.delete"))) -> dict:
    require_reauth(ctx)
    user = _get_user(db, user_id)
    if user.status in ("pending_deletion", "deleted"):
        raise HTTPException(status.HTTP_409_CONFLICT, "This account is already being deleted.")
    before = snapshot(user, USER_FIELDS)
    req = accounts.request_deletion(db, user, f"admin:{ctx.id}")
    audit_admin(db, request, ctx, "user.delete_requested", "user", user.id, before=before,
                after=snapshot(user, USER_FIELDS), reason=payload.reason)
    db.commit()
    return {"status": user.status, "purge_after": req.expires_at.isoformat()}


@router.post("/{user_id}/restore")
def restore_user(user_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                 ctx: AdminContext = Depends(require("users.delete"))) -> dict:
    user = _get_user(db, user_id)
    if user.status != "pending_deletion":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only accounts pending deletion can be restored.")
    before = snapshot(user, USER_FIELDS)
    accounts.restore(db, user)
    audit_admin(db, request, ctx, "user.restored", "user", user.id, before=before, after=snapshot(user, USER_FIELDS))
    db.commit()
    return user_detail(user.id, db, ctx)


@router.get("/{user_id}/usage")
def user_usage(user_id: uuid.UUID, days: int = Query(30, ge=1, le=365), db: Session = Depends(get_db),
               ctx: AdminContext = Depends(require("users.read"))) -> dict:
    user = _get_user(db, user_id)
    return {"limits": limits_summary(db, user), "days": usage_series(db, user.id, days)}


@router.get("/{user_id}/projects")
def user_projects(user_id: uuid.UUID, db: Session = Depends(get_db),
                  ctx: AdminContext = Depends(require("users.read"))) -> list[dict]:
    rows = db.scalars(select(Project).where(Project.user_id == user_id).order_by(Project.updated_at.desc()))
    return [snapshot(p, ("id", "title", "category", "status", "expertise", "created_at", "updated_at")) for p in rows]


@router.get("/{user_id}/tickets")
def user_tickets(user_id: uuid.UUID, db: Session = Depends(get_db),
                 ctx: AdminContext = Depends(require("users.read"))) -> list[dict]:
    rows = db.scalars(select(SupportTicket).where(SupportTicket.user_id == user_id)
                      .order_by(SupportTicket.created_at.desc()))
    return [snapshot(t, ("id", "number", "subject", "category", "priority", "status", "created_at", "updated_at"))
            for t in rows]


@router.get("/{user_id}/audit")
def user_audit(user_id: uuid.UUID, page: Page = Depends(), db: Session = Depends(get_db),
               ctx: AdminContext = Depends(require("users.read"))) -> dict:
    query = (select(AuditLog).where(or_(
        (AuditLog.target_type == "user") & (AuditLog.target_id == str(user_id)),
        (AuditLog.actor_type == "user") & (AuditLog.actor_id == user_id),
    )).order_by(AuditLog.created_at.desc()))
    return paginate(db, query, page, lambda row: snapshot(row[0]))


@router.get("/{user_id}/notes")
def list_notes(user_id: uuid.UUID, db: Session = Depends(get_db),
               ctx: AdminContext = Depends(require("users.read"))) -> list[dict]:
    rows = db.execute(select(UserNote, AdminUser.email, AdminUser.full_name)
                      .outerjoin(AdminUser, AdminUser.id == UserNote.admin_id)
                      .where(UserNote.user_id == user_id).order_by(UserNote.created_at.desc())).all()
    return [{**snapshot(n), "admin": name or email} for n, email, name in rows]


@router.post("/{user_id}/notes", status_code=status.HTTP_201_CREATED)
def add_note(user_id: uuid.UUID, payload: NoteIn, request: Request, db: Session = Depends(get_db),
             ctx: AdminContext = Depends(require("users.write"))) -> dict:
    _get_user(db, user_id)
    note = UserNote(user_id=user_id, admin_id=ctx.id, body=payload.body)
    db.add(note)
    db.flush()
    audit_admin(db, request, ctx, "user.note_added", "user", user_id, after={"note_id": str(note.id)})
    db.commit()
    return {**snapshot(note), "admin": ctx.admin.full_name or ctx.admin.email}


@router.post("/{user_id}/plan")
def set_plan(user_id: uuid.UUID, payload: SetPlanIn, request: Request, db: Session = Depends(get_db),
             ctx: AdminContext = Depends(require("billing.write"))) -> dict:
    user = _get_user(db, user_id)
    plan = db.get(Plan, payload.plan_id)
    if plan is None or not plan.is_active:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Plan not found or inactive.")
    before = snapshot(user, USER_FIELDS)
    user.plan_id = plan.id
    user.daily_token_limit = None  # the plan's limit applies from now on
    db.execute(Subscription.__table__.update().where(Subscription.user_id == user.id,
                                                     Subscription.status.in_(("active", "trialing")))
               .values(status="canceled", cancel_at=_now()))
    if plan.price_cents > 0:
        db.add(Subscription(user_id=user.id, plan_id=plan.id, status="active", provider=None))
    audit_admin(db, request, ctx, "user.plan_changed", "user", user.id, before=before,
                after={**snapshot(user, USER_FIELDS), "plan_key": plan.key}, reason=payload.reason)
    db.commit()
    db.refresh(user)
    return user_detail(user.id, db, ctx)


@router.post("/{user_id}/impersonate")
def impersonate(user_id: uuid.UUID, payload: ReasonIn, request: Request, db: Session = Depends(get_db),
                ctx: AdminContext = Depends(require("users.impersonate"))) -> dict:
    require_reauth(ctx)
    user = _get_user(db, user_id)
    if user.status != "active":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only active accounts can be viewed.")
    settings = get_settings()
    token = create_impersonation_token(str(user.id), user.token_version or 0, str(ctx.id),
                                       settings.impersonation_minutes)
    audit_admin(db, request, ctx, "user.impersonated", "user", user.id, reason=payload.reason,
                after={"minutes": settings.impersonation_minutes, "read_only": True})
    db.commit()
    return {"token": token, "expires_in": settings.impersonation_minutes * 60,
            "url": f"{settings.app_url}/impersonate#token={token}"}
