"""Public platform state for the web app: active announcements and public configuration."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.platform import Announcement
from app.schemas.support import AnnouncementOut
from app.services.platform_config import public_config

router = APIRouter(prefix="/platform", tags=["platform"])


@router.get("/announcements", response_model=list[AnnouncementOut])
def announcements(db: Session = Depends(get_db)) -> list[Announcement]:
    now = datetime.now(timezone.utc)
    return list(db.scalars(
        select(Announcement)
        .where(or_(Announcement.starts_at.is_(None), Announcement.starts_at <= now))
        .where(or_(Announcement.ends_at.is_(None), Announcement.ends_at > now))
        .order_by(Announcement.created_at.desc())
        .limit(5)
    ))


@router.get("/config")
def config(db: Session = Depends(get_db)) -> dict:
    return public_config(db)
