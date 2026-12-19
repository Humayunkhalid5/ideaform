"""Admin request context: session cookie, CSRF, permissions and fresh re-authentication."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, HTTPException, Query, Request, Response, status
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.admin.core.security import decode_admin_token, tokens_equal
from app.config import get_settings
from app.db.session import get_db
from app.models.admin import AdminSession, AdminUser, AdminUserRole, Permission, RolePermission
from app.services import audit

ACCESS_COOKIE = "if_admin_access"
REFRESH_COOKIE = "if_admin_refresh"
CSRF_COOKIE = "if_admin_csrf"
CHALLENGE_COOKIE = "if_admin_challenge"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
REFRESH_PATH = "/admin/v1/auth"


@dataclass
class AdminContext:
    admin: AdminUser
    session: AdminSession
    permissions: set[str] = field(default_factory=set)
    roles: list[str] = field(default_factory=list)

    @property
    def id(self) -> uuid.UUID:
        return self.admin.id

    def can(self, perm: str) -> bool:
        return perm in self.permissions


def permissions_of(db: Session, admin_id: uuid.UUID) -> set[str]:
    rows = db.scalars(
        select(Permission.key)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(AdminUserRole, AdminUserRole.role_id == RolePermission.role_id)
        .where(AdminUserRole.admin_id == admin_id)
    )
    return set(rows)


def _unauthorized(detail: str = "Not signed in") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail)


def check_csrf(request: Request) -> None:
    if request.method in SAFE_METHODS:
        return
    if not tokens_equal(request.headers.get(CSRF_HEADER), request.cookies.get(CSRF_COOKIE)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing or invalid CSRF token.")


def current_admin(request: Request, db: Session = Depends(get_db)) -> AdminContext:
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        raise _unauthorized()
    try:
        claims = decode_admin_token(token)
        admin_id, session_id = uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"])
    except (JWTError, ValueError, KeyError):
        raise _unauthorized("Your session has expired")
    session = db.get(AdminSession, session_id)
    now = datetime.now(timezone.utc)
    if session is None or session.admin_id != admin_id or session.revoked_at is not None or session.expires_at <= now:
        raise _unauthorized("Your session has ended")
    admin = db.get(AdminUser, admin_id)
    if admin is None or admin.status != "active":
        raise _unauthorized("This admin account is not active")
    check_csrf(request)
    ctx = AdminContext(admin=admin, session=session, permissions=permissions_of(db, admin_id),
                       roles=[r.key for r in admin.roles])
    request.state.admin = ctx
    return ctx


def require(*perms: str):
    """Dependency: the signed-in admin must hold every permission listed."""

    def dependency(ctx: AdminContext = Depends(current_admin)) -> AdminContext:
        missing = [p for p in perms if p not in ctx.permissions]
        if missing:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"You need the {missing[0]} permission for this.")
        return ctx

    dependency.__name__ = "require_" + "_".join(p.replace(".", "_") for p in perms)
    return dependency


def require_reauth(ctx: AdminContext = Depends(current_admin)) -> AdminContext:
    """Sensitive actions need a second factor given in the last few minutes."""
    window = timedelta(minutes=get_settings().admin_reauth_minutes)
    reauth = ctx.session.reauth_at
    if reauth is None or datetime.now(timezone.utc) - reauth > window:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Confirm it is you: enter a code from your authenticator app."
            if get_settings().admin_2fa_required else "Confirm it is you: enter your password again.",
            headers={"X-Reauth-Required": "true"},
        )
    return ctx


def audit_admin(
    db: Session,
    request: Request,
    ctx: AdminContext,
    action: str,
    target_type: str | None = None,
    target_id: Any = None,
    *,
    before: dict | None = None,
    after: dict | None = None,
    reason: str | None = None,
) -> None:
    audit.record(db, actor_type="admin", actor_id=ctx.id, action=action, target_type=target_type,
                 target_id=target_id, before=before, after=after, reason=reason, request=request)


class Page:
    """Query parameters for paginated lists."""

    def __init__(self, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200)) -> None:
        self.page = page
        self.page_size = page_size

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def paginate(db: Session, query, page: Page, transform=None) -> dict:
    from sqlalchemy import func

    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = db.execute(query.offset(page.offset).limit(page.page_size)).all()
    items = [transform(row) if transform else row for row in rows]
    return {"items": items, "total": int(total), "page": page.page, "page_size": page.page_size}


def set_cookie(response: Response, name: str, value: str, *, max_age: int, http_only: bool = True,
               path: str = "/") -> None:
    settings = get_settings()
    response.set_cookie(name, value, max_age=max_age, httponly=http_only, secure=settings.cookie_secure,
                        samesite="strict", path=path, domain=getattr(settings, "admin_cookie_domain", None))


def clear_cookie(response: Response, name: str, path: str = "/") -> None:
    settings = get_settings()
    response.delete_cookie(name, path=path, domain=getattr(settings, "admin_cookie_domain", None),
                           secure=settings.cookie_secure, httponly=name != CSRF_COOKIE, samesite="strict")
