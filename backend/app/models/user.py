"""User accounts."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.mixins import Timestamps, UUIDPrimaryKey

# pending_deletion: the owner or an admin asked to delete the account; it can be restored for
# 30 days, then the nightly purge removes it and the row becomes "deleted" (email dropped)
USER_STATUSES = ("active", "suspended", "pending_deletion", "deleted")


class User(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "status IN (" + ", ".join(repr(s) for s in USER_STATUSES) + ")", name="ck_users_status"
        ),
        Index("idx_users_status", "status"),
        Index("idx_users_created", "created_at"),
        Index("idx_users_email_lower", func.lower(text("email"))),
    )

    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    full_name: Mapped[str | None] = mapped_column(Text)
    daily_token_limit: Mapped[int | None] = mapped_column(Integer, default=200_000)

    # SaaS account state (admin portal)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active", server_default=text("'active'"))
    # bumped to sign the user out everywhere: tokens carry the version they were issued with
    token_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("plans.id", ondelete="SET NULL")
    )
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspended_reason: Mapped[str | None] = mapped_column(Text)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    projects = relationship(
        "Project", back_populates="user", cascade="all, delete-orphan"
    )
    plan = relationship("Plan", lazy="joined")
