"""Support inbox: views, ticket threads with internal notes, assignment and canned replies."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.admin.core.deps import AdminContext, Page, audit_admin, paginate, require
from app.admin.schemas import AdminTicketCreateIn, CannedIn, TicketMessageIn, TicketPatchIn
from app.db.session import get_db
from app.models.admin import AdminUser
from app.models.agent import AgentRun
from app.models.project import Project
from app.models.support import TICKET_CATEGORIES, CannedResponse, SupportTicket, TicketMessage
from app.models.user import User
from app.services import support
from app.services.audit import snapshot

router = APIRouter(tags=["admin support"])

OPEN_STATES = ("open", "pending", "on_hold")
TICKET_FIELDS = ("id", "number", "user_id", "subject", "category", "priority", "status", "assignee_id", "project_id",
                 "channel", "sla_due_at", "first_response_at", "resolved_at", "satisfaction", "created_at", "updated_at")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def ticket_row(ticket: SupportTicket, email: str | None = None, assignee: str | None = None) -> dict:
    breaching = (ticket.status in OPEN_STATES and ticket.first_response_at is None
                 and ticket.sla_due_at is not None and ticket.sla_due_at <= _now())
    return {**snapshot(ticket, TICKET_FIELDS), "user_email": email, "assignee": assignee, "sla_breached": breaching}


def _get_ticket(db: Session, ticket_id: uuid.UUID) -> SupportTicket:
    ticket = db.get(SupportTicket, ticket_id)
    if ticket is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ticket not found.")
    return ticket


@router.get("/tickets")
def list_tickets(
    page: Page = Depends(),
    view: str = Query("all", pattern="^(all|open|unassigned|mine|pending|breaching|resolved)$"),
    q: str | None = None,
    priority: str | None = None,
    category: str | None = None,
    db: Session = Depends(get_db),
    ctx: AdminContext = Depends(require("tickets.read")),
) -> dict:
    assignee = aliased(AdminUser)
    query = (select(SupportTicket, User.email, func.coalesce(assignee.full_name, assignee.email))
             .outerjoin(User, User.id == SupportTicket.user_id)
             .outerjoin(assignee, assignee.id == SupportTicket.assignee_id))
    if view == "open":
        query = query.where(SupportTicket.status.in_(OPEN_STATES))
    elif view == "unassigned":
        query = query.where(SupportTicket.assignee_id.is_(None), SupportTicket.status.in_(OPEN_STATES))
    elif view == "mine":
        query = query.where(SupportTicket.assignee_id == ctx.id, SupportTicket.status.in_(OPEN_STATES))
    elif view == "pending":
        query = query.where(SupportTicket.status == "pending")
    elif view == "breaching":
        query = query.where(SupportTicket.status.in_(OPEN_STATES), SupportTicket.first_response_at.is_(None),
                            SupportTicket.sla_due_at <= _now())
    elif view == "resolved":
        query = query.where(SupportTicket.status.in_(("resolved", "closed")))
    if q:
        like = f"%{q.strip().lower()}%"
        conditions = [func.lower(SupportTicket.subject).like(like), func.lower(func.coalesce(User.email, "")).like(like)]
        if q.strip().lstrip("#").isdigit():
            conditions.append(SupportTicket.number == int(q.strip().lstrip("#")))
        query = query.where(or_(*conditions))
    if priority:
        query = query.where(SupportTicket.priority == priority)
    if category:
        query = query.where(SupportTicket.category == category)
    order = case({"urgent": 0, "high": 1, "normal": 2, "low": 3}, value=SupportTicket.priority, else_=4)
    query = query.order_by(SupportTicket.sla_due_at.asc().nulls_last() if view in ("open", "unassigned", "mine", "breaching")
                           else SupportTicket.updated_at.desc(), order)
    return paginate(db, query, page, lambda row: ticket_row(row[0], row[1], row[2]))


@router.get("/tickets/counts")
def ticket_counts(db: Session = Depends(get_db), ctx: AdminContext = Depends(require("tickets.read"))) -> dict:
    def count(*conditions) -> int:
        return int(db.scalar(select(func.count()).select_from(SupportTicket).where(*conditions)) or 0)

    open_ = SupportTicket.status.in_(OPEN_STATES)
    return {
        "open": count(open_),
        "unassigned": count(open_, SupportTicket.assignee_id.is_(None)),
        "mine": count(open_, SupportTicket.assignee_id == ctx.id),
        "pending": count(SupportTicket.status == "pending"),
        "breaching": count(open_, SupportTicket.first_response_at.is_(None), SupportTicket.sla_due_at <= _now()),
    }


@router.post("/tickets", status_code=status.HTTP_201_CREATED)
def open_ticket_for_user(payload: AdminTicketCreateIn, request: Request, db: Session = Depends(get_db),
                         ctx: AdminContext = Depends(require("tickets.reply"))) -> dict:
    user = db.get(User, payload.user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found.")
    if payload.category not in TICKET_CATEGORIES:
        raise HTTPException(422, "Unknown category.")
    ticket = support.create_ticket(db, user=None, subject=payload.subject, body=payload.body,
                                   category=payload.category, priority=payload.priority, channel="admin")
    ticket.user_id = user.id
    db.flush()
    first = db.scalar(select(TicketMessage).where(TicketMessage.ticket_id == ticket.id))
    first.author_type, first.author_id = "admin", ctx.id
    ticket.first_response_at = _now()
    ticket.status = "pending"
    audit_admin(db, request, ctx, "ticket.created", "ticket", ticket.id, after=snapshot(ticket, TICKET_FIELDS))
    db.commit()
    support.notify_user_of_reply(db, ticket, payload.body)
    return ticket_detail(ticket.id, db, ctx)


@router.get("/tickets/{ticket_id}")
def ticket_detail(ticket_id: uuid.UUID, db: Session = Depends(get_db),
                  ctx: AdminContext = Depends(require("tickets.read"))) -> dict:
    ticket = _get_ticket(db, ticket_id)
    user = db.get(User, ticket.user_id) if ticket.user_id else None
    assignee = db.get(AdminUser, ticket.assignee_id) if ticket.assignee_id else None
    messages = support.visible_messages(db, ticket.id, include_internal=True)
    admin_ids = {m.author_id for m in messages if m.author_type == "admin" and m.author_id}
    names = {a.id: a.full_name or a.email for a in db.scalars(select(AdminUser).where(AdminUser.id.in_(admin_ids)))} if admin_ids else {}
    context: dict = {}
    if user is not None:
        plan = user.plan
        runs = db.execute(select(AgentRun, Project.title).join(Project, Project.id == AgentRun.project_id)
                          .where(Project.user_id == user.id, AgentRun.parent_run_id.is_(None))
                          .order_by(AgentRun.started_at.desc().nulls_last()).limit(5)).all()
        context = {
            "user": {"id": str(user.id), "email": user.email, "full_name": user.full_name, "status": user.status,
                     "created_at": user.created_at.isoformat()},
            "plan": {"key": plan.key, "name": plan.name} if plan else None,
            "recent_runs": [{"id": str(r.id), "agent_name": r.agent_name, "status": r.status, "project_title": t,
                             "error_message": r.error_message,
                             "started_at": r.started_at.isoformat() if r.started_at else None} for r, t in runs],
        }
    return {
        **ticket_row(ticket, user.email if user else None, (assignee.full_name or assignee.email) if assignee else None),
        "messages": [{
            "id": str(m.id), "author_type": m.author_type, "author_id": str(m.author_id) if m.author_id else None,
            "author": names.get(m.author_id) if m.author_type == "admin" else (user.email if m.author_type == "user" and user else "IdeaForm"),
            "body": m.body, "is_internal_note": m.is_internal_note, "created_at": m.created_at.isoformat(),
        } for m in messages],
        "context": context,
    }


@router.patch("/tickets/{ticket_id}")
def patch_ticket(ticket_id: uuid.UUID, payload: TicketPatchIn, request: Request, db: Session = Depends(get_db),
                 ctx: AdminContext = Depends(require("tickets.read"))) -> dict:
    ticket = _get_ticket(db, ticket_id)
    before = snapshot(ticket, TICKET_FIELDS)
    if payload.assignee_id is not None or payload.unassign:
        if not ctx.can("tickets.assign") and not (payload.assignee_id == ctx.id and ctx.can("tickets.reply")):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You need the tickets.assign permission for this.")
        if payload.assignee_id is not None:
            assignee = db.get(AdminUser, payload.assignee_id)
            if assignee is None or assignee.status != "active":
                raise HTTPException(status.HTTP_404_NOT_FOUND, "That admin is not active.")
        ticket.assignee_id = None if payload.unassign else payload.assignee_id
    if payload.status is not None or payload.priority is not None or payload.category is not None:
        if not ctx.can("tickets.manage") and not (payload.status in ("resolved",) and ctx.can("tickets.reply")
                                                  and payload.priority is None and payload.category is None):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You need the tickets.manage permission for this.")
        if payload.priority is not None and payload.priority != ticket.priority:
            ticket.priority = payload.priority
            if ticket.first_response_at is None:
                ticket.sla_due_at = support.sla_due(payload.priority, ticket.created_at)
        if payload.category is not None:
            if payload.category not in TICKET_CATEGORIES:
                raise HTTPException(422, "Unknown category.")
            ticket.category = payload.category
        if payload.status is not None and payload.status != ticket.status:
            ticket.status = payload.status
            ticket.resolved_at = _now() if payload.status in ("resolved", "closed") else None
    ticket.updated_at = _now()
    audit_admin(db, request, ctx, "ticket.updated", "ticket", ticket.id, before=before, after=snapshot(ticket, TICKET_FIELDS))
    db.commit()
    return ticket_detail(ticket.id, db, ctx)


@router.post("/tickets/{ticket_id}/assign")
def assign_ticket(ticket_id: uuid.UUID, payload: TicketPatchIn, request: Request, db: Session = Depends(get_db),
                  ctx: AdminContext = Depends(require("tickets.assign"))) -> dict:
    return patch_ticket(ticket_id, TicketPatchIn(assignee_id=payload.assignee_id, unassign=payload.unassign),
                        request, db, ctx)


@router.post("/tickets/{ticket_id}/messages", status_code=status.HTTP_201_CREATED)
def post_message(ticket_id: uuid.UUID, payload: TicketMessageIn, request: Request, db: Session = Depends(get_db),
                 ctx: AdminContext = Depends(require("tickets.reply"))) -> dict:
    ticket = _get_ticket(db, ticket_id)
    if payload.status is not None and payload.status not in ("pending", "resolved") and not ctx.can("tickets.manage"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You need the tickets.manage permission for that status.")
    message = support.add_message(db, ticket, author_type="admin", author_id=ctx.id, body=payload.body,
                                  internal=payload.internal, new_status=payload.status)
    if ticket.assignee_id is None and not payload.internal:
        ticket.assignee_id = ctx.id  # whoever answers first owns the ticket
    db.flush()
    audit_admin(db, request, ctx, "ticket.note_added" if payload.internal else "ticket.replied", "ticket", ticket.id,
                after={"message_id": str(message.id), "status": ticket.status})
    db.commit()
    if not payload.internal:
        support.notify_user_of_reply(db, ticket, payload.body)
    return ticket_detail(ticket.id, db, ctx)


# ------------------------------------------------------------------ canned replies


@router.get("/canned-responses")
def list_canned(db: Session = Depends(get_db), ctx: AdminContext = Depends(require("tickets.read"))) -> list[dict]:
    return [snapshot(c) for c in db.scalars(select(CannedResponse).order_by(CannedResponse.title))]


@router.post("/canned-responses", status_code=status.HTTP_201_CREATED)
def create_canned(payload: CannedIn, request: Request, db: Session = Depends(get_db),
                  ctx: AdminContext = Depends(require("tickets.manage"))) -> dict:
    canned = CannedResponse(title=payload.title, body=payload.body, category=payload.category, created_by=ctx.id)
    db.add(canned)
    db.flush()
    audit_admin(db, request, ctx, "canned_response.created", "canned_response", canned.id, after=snapshot(canned))
    db.commit()
    return snapshot(canned)


@router.patch("/canned-responses/{canned_id}")
def update_canned(canned_id: uuid.UUID, payload: CannedIn, request: Request, db: Session = Depends(get_db),
                  ctx: AdminContext = Depends(require("tickets.manage"))) -> dict:
    canned = db.get(CannedResponse, canned_id)
    if canned is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Canned reply not found.")
    before = snapshot(canned)
    canned.title, canned.body, canned.category = payload.title, payload.body, payload.category
    audit_admin(db, request, ctx, "canned_response.updated", "canned_response", canned.id, before=before, after=snapshot(canned))
    db.commit()
    return snapshot(canned)


@router.delete("/canned-responses/{canned_id}")
def delete_canned(canned_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                  ctx: AdminContext = Depends(require("tickets.manage"))) -> dict:
    canned = db.get(CannedResponse, canned_id)
    if canned is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Canned reply not found.")
    before = snapshot(canned)
    db.delete(canned)
    audit_admin(db, request, ctx, "canned_response.deleted", "canned_response", canned_id, before=before)
    db.commit()
    return {"ok": True}
