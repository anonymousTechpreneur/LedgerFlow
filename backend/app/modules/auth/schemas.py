"""Auth module schemas and Principal DTO."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class Principal(BaseModel):
    """Authenticated owner principal attached to requests."""

    user_id: UUID
    business_id: UUID
    auth_session_id: UUID
    username: str
    role: str = "OWNER"


class SetupRequest(BaseModel):
    """First-run owner setup request."""

    business_name: str = Field(min_length=1, max_length=120)
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=6, max_length=128)


class LoginRequest(BaseModel):
    """Owner login request."""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    device_label: str | None = Field(default=None, max_length=80)


class UserView(BaseModel):
    """Public owner view."""

    id: UUID
    username: str
    role: str


class BusinessView(BaseModel):
    """Public business view."""

    id: UUID
    name: str


class MeView(BaseModel):
    """Response for /auth/setup, /auth/login, and /auth/me."""

    user: UserView
    business: BusinessView
    demo_mode: bool


class DeviceView(BaseModel):
    """Active device session view."""

    id: UUID
    device_label: str | None
    user_agent: str | None
    last_seen_at: datetime
    expires_at: datetime
    current: bool = False
