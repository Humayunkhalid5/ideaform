"""Admin sign-in (password, then TOTP or a recovery code), sessions, invites and own account."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from jose import JWTError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.admin.core import security
from app.admin.core.deps import (
    ACCESS_COOKIE,
    CHALLENGE_COOKIE,
    CSRF_COOKIE,
    REFRESH_COOKIE,
    REFRESH_PATH,
    AdminContext,
    audit_admin,
    check_csrf,
    clear_cookie,
    current_admin,
    permissions_of,
    require_reauth,
    set_cookie,
)
from app.admin.core.rate_limit import limit_admin_login
from app.admin.schemas import AcceptInviteIn, EnrollIn, LoginIn, PasswordChangeIn, SecondFactorIn
from app.admin.services import accounts
from app.config import get_settings
from app.db.session import get_db
from app.models.admin import AdminSession, AdminUser, Role
from app.services import audit

router = APIRouter(prefix="/auth", tags=["admin auth"])
account_router = APIRouter(prefix="/account", tags=["admin account"])


_DUMMY_HASH = security.hash_password("not-a-real-password")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def admin_out(admin: AdminUser, perms: set[str] | None = None) -> dict:
    return {
        "id": str(admin.id), "email": admin.email, "full_name": admin.full_name, "status": admin.status,
        "totp_enabled": admin.totp_enabled,
        "last_login_at": admin.last_login_at.isoformat() if admin.last_login_at else None,
        "created_at": admin.created_at.isoformat() if admin.created_at else None,
        "roles": [{"id": str(r.id), "key": r.key, "name": r.name} for r in admin.roles],
        **({"permissions": sorted(perms)} if perms is not None else {}),
    }


def _system_audit(db: Session, request: Request, admin_id, action: str, **kw) -> None:
    audit.record(db, actor_type="admin", actor_id=admin_id, action=action, target_type="admin",
                 target_id=admin_id, request=request, **kw)


# ------------------------------------------------------------------ sign in


@router.post("/login", dependencies=[Depends(limit_admin_login)])
def login(payload: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    email = payload.email.lower()
    admin = db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == email))
    invalid = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password.")
    if admin is None or admin.status == "invited" or not admin.password_hash:
        security.verify_password(payload.password, _DUMMY_HASH)  # same timing as a real check
        raise invalid
    now = _now()
    if admin.locked_until and admin.locked_until > now:
        minutes = int((admin.locked_until - now).total_seconds() // 60) + 1
        raise HTTPException(status.HTTP_423_LOCKED, f"Too many failed sign-ins. Try again in {minutes} minutes.")
    if not security.verify_password(payload.password, admin.password_hash):
        admin.failed_logins = (admin.failed_logins or 0) + 1
        if admin.failed_logins >= settings.admin_lockout_attempts:
            admin.locked_until = now + timedelta(minutes=settings.admin_lockout_minutes)
            admin.failed_logins = 0
            _system_audit(db, request, admin.id, "admin.locked",
                          after={"locked_until": admin.locked_until.isoformat()})
        else:
            _system_audit(db, request, admin.id, "admin.login_failed")
        db.commit()
        raise invalid
    if admin.status != "active":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This admin account is disabled.")
    if not settings.admin_2fa_required:
        # ADMIN_REQUIRE_2FA=false: the password is the only factor
        return _finish_login(db, request, response, admin, "password")
    if not admin.totp_enabled:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Two-factor sign-in is not set up for this account.")
    set_cookie(response, CHALLENGE_COOKIE, security.create_challenge_token(admin.id), max_age=300, path=REFRESH_PATH)
    return {"step": "2fa"}


@router.post("/2fa", dependencies=[Depends(limit_admin_login)])
def second_factor(payload: SecondFactorIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    try:
        admin_id = security.decode_challenge_token(request.cookies.get(CHALLENGE_COOKIE, ""))
    except (JWTError, ValueError, KeyError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in again: the first step has expired.")
    admin = db.get(AdminUser, admin_id)
    if admin is None or admin.status != "active":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in again.")
    if admin.locked_until and admin.locked_until > _now():
        raise HTTPException(status.HTTP_423_LOCKED, "Too many failed sign-ins. Try again later.")
    ok, method = False, "totp"
    if payload.code:
        ok = security.verify_totp(admin.totp_secret, payload.code)
    elif payload.recovery_code:
        ok, method = accounts.use_recovery_code(db, admin, payload.recovery_code), "recovery_code"
    if not ok:
        admin.failed_logins = (admin.failed_logins or 0) + 1
        if admin.failed_logins >= settings.admin_lockout_attempts:
            admin.locked_until = _now() + timedelta(minutes=settings.admin_lockout_minutes)
            admin.failed_logins = 0
            _system_audit(db, request, admin.id, "admin.locked", after={"step": "2fa"})
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That code is not correct.")
    clear_cookie(response, CHALLENGE_COOKIE, path=REFRESH_PATH)
    return _finish_login(db, request, response, admin, method)


def _finish_login(db: Session, request: Request, response: Response, admin: AdminUser, method: str) -> dict:
    admin.failed_logins = 0
    admin.locked_until = None
    admin.last_login_at = _now()
    session, csrf = accounts.start_session(db, admin, request, response)
    _system_audit(db, request, admin.id, "admin.login", after={"method": method, "session_id": str(session.id)})
    db.commit()
    return {"step": "done", "admin": admin_out(admin, permissions_of(db, admin.id)), "csrf_token": csrf}


@router.get("/config")
def auth_config() -> dict:
    """What the sign-in screens should ask for."""
    return {"require_2fa": get_settings().admin_2fa_required}


@router.post("/refresh")
def refresh(request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    check_csrf(request)
    token = request.cookies.get(REFRESH_COOKIE)
    session = db.scalar(select(AdminSession).where(AdminSession.refresh_token_hash == security.token_hash(token or "-")))
    if session is None or session.revoked_at is not None or session.expires_at <= _now():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your session has ended. Sign in again.")
    admin = db.get(AdminUser, session.admin_id)
    if admin is None or admin.status != "active":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This admin account is not active.")
    new_refresh = security.new_token()  # rotate: a stolen old refresh token stops working
    session.refresh_token_hash = security.token_hash(new_refresh)
    session.last_used_at = _now()
    db.commit()
    csrf = accounts.issue_cookies(response, admin, session, new_refresh, request.cookies.get(CSRF_COOKIE))
    return {"admin": admin_out(admin, permissions_of(db, admin.id)), "csrf_token": csrf}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    check_csrf(request)
    token = request.cookies.get(REFRESH_COOKIE)
    session = db.scalar(select(AdminSession).where(AdminSession.refresh_token_hash == security.token_hash(token or "-")))
    if session is not None:
        _system_audit(db, request, session.admin_id, "admin.logout")
        db.delete(session)
        db.commit()
    for name in (ACCESS_COOKIE, CSRF_COOKIE):
        clear_cookie(response, name)
    clear_cookie(response, REFRESH_COOKIE, path=REFRESH_PATH)
    return {"ok": True}


@router.get("/me")
def me(request: Request, ctx: AdminContext = Depends(current_admin)) -> dict:
    return {"admin": admin_out(ctx.admin, ctx.permissions), "csrf_token": request.cookies.get(CSRF_COOKIE),
            "require_2fa": get_settings().admin_2fa_required,
            "reauth_until": (ctx.session.reauth_at + timedelta(minutes=get_settings().admin_reauth_minutes)).isoformat()
            if ctx.session.reauth_at else None}


@router.post("/reauth")
def reauth(payload: SecondFactorIn, request: Request, db: Session = Depends(get_db),
           ctx: AdminContext = Depends(current_admin)) -> dict:
    if payload.password is not None and not get_settings().admin_2fa_required:
        ok = security.verify_password(payload.password, ctx.admin.password_hash or "")
        wrong = "That password is not correct."
    else:
        ok = security.verify_totp(ctx.admin.totp_secret, payload.code or "") if payload.code else (
            accounts.use_recovery_code(db, ctx.admin, payload.recovery_code) if payload.recovery_code else False)
        wrong = "That code is not correct."
    if not ok:
        audit_admin(db, request, ctx, "admin.reauth_failed", "admin", ctx.id)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, wrong)
    ctx.session.reauth_at = _now()
    db.commit()
    return {"reauth_until": (ctx.session.reauth_at + timedelta(minutes=get_settings().admin_reauth_minutes)).isoformat()}


# ------------------------------------------------------------------ invites


@router.get("/invite/{token}")
def invite_info(token: str, db: Session = Depends(get_db)) -> dict:
    invite = accounts.find_invite(db, token)
    roles = db.scalars(select(Role).where(Role.id.in_([uuid.UUID(r) for r in invite.role_ids]))).all()
    return {"email": invite.email, "expires_at": invite.expires_at.isoformat(), "roles": [r.name for r in roles]}


@router.post("/totp/enroll", dependencies=[Depends(limit_admin_login)])
def totp_enroll(payload: EnrollIn, db: Session = Depends(get_db)) -> dict:
    """Step 1 of accepting an invite: a new authenticator secret, shown as a QR code."""
    invite = accounts.find_invite(db, payload.token)
    admin = db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == invite.email))
    if admin is None or admin.status != "invited":
        raise HTTPException(status.HTTP_409_CONFLICT, "This invitation was already used.")
    secret = security.new_totp_secret()
    admin.totp_secret = security.encrypt_secret(secret)
    admin.totp_enabled = False
    db.commit()
    uri = security.provisioning_uri(secret, admin.email)
    return {"otpauth_uri": uri, "secret": secret, "qr_svg": security.qr_svg(uri)}


@router.post("/invite/accept", dependencies=[Depends(limit_admin_login)])
def accept_invite(payload: AcceptInviteIn, request: Request, db: Session = Depends(get_db)) -> dict:
    invite = accounts.find_invite(db, payload.token)
    admin = db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == invite.email))
    if admin is None or admin.status != "invited":
        raise HTTPException(status.HTTP_409_CONFLICT, "This invitation was already used.")
    problem = security.password_problem(payload.password, admin.email)
    if problem:
        raise HTTPException(422, problem)
    required = get_settings().admin_2fa_required
    # with 2FA off, a code is still checked if the person chose to scan the QR code
    with_totp = required or bool(payload.code)
    if with_totp and (not admin.totp_secret or not security.verify_totp(admin.totp_secret, payload.code or "")):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That authenticator code is not correct. Scan the QR code and try again.")
    admin.full_name = payload.full_name.strip()
    admin.password_hash = security.hash_password(payload.password)
    admin.totp_enabled = with_totp
    if not with_totp:
        admin.totp_secret = None
    admin.status = "active"
    accounts.set_roles(db, admin, [uuid.UUID(r) for r in invite.role_ids], invite.invited_by)
    invite.accepted_at = _now()
    codes = accounts.replace_recovery_codes(db, admin) if with_totp else []
    _system_audit(db, request, admin.id, "admin.invite_accepted",
                  after={"email": admin.email, "role_ids": invite.role_ids})
    db.commit()
    return {"recovery_codes": codes, "email": admin.email}


# ------------------------------------------------------------------ own account


@account_router.post("/password")
def change_password(payload: PasswordChangeIn, request: Request, db: Session = Depends(get_db),
                    ctx: AdminContext = Depends(current_admin)) -> dict:
    if not security.verify_password(payload.current_password, ctx.admin.password_hash or ""):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your current password is not correct.")
    problem = security.password_problem(payload.new_password, ctx.admin.email)
    if problem:
        raise HTTPException(422, problem)
    ctx.admin.password_hash = security.hash_password(payload.new_password)
    revoked = accounts.revoke_sessions(db, ctx.id, except_id=ctx.session.id)
    audit_admin(db, request, ctx, "admin.password_changed", "admin", ctx.id, after={"other_sessions_revoked": revoked})
    db.commit()
    return {"ok": True, "other_sessions_revoked": revoked}


@account_router.get("/sessions")
def my_sessions(db: Session = Depends(get_db), ctx: AdminContext = Depends(current_admin)) -> list[dict]:
    rows = db.scalars(select(AdminSession).where(
        AdminSession.admin_id == ctx.id, AdminSession.revoked_at.is_(None), AdminSession.expires_at > _now()
    ).order_by(AdminSession.created_at.desc()))
    return [{"id": str(s.id), "ip": s.ip, "user_agent": s.user_agent, "created_at": s.created_at.isoformat(),
             "last_used_at": s.last_used_at.isoformat() if s.last_used_at else None,
             "expires_at": s.expires_at.isoformat(), "current": s.id == ctx.session.id} for s in rows]


@account_router.delete("/sessions/{session_id}")
def revoke_session(session_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                   ctx: AdminContext = Depends(current_admin)) -> dict:
    session = db.get(AdminSession, session_id)
    if session is None or session.admin_id != ctx.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session not found.")
    session.revoked_at = _now()
    audit_admin(db, request, ctx, "admin.session_revoked", "admin_session", session_id)
    db.commit()
    return {"ok": True}


@account_router.post("/recovery-codes")
def regenerate_codes(request: Request, db: Session = Depends(get_db),
                     ctx: AdminContext = Depends(require_reauth)) -> dict:
    codes = accounts.replace_recovery_codes(db, ctx.admin)
    audit_admin(db, request, ctx, "admin.recovery_codes_regenerated", "admin", ctx.id)
    db.commit()
    return {"recovery_codes": codes}
