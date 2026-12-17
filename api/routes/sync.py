"""Data-sync state and guarded demo reload endpoint."""
from __future__ import annotations

import aiosqlite

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from api.dependencies import AuthenticatedSession, get_authenticated_session
from database.demo_seed import seed_demo_school


router = APIRouter(tags=["sync"])


class SyncStateItem(BaseModel):
    entity_type: str
    provider: str | None = None
    status: str
    is_loading: bool
    retryable: bool
    last_synced_at: str | None = None
    last_error: str | None = None
    updated_at: str | None = None


class SyncStatusResponse(BaseModel):
    items: list[SyncStateItem]


@router.get("/sync/status", response_model=SyncStatusResponse)
async def get_sync_status(
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> SyncStatusResponse:
    # Use a second read connection. Database intentionally serializes its shared
    # connection with an asyncio lock; a separate WAL reader can still see the last
    # committed "running" state while an importer holds the main write transaction.
    read_db = await aiosqlite.connect(request.app.state.settings.database_path)
    read_db.row_factory = aiosqlite.Row
    try:
        await read_db.execute("PRAGMA busy_timeout=1000")
        cursor = await read_db.execute(
            """
            SELECT provider, entity_type, status, last_synced_at, last_error, updated_at
            FROM data_sync_status
            WHERE entity_key = ?
            ORDER BY updated_at DESC
            """,
            (f"user:{session.user.telegram_id}",),
        )
        rows = await cursor.fetchall()
    finally:
        await read_db.close()
    by_type = {}
    for row in rows:
        by_type.setdefault(row["entity_type"], row)
    items = []
    for entity_type in ("profile", "schedule", "homework", "grades"):
        row = by_type.get(entity_type)
        current_status = row["status"] if row else "unavailable"
        items.append(
            SyncStateItem(
                entity_type=entity_type,
                provider=row["provider"] if row else None,
                status=current_status,
                is_loading=current_status == "running",
                retryable=current_status in {"error", "unavailable"},
                last_synced_at=row["last_synced_at"] if row else None,
                last_error=row["last_error"] if row else None,
                updated_at=row["updated_at"] if row else None,
            )
        )
    return SyncStatusResponse(items=items)


@router.post("/dev/demo/reload")
async def reload_demo_data(
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> dict:
    settings = request.app.state.settings
    if settings.app_environment != "development" or not settings.enable_demo_tools:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Маршрут не найден")
    if settings.admin_id is None or session.user.telegram_id != settings.admin_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Недостаточно прав")

    result = await seed_demo_school(request.app.state.database, session.user.telegram_id)
    return {
        "status": "success",
        "is_loading": False,
        "message": "Демонстрационные данные обновлены",
        "data": result,
    }
