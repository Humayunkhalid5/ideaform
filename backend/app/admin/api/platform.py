"""Knowledge base, plans and subscriptions, announcements and platform settings."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.admin.core.deps import AdminContext, Page, audit_admin, paginate, require
from app.admin.schemas import (
    AnnouncementIn,
    KbPatchIn,
    KbPromoteIn,
    KbSourceIn,
    PlanIn,
    PlanPatchIn,
    SettingsIn,
)
from app.db.seed_data import SETTINGS
from app.db.session import get_db
from app.models.billing import Plan, Subscription
from app.models.platform import Announcement, PlatformSetting
from app.models.research import Embedding, ResearchChunk, ResearchSource
from app.models.user import User
from app.services.audit import snapshot
from app.services.platform_config import all_settings

router = APIRouter(tags=["admin platform"])

SOURCE_FIELDS = ("id", "kb", "title", "url", "publisher", "source_type", "category", "restricted", "licence_note",
                 "attribution", "project_id", "created_at")


# ------------------------------------------------------------------ knowledge base


@router.get("/kb/sources")
def kb_sources(page: Page = Depends(), kb: str | None = Query(None, pattern="^[ABC]$"), q: str | None = None,
               db: Session = Depends(get_db), ctx: AdminContext = Depends(require("kb.manage"))) -> dict:
    chunks = (select(func.count()).select_from(ResearchChunk).where(ResearchChunk.source_id == ResearchSource.id)
              .correlate(ResearchSource).scalar_subquery())
    query = select(ResearchSource, chunks.label("chunks")).order_by(ResearchSource.created_at.desc())
    if kb:
        query = query.where(ResearchSource.kb == kb)
    if q:
        query = query.where(func.lower(func.coalesce(ResearchSource.title, "")).like(f"%{q.lower()}%"))
    return paginate(db, query, page, lambda row: {**snapshot(row[0], SOURCE_FIELDS), "chunks": int(row[1] or 0)})


@router.get("/kb/stats")
def kb_stats(db: Session = Depends(get_db), ctx: AdminContext = Depends(require("kb.manage"))) -> dict:
    rows = db.execute(select(ResearchSource.kb, func.count()).group_by(ResearchSource.kb)).all()
    chunks = db.execute(select(ResearchChunk.kb, func.count()).group_by(ResearchChunk.kb)).all()
    return {"sources": {k: int(n) for k, n in rows}, "chunks": {k: int(n) for k, n in chunks}}


@router.post("/kb/sources", status_code=status.HTTP_201_CREATED)
def add_source(payload: KbSourceIn, request: Request, db: Session = Depends(get_db),
               ctx: AdminContext = Depends(require("kb.manage"))) -> dict:
    from app.services.knowledge.ingest import DocumentIn, ingest_document

    result = ingest_document(db, DocumentIn(
        title=payload.title, text=payload.text, kb=payload.kb, url=payload.url, source_type=payload.source_type,
        publisher=payload.publisher, licence_note=payload.licence_note, attribution=payload.attribution,
        category=payload.category, adapter="admin",
    ))
    if result.status != "created":
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT if result.status == "duplicate" else 422,
                            f"Not added: {result.reason}.")
    audit_admin(db, request, ctx, "kb.source_added", "kb_source", result.source_id,
                after={"kb": payload.kb, "title": payload.title, "chunks": result.chunks})
    db.commit()
    return {"id": str(result.source_id), "chunks": result.chunks}


@router.post("/kb/sources/{source_id}/promote", status_code=status.HTTP_201_CREATED)
def promote_source(source_id: uuid.UUID, payload: KbPromoteIn, request: Request, db: Session = Depends(get_db),
                   ctx: AdminContext = Depends(require("kb.manage"))) -> dict:
    """Copy a user's KB-C document into a public knowledge base (licence and attribution required)."""
    from app.services.knowledge.ingest import DocumentIn, ingest_document

    source = db.get(ResearchSource, source_id)
    if source is None or source.kb != "C":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Only project (KB-C) sources can be promoted.")
    if source.restricted:
        raise HTTPException(status.HTTP_409_CONFLICT, "Restricted sources cannot be made public.")
    text = "\n\n".join(c.content for c in db.scalars(
        select(ResearchChunk).where(ResearchChunk.source_id == source.id).order_by(ResearchChunk.chunk_index)))
    result = ingest_document(db, DocumentIn(
        title=source.title or "Untitled", text=text, kb=payload.kb, url=source.url, source_type=source.source_type,
        publisher=source.publisher, published_at=source.published_at, licence_note=payload.licence_note,
        attribution=payload.attribution, category=source.category, adapter="admin-promote",
    ))
    if result.status != "created":
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, f"Not promoted: {result.reason}.")
    audit_admin(db, request, ctx, "kb.source_promoted", "kb_source", source.id, reason=payload.reason,
                after={"new_source_id": str(result.source_id), "kb": payload.kb})
    db.commit()
    return {"id": str(result.source_id), "chunks": result.chunks}


