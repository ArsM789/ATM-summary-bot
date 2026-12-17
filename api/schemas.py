"""Pydantic request and response schemas for the Deylo API."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class TelegramAuthRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    init_data: str = Field(min_length=1, max_length=16_384)


class PublicUser(BaseModel):
    telegram_id: int
    username: str | None
    first_name: str | None
    display_name: str
    city: str
    timezone: str
    notifications_enabled: bool


class TelegramAuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: PublicUser


class SessionResponse(BaseModel):
    authenticated: bool = True
    user: PublicUser


class LogoutResponse(BaseModel):
    success: bool = True


class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    due_date: str | None = Field(default=None, pattern=r"^\\d{4}-\\d{2}-\\d{2}$")
    due_time: str | None = Field(default=None, pattern=r"^([01]\\d|2[0-3]):[0-5]\\d$")
    priority: int = Field(default=2, ge=1, le=3)


class TaskPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    due_date: str | None = Field(default=None, pattern=r"^\\d{4}-\\d{2}-\\d{2}$")
    due_time: str | None = Field(default=None, pattern=r"^([01]\\d|2[0-3]):[0-5]\\d$")
    priority: int | None = Field(default=None, ge=1, le=3)
    status: str | None = Field(default=None, pattern=r"^(pending|completed|cancelled)$")


class TaskResponse(BaseModel):
    id: int
    title: str
    description: str | None
    due_date: str | None
    due_time: str | None
    priority: int
    status: str
    source: str
    created_at: str
    updated_at: str
    completed_at: str | None


class TaskListResponse(BaseModel):
    items: list[TaskResponse]
    limit: int
    offset: int
