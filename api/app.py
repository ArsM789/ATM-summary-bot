"""FastAPI application for the Deylo Mini App.

Run separately from the polling bot with:
    uvicorn api.app:app --host 0.0.0.0 --port 8000

Both processes use the same DATABASE_PATH and the same repositories/services.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
import os
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from api.routes import auth, school, sync, tasks, users
from api.errors import install_error_handlers
from config import Settings, load_settings
from database.auth_sessions import AuthSessionRepository
from database.database import Database
from database.repositories import UserRepository
from database.task_repository import TaskRepository
from database.school_repository import SchoolDataRepository
from services.task_service import TaskService
from services.registration_service import RegistrationService, SchoolDataService
from services.school_services import ScheduleService, HomeworkService, GradeService


def create_app(settings_override: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings = settings_override or load_settings()
        db = Database(settings.database_path)
        await db.connect()
        app.state.settings = settings
        app.state.database = db
        app.state.users = UserRepository(db, settings)
        app.state.auth_sessions = AuthSessionRepository(db)
        app.state.tasks = TaskService(TaskRepository(db))
        school_repository = SchoolDataRepository(db)
        app.state.school_data = SchoolDataService(school_repository)
        app.state.registration = RegistrationService(school_repository)
        app.state.schedule = ScheduleService(school_repository)
        app.state.homework = HomeworkService(school_repository)
        app.state.grades = GradeService(school_repository)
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
    allowed_origins = [
        origin.strip()
        for origin in os.getenv("MINIAPP_ALLOWED_ORIGINS", "https://arsm789.github.io").split(",")
        if origin.strip()
    ]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    application.include_router(auth.router, prefix="/api/v1")
    application.include_router(users.router, prefix="/api/v1")
    application.include_router(tasks.router, prefix="/api/v1")
    application.include_router(school.router, prefix="/api/v1")
    application.include_router(sync.router, prefix="/api/v1")

    @application.middleware("http")
    async def attach_request_id(request, call_next):
        request.state.request_id = uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    install_error_handlers(application)

    @application.get("/health", tags=["system"])
    async def health(request: Request) -> dict[str, str]:
        await request.app.state.database.fetchone("SELECT 1")
        return {"status": "ok", "database": "ok"}

    return application


app = create_app()
