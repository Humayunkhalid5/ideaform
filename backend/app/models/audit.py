"""Append-only audit trail for admin, user and system actions.

A trigger rejects UPDATE and DELETE on ``audit_logs``. The one exception is the nightly purge
of deleted accounts, which may redact personal data (email) from old rows: it sets the
transaction-local flag ``ideaform.audit_redact = 'on'`` first.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DDL, CheckConstraint, DateTime, Index, Text, event, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import UUIDPrimaryKey

ACTOR_TYPES = ("admin", "user", "system")

AUDIT_TRIGGER_FUNCTION = """
CREATE OR REPLACE FUNCTION audit_logs_append_only() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND current_setting('ideaform.audit_redact', true) = 'on' THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'audit_logs is append-only';
END;
$$ LANGUAGE plpgsql
"""
AUDIT_TRIGGER = (
    "CREATE TRIGGER trg_audit_logs_append_only BEFORE UPDATE OR DELETE ON audit_logs "
    "FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only()"
)


class AuditLog(UUIDPrimaryKey, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        CheckConstraint(
            "actor_type IN (" + ", ".join(repr(a) for a in ACTOR_TYPES) + ")",
            name="ck_audit_actor_type",
        ),
        Index("idx_audit_target", "target_type", "target_id"),
        Index("idx_audit_actor", "actor_id", text("created_at DESC")),
        Index("idx_audit_created", text("created_at DESC")),
    )

    actor_type: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(Text, nullable=False)
    target_type: Mapped[str | None] = mapped_column(Text)
    target_id: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(Text)
    user_agent: Mapped[str | None] = mapped_column(Text)
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# tests build the schema with metadata.create_all: give that path the same trigger
event.listen(AuditLog.__table__, "after_create", DDL(AUDIT_TRIGGER_FUNCTION))
event.listen(AuditLog.__table__, "after_create", DDL(AUDIT_TRIGGER))
