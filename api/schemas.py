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
