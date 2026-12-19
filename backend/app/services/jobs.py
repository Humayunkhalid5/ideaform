"""Run an account/admin job inline (JOBS_INLINE) or on the Celery ``admin`` queue."""

from __future__ import annotations

import logging
import threading

from app.config import get_settings

logger = logging.getLogger(__name__)


def _inline(name: str, *args) -> None:
    from app.db.session import SessionLocal
    from app.services import accounts

    with SessionLocal() as db:
        if name == "export":
            import uuid

            accounts.run_export(db, uuid.UUID(str(args[0])))


def dispatch(name: str, *args, background: bool = True) -> None:
    """``export`` builds a data export ZIP for a DataRequest id."""
    if get_settings().jobs_inline:
        if background:
            threading.Thread(target=_inline, args=(name, *args), daemon=True).start()
        else:
            _inline(name, *args)
        return
    from app.worker.celery_app import celery_app

    celery_app.send_task(f"ideaform.admin.{name}", args=[str(a) for a in args], queue="admin")
