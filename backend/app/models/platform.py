"""Platform-wide state: announcements, settings, data requests and admin notes on users."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import Timestamps, UUIDPrimaryKey

ANNOUNCEMENT_LEVELS = ("info", "warning", "critical")
ANNOUNCEMENT_AUDIENCES = ("all", "free", "paid")
DATA_REQUEST_TYPES = ("export", "delete")
DATA_REQUEST_STATUSES = ("pending", "processing", "completed", "failed", "canceled")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Announcement(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "announcements"
    __table_args__ = (
        CheckConstraint(_in("level", ANNOUNCEMENT_LEVELS), name="ck_announcements_level"),
        CheckConstraint(_in("audience", ANNOUNCEMENT_AUDIENCES), name="ck_announcements_audience"),
    )

    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    level: Mapped[str] = mapped_column(Text, nullable=False, default="info")
    audience: Mapped[str] = mapped_column(Text, nullable=False, default="all")
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("admin_users.id", ondelete="SET NULL")
    )


class PlatformSetting(Base):
    __tablename__ = "platform_settings"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[dict | list | str | int | bool | None] = mapped_column(JSONB)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("admin_users.id", ondelete="SET NULL")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class DataRequest(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "data_requests"
    __table_args__ = (
        CheckConstraint(_in("type", DATA_REQUEST_TYPES), name="ck_data_requests_type"),
        CheckConstraint(_in("status", DATA_REQUEST_STATUSES), name="ck_data_requests_status"),
        Index("idx_data_requests_user", "user_id", "created_at"),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    # "user" when the account owner asked, otherwise "admin:<admin id>"
    requested_by: Mapped[str | None] = mapped_column(Text)
    file_path: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserNote(UUIDPrimaryKey, Base):
    __tablename__ = "user_notes"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    admin_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("admin_users.id", ondelete="SET NULL")
    )
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
