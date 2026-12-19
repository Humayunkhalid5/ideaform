"""Password hashing and JWT issue/verify."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.config import get_settings

settings = get_settings()

ALGORITHM = "HS256"
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(plain, hashed)
    except ValueError:
        return False


# Product tokens carry this audience; the admin API issues "ideaform-admin" tokens with a
# different secret, so neither side accepts the other's tokens.
USER_AUDIENCE = "ideaform-app"


def create_access_token(
    subject: str,
    version: int = 0,
    *,
    minutes: int | None = None,
    extra: dict | None = None,
) -> str:
    """A user access token. ``ver`` is the user's token_version: bumping it (force logout,
    suspension, password reset) makes every older token stale."""
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=minutes or settings.jwt_access_token_minutes)
    payload = {"sub": subject, "exp": expires, "iat": now, "aud": USER_AUDIENCE, "ver": int(version)}
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def decode_claims(token: str) -> dict:
    """Verify signature, expiry and audience; return the claims or raise ``JWTError``.

    Tokens issued before the audience claim existed are rejected, which signs those users
    out once (they simply sign in again)."""
    payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM], audience=USER_AUDIENCE)
    if not payload.get("sub"):
        raise JWTError("token has no subject")
    return payload


def decode_token(token: str) -> str:
    """Return the token subject, or raise ``JWTError``."""
    return str(decode_claims(token)["sub"])


RESET_AUDIENCE = "ideaform-reset"


def create_reset_token(user_id: str, version: int, minutes: int = 60) -> str:
    """One-hour password reset link token; spent once the password changes (version bump)."""
    now = datetime.now(timezone.utc)
    payload = {"sub": user_id, "ver": int(version), "aud": RESET_AUDIENCE, "iat": now,
               "exp": now + timedelta(minutes=minutes)}
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def decode_reset_token(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM], audience=RESET_AUDIENCE)


def create_impersonation_token(user_id: str, version: int, admin_id: str, minutes: int = 15) -> str:
    """A read-only product token for a support view; the API refuses every write with it."""
    return create_access_token(user_id, version, minutes=minutes, extra={"imp": admin_id, "ro": True})
