"""Account lifecycle shared by both APIs and the background jobs: data export, deletion
(30 days pending, then purged), restore, and housekeeping."""

from __future__ import annotations

import io
import json
import logging
import os
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.agent import ProjectArtifact
from app.models.billing import UsageDaily
from app.models.evaluation import Evaluation, EvaluationDimension
from app.models.platform import DataRequest
from app.models.project import Project, ProjectRequirement, ProjectVersion
from app.models.support import SupportTicket, TicketMessage
from app.models.user import User
from app.services import audit
from app.services.audit import snapshot
from app.services.email import send_email

logger = logging.getLogger(__name__)

DELETE_GRACE_DAYS = 30
EXPORT_KEEP_DAYS = 7


def _now() -> datetime:
    return datetime.now(timezone.utc)


def export_dir() -> Path:
    path = Path(get_settings().data_export_dir)
    if not path.is_absolute():
        path = Path(__file__).resolve().parents[2] / path  # relative to backend/
    path.mkdir(parents=True, exist_ok=True)
    return path


# ------------------------------------------------------------------ export


def build_export(db: Session, user: User) -> bytes:
    """A ZIP with everything IdeaForm holds about the user, as JSON files."""
    projects = list(db.scalars(select(Project).where(Project.user_id == user.id)))
    project_ids = [p.id for p in projects]
    versions = list(db.scalars(select(ProjectVersion).where(ProjectVersion.project_id.in_(project_ids)))) if project_ids else []
    version_ids = [v.id for v in versions]
    reqs = list(db.scalars(select(ProjectRequirement).where(ProjectRequirement.version_id.in_(version_ids)))) if version_ids else []
    evaluations = list(db.scalars(select(Evaluation).where(Evaluation.version_id.in_(version_ids)))) if version_ids else []
    eval_ids = [e.id for e in evaluations]
    dims = list(db.scalars(select(EvaluationDimension).where(EvaluationDimension.evaluation_id.in_(eval_ids)))) if eval_ids else []
    artifacts = list(db.scalars(select(ProjectArtifact).where(ProjectArtifact.version_id.in_(version_ids)))) if version_ids else []
    tickets = list(db.scalars(select(SupportTicket).where(SupportTicket.user_id == user.id)))
    ticket_ids = [t.id for t in tickets]
    messages = list(db.scalars(
        select(TicketMessage).where(TicketMessage.ticket_id.in_(ticket_ids), TicketMessage.is_internal_note.is_(False))
    )) if ticket_ids else []
    usage = list(db.scalars(select(UsageDaily).where(UsageDaily.user_id == user.id).order_by(UsageDaily.day)))

    profile = snapshot(user, ("id", "email", "full_name", "status", "created_at", "last_login_at", "email_verified_at"))
    files = {
        "profile.json": profile,
        "projects.json": [snapshot(p) for p in projects],
        "versions.json": [snapshot(v) for v in versions],
        "requirements.json": [snapshot(r) for r in reqs],
        "evaluations.json": [snapshot(e) for e in evaluations],
        "evaluation_dimensions.json": [snapshot(d) for d in dims],
        "artifacts.json": [snapshot(a) for a in artifacts],
        "tickets.json": [snapshot(t) for t in tickets],
        "ticket_messages.json": [snapshot(m) for m in messages],
        "usage.json": [snapshot(u) for u in usage],
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.txt", f"IdeaForm data export for {user.email}, created {_now():%Y-%m-%d %H:%M} UTC.\n"
                                       "Each file is JSON. Internal support notes are not included.\n")
        for name, content in files.items():
            archive.writestr(name, json.dumps(content, indent=2, ensure_ascii=False, default=str))
    return buffer.getvalue()


def request_export(db: Session, user: User, requested_by: str) -> DataRequest:
    req = DataRequest(user_id=user.id, type="export", status="pending", requested_by=requested_by)
    db.add(req)
    db.flush()
    return req


