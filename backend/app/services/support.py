"""Support tickets shared by the product API (users) and the admin API (agents)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.support import SLA_HOURS, SupportTicket, TicketMessage
from app.models.user import User
from app.services.email import send_email


def _now() -> datetime:
    return datetime.now(timezone.utc)


def sla_due(priority: str, start: datetime | None = None) -> datetime:
    return (start or _now()) + timedelta(hours=SLA_HOURS.get(priority, 24))


def create_ticket(
    db: Session,
    *,
    user: User | None,
    subject: str,
    body: str,
    category: str = "Other",
    priority: str = "normal",
    project_id: uuid.UUID | None = None,
    channel: str = "web",
) -> SupportTicket:
    ticket = SupportTicket(
        user_id=user.id if user else None,
        subject=subject.strip()[:300],
        category=category,
        priority=priority,
        status="open",
        project_id=project_id,
        channel=channel,
        sla_due_at=sla_due(priority),
    )
    db.add(ticket)
    db.flush()
    db.add(TicketMessage(ticket_id=ticket.id, author_type="user" if user else "system",
                         author_id=user.id if user else None, body=body.strip()))
    return ticket


def add_message(
    db: Session,
    ticket: SupportTicket,
    *,
    author_type: str,
    author_id: uuid.UUID | None,
    body: str,
    internal: bool = False,
    new_status: str | None = None,
) -> TicketMessage:
    message = TicketMessage(ticket_id=ticket.id, author_type=author_type, author_id=author_id,
                            body=body.strip(), is_internal_note=internal and author_type == "admin")
    db.add(message)
    now = _now()
    if author_type == "admin" and not message.is_internal_note:
        if ticket.first_response_at is None:
            ticket.first_response_at = now
        ticket.status = new_status or ("pending" if ticket.status in ("open", "on_hold") else ticket.status)
    elif author_type == "user":
        # the customer answered: the ticket needs an agent again
        if ticket.status in ("pending", "resolved", "closed", "on_hold"):
            ticket.status = "open"
            ticket.resolved_at = None
    if new_status and author_type == "admin" and message.is_internal_note:
        ticket.status = new_status
    if ticket.status == "resolved" and ticket.resolved_at is None:
        ticket.resolved_at = now
    ticket.updated_at = now
    return message


def visible_messages(db: Session, ticket_id: uuid.UUID, *, include_internal: bool) -> list[TicketMessage]:
    query = select(TicketMessage).where(TicketMessage.ticket_id == ticket_id).order_by(TicketMessage.created_at)
    if not include_internal:
        query = query.where(TicketMessage.is_internal_note.is_(False))
    return list(db.scalars(query))


def notify_user_of_reply(db: Session, ticket: SupportTicket, body: str) -> None:
    from app.config import get_settings

    if ticket.user_id is None:
        return
    user = db.get(User, ticket.user_id)
    if user is None or user.status == "deleted":
        return
    link = f"{get_settings().app_url}/support/{ticket.id}"
    send_email(user.email, f"[IdeaForm #{ticket.number}] {ticket.subject}",
               f"Our support team replied to your request:\n\n{body}\n\nReply here: {link}\n")


def auto_close_resolved(db: Session, days: int = 7) -> int:
    """Close tickets that stayed resolved for ``days`` days."""
    cutoff = _now() - timedelta(days=days)
    tickets = list(db.scalars(
        select(SupportTicket).where(SupportTicket.status == "resolved", SupportTicket.resolved_at < cutoff)
    ))
    for ticket in tickets:
        ticket.status = "closed"
        db.add(TicketMessage(ticket_id=ticket.id, author_type="system", body="Closed automatically after 7 days resolved."))
    db.commit()
    return len(tickets)
