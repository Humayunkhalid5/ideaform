"""Account and admin jobs on the ``admin`` Celery queue (nightly ones run from beat).

With JOBS_INLINE the API runs exports itself (app.services.jobs) and the nightly jobs can be
run by hand: ``python -m app.admin.cli nightly``.
"""

from __future__ import annotations

import uuid

from app.db.session import SessionLocal
from app.services import accounts, support
from app.services.email import send_email
from app.worker.celery_app import celery_app


@celery_app.task(name="ideaform.admin.export", queue="admin")
def export(request_id: str) -> str:
    with SessionLocal() as db:
        req = accounts.run_export(db, uuid.UUID(request_id))
        return req.status if req else "missing"


@celery_app.task(name="ideaform.admin.purge_deleted", queue="admin")
def purge_deleted() -> int:
    with SessionLocal() as db:
        return accounts.purge_due(db)


@celery_app.task(name="ideaform.admin.auto_close_tickets", queue="admin")
def auto_close_tickets() -> int:
    with SessionLocal() as db:
        return support.auto_close_resolved(db)


@celery_app.task(name="ideaform.admin.cleanup_exports", queue="admin")
def cleanup_exports() -> int:
    with SessionLocal() as db:
        return accounts.cleanup_exports(db)


@celery_app.task(name="ideaform.admin.email", queue="admin")
def email(to: str, subject: str, body: str) -> bool:
    return send_email(to, subject, body)