def run_export(db: Session, request_id: uuid.UUID) -> DataRequest | None:
    req = db.get(DataRequest, request_id)
    if req is None or req.status not in ("pending", "failed"):
        return req
    user = db.get(User, req.user_id) if req.user_id else None
    if user is None:
        req.status, req.error = "failed", "account no longer exists"
        db.commit()
        return req
    req.status = "processing"
    db.commit()
    try:
        data = build_export(db, user)
        path = export_dir() / f"ideaform-export-{user.id}-{req.id.hex[:8]}.zip"
        path.write_bytes(data)
        req.file_path = str(path)
        req.status = "completed"
        req.completed_at = _now()
        req.expires_at = _now() + timedelta(days=EXPORT_KEEP_DAYS)
        audit.record(db, actor_type="system", actor_id=None, action="data_export.completed",
                     target_type="user", target_id=user.id, after={"request_id": str(req.id), "bytes": len(data)})
        db.commit()
        send_email(user.email, "Your IdeaForm data export is ready",
                   f"Your export is ready. Download it from Settings in IdeaForm within {EXPORT_KEEP_DAYS} days:\n"
                   f"{get_settings().app_url}/settings\n")
    except Exception as exc:  # noqa: BLE001 - recorded on the request
        logger.exception("export %s failed", request_id)
        db.rollback()
        req = db.get(DataRequest, request_id)
        req.status, req.error = "failed", str(exc)[:500]
        db.commit()
    return req


def cleanup_exports(db: Session) -> int:
    expired = list(db.scalars(
        select(DataRequest).where(DataRequest.type == "export", DataRequest.status == "completed",
                                  DataRequest.expires_at < _now())
    ))
    for req in expired:
        if req.file_path and os.path.exists(req.file_path):
            os.remove(req.file_path)
        req.file_path = None
        req.status = "canceled"
        req.error = "expired"
    db.commit()
    return len(expired)


# ------------------------------------------------------------------ deletion


def request_deletion(db: Session, user: User, requested_by: str) -> DataRequest:
    """Mark the account for deletion: signed out now, purged after 30 days unless restored."""
    user.status = "pending_deletion"
    user.deleted_at = _now()
    user.token_version = (user.token_version or 0) + 1
    req = DataRequest(user_id=user.id, type="delete", status="pending", requested_by=requested_by,
                      expires_at=_now() + timedelta(days=DELETE_GRACE_DAYS))
    db.add(req)
    db.flush()
    return req


def restore(db: Session, user: User) -> None:
    user.status = "active"
    user.deleted_at = None
    db.execute(
        update(DataRequest).where(DataRequest.user_id == user.id, DataRequest.type == "delete",
                                  DataRequest.status == "pending").values(status="canceled")
    )


def purge_user(db: Session, user: User) -> None:
    """Remove the user's content; keep a tombstone row (id only) so audit rows stay meaningful."""
    db.execute(delete(Project).where(Project.user_id == user.id))
    db.execute(delete(UsageDaily).where(UsageDaily.user_id == user.id))
    tombstone = f"deleted-{user.id}@deleted.invalid"
    user.email = tombstone
    user.full_name = None
    user.password_hash = "!"
    user.status = "deleted"
    user.plan_id = None
    user.token_version = (user.token_version or 0) + 1
    db.execute(
        update(DataRequest).where(DataRequest.user_id == user.id, DataRequest.type == "delete",
                                  DataRequest.status == "pending").values(status="completed", completed_at=_now())
    )
    # the audit log keeps the user id; drop the email from earlier rows (append-only bypass)
    db.execute(text("SET LOCAL ideaform.audit_redact = 'on'"))
    db.execute(
        text("UPDATE audit_logs SET before = CASE WHEN before ? 'email' THEN before - 'email' ELSE before END, "
             "after = CASE WHEN after ? 'email' THEN after - 'email' ELSE after END "
             "WHERE target_type = 'user' AND target_id = :id"),
        {"id": str(user.id)},
    )
    audit.record(db, actor_type="system", actor_id=None, action="user.purged", target_type="user", target_id=user.id)
    logger.info("purged account %s", user.id)


def purge_due(db: Session) -> int:
    cutoff = _now() - timedelta(days=DELETE_GRACE_DAYS)
    users = list(db.scalars(select(User).where(User.status == "pending_deletion", User.deleted_at < cutoff)))
    for user in users:
        purge_user(db, user)
        db.commit()
    return len(users)
