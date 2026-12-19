"""Help and support for signed-in users: their own tickets only, never internal notes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.project import Project
from app.models.support import SupportTicket
from app.models.user import User
from app.schemas.support import (
    MessageCreate,
    RatingIn,
    TicketCreate,
    TicketDetailOut,
    TicketMessageOut,
    TicketOut,
)
from app.services import audit, support

router = APIRouter(prefix="/support", tags=["support"])


def _own_ticket(db: Session, ticket_id: uuid.UUID, user: User) -> SupportTicket:
    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None or ticket.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found.")
    return ticket


def _detail(db: Session, ticket: SupportTicket) -> TicketDetailOut:
    messages = support.visible_messages(db, ticket.id, include_internal=False)
    return TicketDetailOut(
        **TicketOut.model_validate(ticket).model_dump(),
        messages=[TicketMessageOut.model_validate(m) for m in messages],
    )


@router.post("/tickets", response_model=TicketDetailOut, status_code=status.HTTP_201_CREATED)
def create_ticket(payload: TicketCreate, request: Request, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)) -> TicketDetailOut:
    if payload.project_id is not None:
        project = db.get(Project, payload.project_id)
        if project is None or project.user_id != user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    priority = "high" if payload.category in ("Account", "Data and privacy") else "normal"
    ticket = support.create_ticket(db, user=user, subject=payload.subject, body=payload.body,
                                   category=payload.category, priority=priority, project_id=payload.project_id)
    audit.record(db, actor_type="user", actor_id=user.id, action="ticket.create", target_type="ticket",
                 target_id=ticket.id, after={"subject": ticket.subject, "category": ticket.category}, request=request)
    db.commit()
    db.refresh(ticket)
    return _detail(db, ticket)


@router.get("/tickets", response_model=list[TicketOut])
def my_tickets(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[SupportTicket]:
    return list(db.scalars(
        select(SupportTicket).where(SupportTicket.user_id == user.id).order_by(SupportTicket.updated_at.desc())
    ))


@router.get("/tickets/{ticket_id}", response_model=TicketDetailOut)
def ticket_detail(ticket_id: uuid.UUID, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)) -> TicketDetailOut:
    return _detail(db, _own_ticket(db, ticket_id, user))


@router.post("/tickets/{ticket_id}/messages", response_model=TicketDetailOut)
def reply(ticket_id: uuid.UUID, payload: MessageCreate, db: Session = Depends(get_db),
          user: User = Depends(get_current_user)) -> TicketDetailOut:
    ticket = _own_ticket(db, ticket_id, user)
    support.add_message(db, ticket, author_type="user", author_id=user.id, body=payload.body)
    db.commit()
    db.refresh(ticket)
    return _detail(db, ticket)


@router.post("/tickets/{ticket_id}/rating", response_model=TicketOut)
def rate(ticket_id: uuid.UUID, payload: RatingIn, db: Session = Depends(get_db),
         user: User = Depends(get_current_user)) -> SupportTicket:
    ticket = _own_ticket(db, ticket_id, user)
    if ticket.status not in ("resolved", "closed"):
        raise HTTPException(status.HTTP_409_CONFLICT, "You can rate a request once it is resolved.")
    ticket.satisfaction = payload.satisfaction
    db.commit()
    db.refresh(ticket)
    return ticket


@router.post("/tickets/{ticket_id}/resolve", response_model=TicketOut)
def resolve(ticket_id: uuid.UUID, db: Session = Depends(get_db),
            user: User = Depends(get_current_user)) -> SupportTicket:
    """The user says their problem is solved."""
    ticket = _own_ticket(db, ticket_id, user)
    if ticket.status not in ("resolved", "closed"):
        ticket.status = "resolved"
        support.add_message(db, ticket, author_type="system", author_id=None, body="Marked as solved by the customer.")
        from datetime import datetime, timezone

        ticket.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(ticket)
    return ticket
