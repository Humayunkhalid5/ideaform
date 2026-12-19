"""Authentication request/response bodies."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=200)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str | None = None
    daily_token_limit: int | None = None
    created_at: datetime


class MeOut(UserOut):
    status: str = "active"
    email_verified: bool = False
    # plan, daily token limit and use today, runs this month, projects
    limits: dict | None = None
    # true in a read-only support view opened by an admin
    impersonated: bool = False


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(max_length=2000)
    password: str = Field(min_length=8, max_length=128)
