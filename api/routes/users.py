"""Current authenticated user's public profile."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from api.dependencies import AuthenticatedSession, get_authenticated_session
from api.routes.auth import public_user
from api.schemas import PublicUser


router = APIRouter(tags=["users"])


@router.get("/me", response_model=PublicUser)
async def get_me(
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> PublicUser:
    return public_user(session.user)
