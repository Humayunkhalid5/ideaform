"""Support tickets, their message threads and canned replies."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.mixins import Timestamps, UUIDPrimaryKey

TICKET_CATEGORIES = ("Account", "Billing", "Bug", "Analysis quality", "Data and privacy", "Other")
TICKET_PRIORITIES = ("urgent", "high", "normal", "low")
TICKET_STATUSES = ("open", "pending", "on_hold", "resolved", "closed")
TICKET_CHANNELS = ("web", "email", "admin")
AUTHOR_TYPES = ("user", "admin", "system")
# hours until a first response is due, by priority
SLA_HOURS = {"urgent": 4, "high": 8, "normal": 24, "low": 72}


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class SupportTicket(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "support_tickets"
    __table_args__ = (
        CheckConstraint(_in("category", TICKET_CATEGORIES), name="ck_tickets_category"),
        CheckConstraint(_in("priority", TICKET_PRIORITIES), name="ck_tickets_priority"),
        CheckConstraint(_in("status", TICKET_STATUSES), name="ck_tickets_status"),
        CheckConstraint(_in("channel", TICKET_CHANNELS), name="ck_tickets_channel"),
        CheckConstraint("satisfaction IS NULL OR satisfaction BETWEEN 1 AND 5", name="ck_tickets_satisfaction"),
        Index("idx_tickets_status_sla", "status", "sla_due_at"),
        Index("idx_tickets_assignee", "assignee_id", "status"),
    )

    number: Mapped[int] = mapped_column(Integer, Identity(start=1000), unique=True, nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    subject: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False, default="Other")
    priority: Mapped[str] = mapped_column(Text, nullable=False, default="normal")
    status: Mapped[str] = mapped_column(Text, nullable=False, default="open")
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("admin_users.id", ondelete="SET NULL")
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL")
    )
    channel: Mapped[str] = mapped_column(Text, nullable=False, default="web")
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    satisfaction: Mapped[int | None] = mapped_column(Integer)


class TicketMessage(UUIDPrimaryKey, Base):
    __tablename__ = "ticket_messages"
    __table_args__ = (
        CheckConstraint(_in("author_type", AUTHOR_TYPES), name="ck_ticket_messages_author"),
        Index("idx_ticket_messages_ticket", "ticket_id", "created_at"),
    )

    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("support_tickets.id", ondelete="CASCADE"), nullable=False
    )
    author_type: Mapped[str] = mapped_column(Text, nullable=False)
    author_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_internal_note: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    attachments: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CannedResponse(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "canned_responses"

    title: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("admin_users.id", ondelete="SET NULL")
    )
