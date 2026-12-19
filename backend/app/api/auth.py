"""Registration, login and current-user endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.config import get_settings
from app.core.rate_limit import limit_auth
from app.core.security import create_access_token, hash_password, verify_password
from app.db.seed_data import DEFAULT_PLAN
from app.db.session import get_db
from app.models.billing import Plan
from app.models.user import User
from app.schemas.auth import (
    LoginRequest,
    MeOut,
    PasswordResetConfirm,
    PasswordResetRequest,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from app.services import audit
from app.services.platform_config import get_setting
from app.services.usage import limits_summary

router = APIRouter(prefix="/auth", tags=["auth"])
settings = get_settings()


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_auth)],
)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)) -> User:
    mode = get_setting(db, "signup_mode") or "open"
    if mode == "closed":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Sign-ups are closed at the moment.")
    if mode == "invite_only":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "IdeaForm is invite-only at the moment.")
    free = db.scalar(select(Plan).where(Plan.key == DEFAULT_PLAN))
    user = User(
        email=payload.email.lower(),
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        daily_token_limit=settings.daily_token_limit_per_user,
        plan_id=free.id if free else None,
    )
    db.add(user)
    try:
        db.flush()
        audit.record(db, actor_type="user", actor_id=user.id, action="user.register",
                     target_type="user", target_id=user.id, request=request)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "That email is already registered.")
    db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(limit_auth)])
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password.")
    if user.status == "suspended":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Your account is suspended", headers={"X-Account-Status": "suspended"}
        )
    if user.status == "pending_deletion":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This account is scheduled for deletion. Contact support within 30 days to restore it.",
        )
    if user.status != "active":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password.")

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    return TokenResponse(
        access_token=create_access_token(str(user.id), user.token_version or 0),
        expires_in=settings.jwt_access_token_minutes * 60,
    )


@router.get("/me", response_model=MeOut)
def me(request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> MeOut:
    base = UserOut.model_validate(current_user).model_dump()
    return MeOut(
        **base,
        status=current_user.status,
        email_verified=current_user.email_verified_at is not None,
        limits=limits_summary(db, current_user),
        impersonated=bool(getattr(request.state, "impersonated_by", None)),
    )


def send_reset_email(user: User) -> None:
    from app.core.security import create_reset_token
    from app.services.email import send_email

    token = create_reset_token(str(user.id), user.token_version or 0)
    send_email(user.email, "Reset your IdeaForm password",
               f"Someone asked to reset the password of your IdeaForm account.\n\n"
               f"Choose a new password (link valid for one hour):\n{settings.app_url}/reset-password?token={token}\n\n"
               "If it was not you, ignore this email.\n")


@router.post("/password-reset", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(limit_auth)])
def request_password_reset(payload: PasswordResetRequest, db: Session = Depends(get_db)) -> dict:
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is not None and user.status == "active":
        send_reset_email(user)
    return {"ok": True}  # same answer either way: never reveals whether an email is registered


@router.post("/password-reset/confirm", dependencies=[Depends(limit_auth)])
def confirm_password_reset(payload: PasswordResetConfirm, request: Request, db: Session = Depends(get_db)) -> dict:
    from jose import JWTError

    from app.core.security import decode_reset_token

    invalid = HTTPException(status.HTTP_400_BAD_REQUEST, "This reset link is not valid any more. Ask for a new one.")
    try:
        claims = decode_reset_token(payload.token)
        user = db.get(User, uuid.UUID(claims["sub"]))
    except (JWTError, ValueError, KeyError):
        raise invalid
    if user is None or user.status != "active" or int(claims.get("ver", -1)) != (user.token_version or 0):
        raise invalid
    user.password_hash = hash_password(payload.password)
    user.token_version = (user.token_version or 0) + 1  # signs out every device, spends the link
    audit.record(db, actor_type="user", actor_id=user.id, action="user.password_reset", target_type="user",
                 target_id=user.id, request=request)
    db.commit()
    return {"ok": True}
