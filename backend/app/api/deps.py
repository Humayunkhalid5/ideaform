"""Shared FastAPI dependencies."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy.orm import Session

from app.core.security import decode_claims
from app.db.session import get_db
from app.models.user import User

bearer_scheme = HTTPBearer(auto_error=False)

SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
SEEN_EVERY = timedelta(minutes=5)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized

    try:
        claims = decode_claims(credentials.credentials)
        user_id = uuid.UUID(str(claims["sub"]))
    except (JWTError, ValueError, KeyError):
        raise unauthorized

    user = db.get(User, user_id)
    if user is None:
        raise unauthorized
    # force logout, suspension and password resets bump token_version
    if int(claims.get("ver", -1)) != (user.token_version or 0):
        raise unauthorized
    if user.status == "suspended":
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Your account is suspended", headers={"X-Account-Status": "suspended"}
        )
    if user.status != "active":
        raise unauthorized

    impersonating = bool(claims.get("imp"))
    # read-only support view opened by an admin: never changes anything
    if impersonating and request.method not in SAFE_METHODS:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This is a read-only support view.")

    from app.services.platform_config import get_setting

    if not impersonating and get_setting(db, "maintenance_mode") is True:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            str(get_setting(db, "maintenance_message") or "IdeaForm is under maintenance."),
            headers={"X-Maintenance": "true", "Retry-After": "300"},
        )

    request.state.impersonated_by = claims.get("imp")
    if not impersonating:
        now = datetime.now(timezone.utc)
        if user.last_seen_at is None or now - user.last_seen_at > SEEN_EVERY:
            user.last_seen_at = now
            db.commit()
    return user
