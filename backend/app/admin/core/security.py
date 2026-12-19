"""Admin credentials: password policy, admin JWTs, refresh/invite tokens, TOTP and recovery codes.

Admin tokens use ADMIN_JWT_SECRET and the ``ideaform-admin`` audience; product tokens use
JWT_SECRET and ``ideaform-app``. Neither API accepts the other's tokens.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from jose import JWTError, jwt

from app.config import get_settings
from app.core.security import hash_password, verify_password  # same bcrypt policy

ALGORITHM = "HS256"
ADMIN_AUDIENCE = "ideaform-admin"
CHALLENGE_AUDIENCE = "ideaform-admin-2fa"
ISSUER = "IdeaForm Admin"

MIN_PASSWORD_LENGTH = 12
COMMON_PASSWORDS = {
    "password", "password1", "password12", "password123", "password1234", "passw0rd", "qwerty",
    "qwertyuiop", "qwerty123", "123456", "1234567", "12345678", "123456789", "1234567890",
    "123456789012", "111111111111", "000000000000", "abc123", "abcdefghijkl", "letmein",
    "letmeinplease", "welcome", "welcome123", "welcome1234", "iloveyou", "admin", "admin123",
    "administrator", "adminadmin", "changeme", "changeme123", "monkey", "dragon", "football",
    "baseball", "sunshine", "princess", "trustno1", "superman", "starwars", "whatever",
    "ideaform", "ideaform123", "ideaformadmin", "qazwsxedcrfv", "1q2w3e4r5t6y", "zaq12wsxcde3",
    "correcthorsebatterystaple", "passwordpassword", "aaaaaaaaaaaa",
}

__all__ = ["hash_password", "verify_password"]


def password_problem(password: str, email: str | None = None) -> str | None:
    """Why a password is not acceptable for an admin, or None."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > 128:
        return "Use at most 128 characters."
    lowered = password.lower()
    if lowered in COMMON_PASSWORDS or lowered.rstrip("!0123456789") in COMMON_PASSWORDS:
        return "That password is too common. Choose another."
    if len(set(password)) < 5:
        return "That password repeats too few characters."
    if email and email.split("@")[0].lower() in lowered and len(email.split("@")[0]) >= 4:
        return "Do not use your email name in the password."
    return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ JWTs


def create_admin_token(admin_id: uuid.UUID, session_id: uuid.UUID, roles: list[str]) -> str:
    settings = get_settings()
    now = _now()
    payload = {
        "sub": str(admin_id), "sid": str(session_id), "roles": roles, "aud": ADMIN_AUDIENCE,
        "iat": now, "exp": now + timedelta(minutes=settings.admin_access_token_minutes),
    }
    return jwt.encode(payload, settings.admin_jwt_secret, algorithm=ALGORITHM)


def decode_admin_token(token: str) -> dict:
    settings = get_settings()
    payload = jwt.decode(token, settings.admin_jwt_secret, algorithms=[ALGORITHM], audience=ADMIN_AUDIENCE)
    if not payload.get("sub") or not payload.get("sid"):
        raise JWTError("incomplete admin token")
    return payload


def create_challenge_token(admin_id: uuid.UUID) -> str:
    """Proof that the password step passed; good for 5 minutes, only for /auth/2fa."""
    now = _now()
    payload = {"sub": str(admin_id), "aud": CHALLENGE_AUDIENCE, "iat": now, "exp": now + timedelta(minutes=5),
               "nonce": secrets.token_hex(8)}
    return jwt.encode(payload, get_settings().admin_jwt_secret, algorithm=ALGORITHM)


def decode_challenge_token(token: str) -> uuid.UUID:
    payload = jwt.decode(token, get_settings().admin_jwt_secret, algorithms=[ALGORITHM], audience=CHALLENGE_AUDIENCE)
    return uuid.UUID(payload["sub"])


# ------------------------------------------------------------------ opaque tokens


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def tokens_equal(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(str(a), str(b))


# ------------------------------------------------------------------ TOTP


def _fernet() -> Fernet:
    key = get_settings().admin_totp_encryption_key
    if not key:
        raise RuntimeError("ADMIN_TOTP_ENCRYPTION_KEY is not set")
    return Fernet(key.encode() if isinstance(key, str) else key)


def new_totp_secret() -> str:
    return pyotp.random_base32()


def encrypt_secret(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def decrypt_secret(stored: str) -> str:
    try:
        return _fernet().decrypt(stored.encode()).decode()
    except InvalidToken as exc:  # wrong key: never fall back to plaintext
        raise RuntimeError("TOTP secret cannot be decrypted with ADMIN_TOTP_ENCRYPTION_KEY") from exc


def verify_totp(stored_secret: str | None, code: str) -> bool:
    if not stored_secret or not code:
        return False
    code = code.replace(" ", "").strip()
    if not code.isdigit() or len(code) != 6:
        return False
    return pyotp.TOTP(decrypt_secret(stored_secret)).verify(code, valid_window=1)


def provisioning_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=ISSUER)


def qr_svg(data: str) -> str:
    import qrcode
    import qrcode.image.svg

    image = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    buffer = io.BytesIO()
    image.save(buffer)
    return buffer.getvalue().decode()


# ------------------------------------------------------------------ recovery codes


def new_recovery_codes(count: int = 10) -> list[str]:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return ["-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(2)) for _ in range(count)]


def normalise_recovery_code(code: str) -> str:
    return code.strip().lower().replace(" ", "")
