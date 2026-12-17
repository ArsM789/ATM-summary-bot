"""Consistent, safe error responses for the public API."""
from __future__ import annotations

import logging
import sqlite3

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.status import HTTP_500_INTERNAL_SERVER_ERROR, HTTP_503_SERVICE_UNAVAILABLE
from fastapi.encoders import jsonable_encoder


logger = logging.getLogger("deylo.api")


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "unknown")


def _http_code(status_code: int) -> str:
    return {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        409: "conflict",
        422: "validation_error",
        429: "rate_limited",
        503: "service_unavailable",
    }.get(status_code, "http_error")


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        message = detail if isinstance(detail, str) else "Запрос отклонён"
        retryable = exc.status_code in {408, 429, 502, 503, 504}
        payload = {
            "detail": detail,
            "error": {
                "code": _http_code(exc.status_code),
                "message": message,
                "retryable": retryable,
                "request_id": _request_id(request),
            },
        }
        return JSONResponse(
            status_code=exc.status_code,
            content=jsonable_encoder(payload),
            headers={**(exc.headers or {}), "X-Request-ID": _request_id(request)},
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = jsonable_encoder(exc.errors())
        return JSONResponse(
            status_code=422,
            content={
                "detail": errors,
                "error": {
                    "code": "validation_error",
                    "message": "Проверьте параметры запроса",
                    "retryable": False,
                    "request_id": _request_id(request),
                },
            },
            headers={"X-Request-ID": _request_id(request)},
        )

    @app.exception_handler(sqlite3.OperationalError)
    async def handle_database_operational_error(request: Request, exc: sqlite3.OperationalError) -> JSONResponse:
        busy = "locked" in str(exc).lower() or "busy" in str(exc).lower()
        status_code = HTTP_503_SERVICE_UNAVAILABLE if busy else HTTP_500_INTERNAL_SERVER_ERROR
        logger.error("SQLite operation failed; request_id=%s", _request_id(request), exc_info=(type(exc), exc, exc.__traceback__))
        return JSONResponse(
            status_code=status_code,
            content={
                "detail": "База данных временно занята" if busy else "Ошибка базы данных",
                "error": {
                    "code": "database_busy" if busy else "database_error",
                    "message": "Повторите запрос позже" if busy else "Не удалось выполнить операцию",
                    "retryable": busy,
                    "request_id": _request_id(request),
                },
            },
            headers={
                **({"Retry-After": "1"} if busy else {}),
                "X-Request-ID": _request_id(request),
            },
        )

    @app.exception_handler(sqlite3.Error)
    async def handle_database_error(request: Request, exc: sqlite3.Error) -> JSONResponse:
        logger.error("SQLite error; request_id=%s", _request_id(request), exc_info=(type(exc), exc, exc.__traceback__))
        return JSONResponse(
            status_code=HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "detail": "Ошибка базы данных",
                "error": {
                    "code": "database_error",
                    "message": "Не удалось выполнить операцию",
                    "retryable": False,
                    "request_id": _request_id(request),
                },
            },
            headers={"X-Request-ID": _request_id(request)},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled API error; request_id=%s", _request_id(request), exc_info=(type(exc), exc, exc.__traceback__))
        return JSONResponse(
            status_code=HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "detail": "Внутренняя ошибка сервера",
                "error": {
                    "code": "internal_error",
                    "message": "Сервис временно не смог обработать запрос",
                    "retryable": True,
                    "request_id": _request_id(request),
                },
            },
            headers={"X-Request-ID": _request_id(request)},
        )