@router.patch("/kb/sources/{source_id}")
def patch_source(source_id: uuid.UUID, payload: KbPatchIn, request: Request, db: Session = Depends(get_db),
                 ctx: AdminContext = Depends(require("kb.manage"))) -> dict:
    source = db.get(ResearchSource, source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found.")
    before = snapshot(source, SOURCE_FIELDS)
    for field in ("restricted", "title", "category"):
        value = getattr(payload, field)
        if value is not None:
            setattr(source, field, value)
    audit_admin(db, request, ctx, "kb.source_updated", "kb_source", source.id, before=before,
                after=snapshot(source, SOURCE_FIELDS))
    db.commit()
    return snapshot(source, SOURCE_FIELDS)


@router.post("/kb/sources/{source_id}/reembed")
def reembed_source(source_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                   ctx: AdminContext = Depends(require("kb.manage"))) -> dict:
    from app.services.knowledge.embeddings import embedding_input, get_embedder
    from app.services.knowledge.ingest import source_header
    from app.services.knowledge.vector_store import store_embeddings

    source = db.get(ResearchSource, source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source not found.")
    chunks = list(db.scalars(select(ResearchChunk).where(ResearchChunk.source_id == source.id)
                             .order_by(ResearchChunk.chunk_index)))
    db.execute(delete(Embedding).where(Embedding.chunk_id.in_([c.id for c in chunks])))
    embedder = get_embedder()
    header = source_header(source)  # the same text ingestion embeds
    vectors = embedder.embed([embedding_input(source.title, c.content, header) for c in chunks])
    store_embeddings(db, [(c.id, v) for c, v in zip(chunks, vectors)], embedder.model_name)
    audit_admin(db, request, ctx, "kb.source_reembedded", "kb_source", source.id,
                after={"chunks": len(chunks), "model": embedder.model_name})
    db.commit()
    return {"chunks": len(chunks), "model": embedder.model_name}


# ------------------------------------------------------------------ plans and subscriptions


def plan_out(db: Session, plan: Plan) -> dict:
    users = db.scalar(select(func.count()).select_from(User).where(User.plan_id == plan.id, User.status != "deleted"))
    return {**snapshot(plan), "users": int(users or 0)}


@router.get("/plans")
def list_plans(db: Session = Depends(get_db), ctx: AdminContext = Depends(require("billing.read"))) -> list[dict]:
    return [plan_out(db, p) for p in db.scalars(select(Plan).order_by(Plan.price_cents))]


@router.post("/plans", status_code=status.HTTP_201_CREATED)
def create_plan(payload: PlanIn, request: Request, db: Session = Depends(get_db),
                ctx: AdminContext = Depends(require("billing.write"))) -> dict:
    if db.scalar(select(Plan).where(Plan.key == payload.key)):
        raise HTTPException(status.HTTP_409_CONFLICT, "A plan with that key exists.")
    plan = Plan(**payload.model_dump())
    db.add(plan)
    db.flush()
    audit_admin(db, request, ctx, "plan.created", "plan", plan.id, after=snapshot(plan))
    db.commit()
    return plan_out(db, plan)


@router.patch("/plans/{plan_id}")
def update_plan(plan_id: uuid.UUID, payload: PlanPatchIn, request: Request, db: Session = Depends(get_db),
                ctx: AdminContext = Depends(require("billing.write"))) -> dict:
    plan = db.get(Plan, plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Plan not found.")
    before = snapshot(plan)
    for field, value in payload.model_dump(exclude_unset=True, exclude={"clear"}).items():
        if value is not None:
            setattr(plan, field, value)
    for field in payload.clear:
        setattr(plan, field, None)
    audit_admin(db, request, ctx, "plan.updated", "plan", plan.id, before=before, after=snapshot(plan))
    db.commit()
    return plan_out(db, plan)


@router.delete("/plans/{plan_id}")
def delete_plan(plan_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                ctx: AdminContext = Depends(require("billing.write"))) -> dict:
    plan = db.get(Plan, plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Plan not found.")
    out = plan_out(db, plan)
    in_use = out["users"] or db.scalar(select(func.count()).select_from(Subscription).where(Subscription.plan_id == plan.id))
    if in_use:
        plan.is_active = False  # keep history; just stop offering it
        action = "plan.deactivated"
    else:
        db.delete(plan)
        action = "plan.deleted"
    audit_admin(db, request, ctx, action, "plan", plan_id, before=out)
    db.commit()
    return {"ok": True, "action": action}


@router.get("/subscriptions")
def list_subscriptions(page: Page = Depends(), status_: str | None = Query(None, alias="status"),
                       db: Session = Depends(get_db), ctx: AdminContext = Depends(require("billing.read"))) -> dict:
    query = (select(Subscription, User.email, Plan.name).join(User, User.id == Subscription.user_id)
             .join(Plan, Plan.id == Subscription.plan_id).order_by(Subscription.created_at.desc()))
    if status_:
        query = query.where(Subscription.status == status_)
    return paginate(db, query, page, lambda row: {**snapshot(row[0]), "user_email": row[1], "plan_name": row[2]})


# ------------------------------------------------------------------ announcements


@router.get("/announcements")
def list_announcements(db: Session = Depends(get_db),
                       ctx: AdminContext = Depends(require("announcements.manage"))) -> list[dict]:
    return [snapshot(a) for a in db.scalars(select(Announcement).order_by(Announcement.created_at.desc()))]


@router.post("/announcements", status_code=status.HTTP_201_CREATED)
def create_announcement(payload: AnnouncementIn, request: Request, db: Session = Depends(get_db),
                        ctx: AdminContext = Depends(require("announcements.manage"))) -> dict:
    item = Announcement(**payload.model_dump(), created_by=ctx.id)
    db.add(item)
    db.flush()
    audit_admin(db, request, ctx, "announcement.created", "announcement", item.id, after=snapshot(item))
    db.commit()
    return snapshot(item)


@router.patch("/announcements/{item_id}")
def update_announcement(item_id: uuid.UUID, payload: AnnouncementIn, request: Request, db: Session = Depends(get_db),
                        ctx: AdminContext = Depends(require("announcements.manage"))) -> dict:
    item = db.get(Announcement, item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Announcement not found.")
    before = snapshot(item)
    for field, value in payload.model_dump().items():
        setattr(item, field, value)
    audit_admin(db, request, ctx, "announcement.updated", "announcement", item.id, before=before, after=snapshot(item))
    db.commit()
    return snapshot(item)


@router.delete("/announcements/{item_id}")
def delete_announcement(item_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
                        ctx: AdminContext = Depends(require("announcements.manage"))) -> dict:
    item = db.get(Announcement, item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Announcement not found.")
    before = snapshot(item)
    db.delete(item)
    audit_admin(db, request, ctx, "announcement.deleted", "announcement", item_id, before=before)
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------------ settings

SETTING_TYPES = {
    "signup_mode": lambda v: v in ("open", "invite_only", "closed"),
    "maintenance_mode": lambda v: isinstance(v, bool),
    "maintenance_message": lambda v: isinstance(v, str) and len(v) <= 500,
    "default_limits": lambda v: isinstance(v, dict),
    "feature_flags": lambda v: isinstance(v, dict) and all(isinstance(x, bool) for x in v.values()),
}


@router.get("/settings")
def get_settings_(db: Session = Depends(get_db), ctx: AdminContext = Depends(require("dashboard.read"))) -> dict:
    return {"values": all_settings(db), "editable": ctx.can("settings.write")}


@router.put("/settings")
def put_settings(payload: SettingsIn, request: Request, db: Session = Depends(get_db),
                 ctx: AdminContext = Depends(require("settings.write"))) -> dict:
    for key, value in payload.values.items():
        check = SETTING_TYPES.get(key)
        if check is None or key not in SETTINGS:
            raise HTTPException(422, f"Unknown setting {key!r}.")
        if not check(value):
            raise HTTPException(422, f"Invalid value for {key!r}.")
    before = all_settings(db)
    for key, value in payload.values.items():
        row = db.get(PlatformSetting, key)
        if row is None:
            db.add(PlatformSetting(key=key, value=value, updated_by=ctx.id))
        else:
            row.value, row.updated_by = value, ctx.id
    changed = {k: v for k, v in payload.values.items() if before.get(k) != v}
    audit_admin(db, request, ctx, "settings.updated", "settings", None,
                before={k: before.get(k) for k in changed}, after=changed)
    db.commit()
    return {"values": all_settings(db), "editable": True}
