"""Write rows to the append-only audit log (admin, user and system actions)."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.models.audit import AuditLog

# never copied into before/after snapshots
_SECRET_FIELDS = {"password_hash", "totp_secret", "refresh_token_hash", "token_hash", "code_hash"}


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (uuid.UUID, datetime, date)):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items() if k not in _SECRET_FIELDS}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    return json.loads(json.dumps(value, default=str))


def snapshot(obj: Any, fields: tuple[str, ...] | list[str] | None = None) -> dict | None:
    """The given (or all column) attributes of an ORM object, without secrets."""
    if obj is None:
        return None
    names = fields or [c.key for c in obj.__table__.columns]
    return {n: _jsonable(getattr(obj, n, None)) for n in names if n not in _SECRET_FIELDS}


def client_ip(request: Request | None) -> str | None:
    if request is None:
        return None
    return request.client.host if request.client else None


def record(
    db: Session,
    *,
    actor_type: str,
    actor_id: uuid.UUID | None,
    action: str,
    target_type: str | None = None,
    target_id: Any = None,
    before: dict | None = None,
    after: dict | None = None,
    reason: str | None = None,
    request: Request | None = None,
) -> AuditLog:
    """Add an audit row to the session; it commits with the change it describes."""
    row = AuditLog(
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        before=_jsonable(before) if before is not None else None,
        after=_jsonable(after) if after is not None else None,
        reason=reason,
        ip=client_ip(request),
        user_agent=(request.headers.get("user-agent", "")[:500] if request is not None else None),
    )
    db.add(row)
    return row
