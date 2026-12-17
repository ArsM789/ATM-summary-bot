"""Telegram Mini App login, session inspection and logout."""
from __future__ import annotations

import hashlib
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status

from api.dependencies import AuthenticatedSession, get_authenticated_session
from api.schemas import (
    LogoutResponse,
    PublicUser,
    SessionResponse,
    TelegramAuthRequest,
    TelegramAuthResponse,
)
from services.telegram_webapp_auth import TelegramInitDataError, validate_telegram_init_data


router = APIRouter(prefix="/auth", tags=["auth"])
SESSION_TTL_SECONDS = 30 * 24 * 60 * 60


def public_user(user) -> PublicUser:
    return PublicUser(
        telegram_id=user.telegram_id,
        username=user.username,
        first_name=user.first_name,
        display_name=user.name,
        city=user.city,
        timezone=user.timezone,
        notifications_enabled=user.notifications_enabled,
    )


@router.post("/telegram", response_model=TelegramAuthResponse)
async def authenticate_telegram(
    payload: TelegramAuthRequest,
    request: Request,
) -> TelegramAuthResponse:
    settings = request.app.state.settings
    try:
        identity = validate_telegram_init_data(payload.init_data, settings.bot_token)
    except TelegramInitDataError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    users = request.app.state.users
    if await users.is_banned(identity.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Доступ к Deylo ограничен")

    user = await users.get_or_create(identity.id, identity.first_name, identity.username)
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = int(time.time())
    expires_at = now + SESSION_TTL_SECONDS
    await request.app.state.auth_sessions.create(
        token_hash=token_hash,
        telegram_id=user.telegram_id,
        expires_at=expires_at,
        now_ts=now,
    )
    return TelegramAuthResponse(
        access_token=raw_token,
        expires_in=SESSION_TTL_SECONDS,
        user=public_user(user),
    )


@router.get("/session", response_model=SessionResponse)
async def get_session(
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> SessionResponse:
    return SessionResponse(user=public_user(session.user))


@router.post("/logout", response_model=LogoutResponse)
async def logout(
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> LogoutResponse:
    await request.app.state.auth_sessions.revoke(session.token_hash)
    return LogoutResponse()
