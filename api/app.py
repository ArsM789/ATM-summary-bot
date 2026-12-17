"""FastAPI application for the Deylo Mini App.

Run separately from the polling bot with:
    uvicorn api.app:app --host 0.0.0.0 --port 8000

Both processes use the same DATABASE_PATH and the same repositories/services.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from api.routes import auth, users
from config import load_settings
from database.auth_sessions import AuthSessionRepository
from database.database import Database
from database.repositories import UserRepository


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings = load_settings()
        db = Database(settings.database_path)
        await db.connect()
        app.state.settings = settings
        app.state.database = db
        app.state.users = UserRepository(db, settings)
        app.state.auth_sessions = AuthSessionRepository(db)
        try:
            yield
        finally:
            await db.close()

    application = FastAPI(
        title="Deylo API",
        version="1.0.0",
        description="Shared backend API for Deylo Telegram interfaces.",
        lifespan=lifespan,
    )
    application.include_router(auth.router, prefix="/api/v1")
    application.include_router(users.router, prefix="/api/v1")

    @application.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return application


app = create_app()
