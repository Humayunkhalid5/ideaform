"""Request bodies of the admin API (responses are plain dicts built in the routers)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class SecondFactorIn(BaseModel):
    code: str | None = Field(default=None, max_length=10)
    recovery_code: str | None = Field(default=None, max_length=40)
    # re-confirming with the password, allowed only when ADMIN_REQUIRE_2FA is off
    password: str | None = Field(default=None, max_length=200)


class EnrollIn(BaseModel):
    token: str = Field(max_length=200)


class AcceptInviteIn(BaseModel):
    token: str = Field(max_length=200)
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(max_length=200)
    code: str | None = Field(default=None, max_length=10)  # required while 2FA is on


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str


class InviteIn(BaseModel):
    email: EmailStr
    role_ids: list[uuid.UUID] = Field(min_length=1)


class AdminPatchIn(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    role_ids: list[uuid.UUID] | None = None
    status: Literal["active", "disabled"] | None = None


class RoleIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    name: str = Field(min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    permissions: list[str] = []


class RolePatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    permissions: list[str] | None = None


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class UserPatchIn(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    daily_token_limit: int | None = Field(default=None, ge=0)
    clear_daily_token_limit: bool = False


class NoteIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class SetPlanIn(BaseModel):
    plan_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=500)


class TicketPatchIn(BaseModel):
    status: Literal["open", "pending", "on_hold", "resolved", "closed"] | None = None
    priority: Literal["urgent", "high", "normal", "low"] | None = None
    assignee_id: uuid.UUID | None = None
    unassign: bool = False
    category: str | None = None


class TicketMessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=10_000)
    internal: bool = False
    status: Literal["open", "pending", "on_hold", "resolved", "closed"] | None = None


class AdminTicketCreateIn(BaseModel):
    user_id: uuid.UUID
    subject: str = Field(min_length=3, max_length=300)
    body: str = Field(min_length=1, max_length=10_000)
    category: str = "Other"
    priority: Literal["urgent", "high", "normal", "low"] = "normal"


class CannedIn(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    body: str = Field(min_length=1, max_length=10_000)
    category: str | None = None


class PlanIn(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    name: str = Field(min_length=1, max_length=80)
    price_cents: int = Field(ge=0)
    currency: str = "usd"
    interval: Literal["month", "year", "none"] = "month"
    daily_token_limit: int | None = Field(default=None, ge=0)
    max_projects: int | None = Field(default=None, ge=0)
    max_runs_per_month: int | None = Field(default=None, ge=0)
    features: dict[str, Any] = {}
    is_active: bool = True


class PlanPatchIn(BaseModel):
    name: str | None = None
    price_cents: int | None = Field(default=None, ge=0)
    currency: str | None = None
    interval: Literal["month", "year", "none"] | None = None
    daily_token_limit: int | None = Field(default=None, ge=0)
    max_projects: int | None = Field(default=None, ge=0)
    max_runs_per_month: int | None = Field(default=None, ge=0)
    features: dict[str, Any] | None = None
    is_active: bool | None = None
    clear: list[Literal["daily_token_limit", "max_projects", "max_runs_per_month"]] = []


class AnnouncementIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(default="", max_length=5000)
    level: Literal["info", "warning", "critical"] = "info"
    audience: Literal["all", "free", "paid"] = "all"
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class SettingsIn(BaseModel):
    values: dict[str, Any]


class KbSourceIn(BaseModel):
    kb: Literal["A", "B"] = "A"
    title: str = Field(min_length=2, max_length=500)
    text: str = Field(min_length=50, max_length=500_000)
    url: str | None = None
    publisher: str | None = None
    source_type: str | None = "docs"
    category: str | None = "general"
    licence_note: str = Field(min_length=2)
    attribution: str = Field(min_length=2)


class KbPromoteIn(BaseModel):
    kb: Literal["A", "B"] = "A"
    licence_note: str = Field(min_length=2)
    attribution: str = Field(min_length=2)
    reason: str = Field(min_length=3, max_length=500)


class KbPatchIn(BaseModel):
    restricted: bool | None = None
    title: str | None = None
    category: str | None = None
