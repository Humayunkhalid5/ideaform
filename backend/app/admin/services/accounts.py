"""Admin account operations shared by the API and the CLI."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.admin.core import security
from app.admin.core.deps import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    REFRESH_COOKIE,
    REFRESH_PATH,
    set_cookie,
)
from app.config import get_settings
from app.db.seed_data import SUPER_ADMIN
from app.models.admin import (
    AdminInvite,
    AdminRecoveryCode,
    AdminSession,
    AdminUser,
    AdminUserRole,
    Role,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def invite_link(token: str) -> str:
    return f"{get_settings().admin_url}/invite/{token}"


def create_invite(db: Session, email: str, role_ids: list[uuid.UUID], invited_by: uuid.UUID | None) -> tuple[AdminInvite, str]:
    """An invite (48 h) plus an ``invited`` admin row that the invitee completes."""
    email = email.strip().lower()
    existing = db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == email))
    if existing is not None and existing.status != "invited":
        raise HTTPException(status.HTTP_409_CONFLICT, "An admin with that email already exists.")
    if existing is None:
        db.add(AdminUser(email=email, status="invited"))
    # older open invites for the same address stop working
    db.execute(update(AdminInvite).where(AdminInvite.email == email, AdminInvite.accepted_at.is_(None),
                                         AdminInvite.revoked_at.is_(None)).values(revoked_at=_now()))
    token = security.new_token()
    invite = AdminInvite(
        email=email, role_ids=[str(r) for r in role_ids], token_hash=security.token_hash(token),
        invited_by=invited_by, expires_at=_now() + timedelta(hours=get_settings().admin_invite_hours),
    )
    db.add(invite)
    db.flush()
    return invite, token


def find_invite(db: Session, token: str) -> AdminInvite:
    invite = db.scalar(select(AdminInvite).where(AdminInvite.token_hash == security.token_hash(token)))
    if invite is None or invite.revoked_at is not None or invite.accepted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This invitation is not valid. Ask for a new one.")
    if invite.expires_at <= _now():
        raise HTTPException(status.HTTP_410_GONE, "This invitation has expired. Ask for a new one.")
    return invite


def set_roles(db: Session, admin: AdminUser, role_ids: list[uuid.UUID], granted_by: uuid.UUID | None) -> None:
    db.query(AdminUserRole).filter(AdminUserRole.admin_id == admin.id).delete()
    for role_id in dict.fromkeys(role_ids):
        db.add(AdminUserRole(admin_id=admin.id, role_id=role_id, granted_by=granted_by))
    db.flush()
    db.expire(admin, ["roles"])


def replace_recovery_codes(db: Session, admin: AdminUser) -> list[str]:
    db.query(AdminRecoveryCode).filter(AdminRecoveryCode.admin_id == admin.id).delete()
    codes = security.new_recovery_codes()
    for code in codes:
        db.add(AdminRecoveryCode(admin_id=admin.id, code_hash=security.token_hash(security.normalise_recovery_code(code))))
    return codes


def use_recovery_code(db: Session, admin: AdminUser, code: str) -> bool:
    digest = security.token_hash(security.normalise_recovery_code(code))
    row = db.scalar(select(AdminRecoveryCode).where(
        AdminRecoveryCode.admin_id == admin.id, AdminRecoveryCode.code_hash == digest, AdminRecoveryCode.used_at.is_(None)
    ))
    if row is None:
        return False
    row.used_at = _now()
    return True


def active_super_admins(db: Session) -> list[uuid.UUID]:
    return list(db.scalars(
        select(AdminUser.id)
        .join(AdminUserRole, AdminUserRole.admin_id == AdminUser.id)
        .join(Role, Role.id == AdminUserRole.role_id)
        .where(Role.key == SUPER_ADMIN, AdminUser.status == "active")
    ))


def revoke_sessions(db: Session, admin_id: uuid.UUID, except_id: uuid.UUID | None = None) -> int:
    query = update(AdminSession).where(AdminSession.admin_id == admin_id, AdminSession.revoked_at.is_(None))
    if except_id is not None:
        query = query.where(AdminSession.id != except_id)
    return db.execute(query.values(revoked_at=_now())).rowcount or 0


def start_session(db: Session, admin: AdminUser, request: Request, response: Response) -> tuple[AdminSession, str]:
    """New session after password + second factor; sets the cookies. Returns (session, csrf)."""
    settings = get_settings()
    refresh = security.new_token()
    session = AdminSession(
        admin_id=admin.id, refresh_token_hash=security.token_hash(refresh),
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent", "")[:500],
        reauth_at=_now(), last_used_at=_now(),
        expires_at=_now() + timedelta(hours=settings.admin_refresh_token_hours),
    )
    db.add(session)
    db.flush()
    csrf = issue_cookies(response, admin, session, refresh)
    return session, csrf


def issue_cookies(response: Response, admin: AdminUser, session: AdminSession, refresh: str | None,
                  csrf: str | None = None) -> str:
    settings = get_settings()
    access = security.create_admin_token(admin.id, session.id, [r.key for r in admin.roles])
    set_cookie(response, ACCESS_COOKIE, access, max_age=settings.admin_access_token_minutes * 60)
    refresh_age = max(int((session.expires_at - _now()).total_seconds()), 0)
    if refresh is not None:
        set_cookie(response, REFRESH_COOKIE, refresh, max_age=refresh_age, path=REFRESH_PATH)
    csrf = csrf or security.new_token()
    # readable by the admin web: sent back as the X-CSRF-Token header (double submit)
    set_cookie(response, CSRF_COOKIE, csrf, max_age=refresh_age, http_only=False)
    return csrf
