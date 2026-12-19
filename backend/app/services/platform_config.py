"""Platform settings stored in ``platform_settings`` with code defaults as fallback."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.seed_data import SETTINGS
from app.models.platform import PlatformSetting

PUBLIC_KEYS = ("signup_mode", "maintenance_mode", "maintenance_message", "feature_flags")


def get_setting(db: Session, key: str) -> Any:
    row = db.get(PlatformSetting, key)
    if row is None:
        return SETTINGS.get(key)
    return row.value


def all_settings(db: Session) -> dict[str, Any]:
    values = dict(SETTINGS)
    for row in db.scalars(select(PlatformSetting)):
        values[row.key] = row.value
    return values


def feature_enabled(db: Session, flag: str) -> bool:
    flags = get_setting(db, "feature_flags") or {}
    return bool(flags.get(flag, True)) if isinstance(flags, dict) else True


def public_config(db: Session) -> dict[str, Any]:
    values = all_settings(db)
    return {k: values.get(k) for k in PUBLIC_KEYS}
