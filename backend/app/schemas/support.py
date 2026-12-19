"""Support, platform and account bodies for the product API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal["Account", "Billing", "Bug", "Analysis quality", "Data and privacy", "Other"]


class TicketCreate(BaseModel):
    subject: str = Field(min_length=3, max_length=300)
    category: Category = "Other"
    body: str = Field(min_length=5, max_length=10_000)
    project_id: uuid.UUID | None = None


class MessageCreate(BaseModel):
    body: str = Field(min_length=1, max_length=10_000)


class RatingIn(BaseModel):
    satisfaction: int = Field(ge=1, le=5)


class TicketMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    author_type: str
    body: str
    created_at: datetime


class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    number: int
    subject: str
    category: str
    status: str
    project_id: uuid.UUID | None = None
    satisfaction: int | None = None
    created_at: datetime
    updated_at: datetime


class TicketDetailOut(TicketOut):
    messages: list[TicketMessageOut] = []


class AnnouncementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    body: str
    level: str
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class DataRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: str
    status: str
    created_at: datetime
    completed_at: datetime | None = None
    expires_at: datetime | None = None


class DeleteAccountIn(BaseModel):
    password: str
    confirm: Literal["DELETE"]
