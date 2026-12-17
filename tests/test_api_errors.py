from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode

import _shims  # noqa: F401

from fastapi.testclient import TestClient

from api.app import create_app
from config import Settings


BOT_TOKEN = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi"


def make_settings(path: Path) -> Settings:
    return Settings(
        bot_token=BOT_TOKEN, bot_name="Deylo", default_city="Казань",
        default_latitude=55.79, default_longitude=49.12,
        default_timezone="Europe/Moscow", default_send_time="07:00",
        default_evening_time="18:00", admin_id=None, broadcast_rate=15.0,
        max_user_events=10, database_path=path, weather_cache_ttl=0,
        weather_timeout=5, weather_retries=0, log_level="INFO", custom_emoji={},
    )


class ApiErrorHandlingTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        app = create_app(make_settings(Path(self.temp_dir.name) / "errors.db"))

        @app.get("/test/boom")
        async def raise_unexpected_error():
            raise RuntimeError("internal credentials must not leak")

        @app.get("/test/database-busy")
        async def raise_database_busy():
            raise sqlite3.OperationalError("database is locked")

        self.client = TestClient(app, raise_server_exceptions=False)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def test_http_and_validation_errors_have_stable_contract(self):
        unauthorized = self.client.get("/api/v1/me")
        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(unauthorized.json()["error"]["code"], "unauthorized")
        self.assertFalse(unauthorized.json()["error"]["retryable"])
        self.assertEqual(
            unauthorized.headers["X-Request-ID"],
            unauthorized.json()["error"]["request_id"],
        )

        invalid = self.client.post("/api/v1/auth/telegram", json={})
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(invalid.json()["error"]["code"], "validation_error")
        self.assertFalse(invalid.json()["error"]["retryable"])

    def test_internal_error_does_not_expose_exception_details(self):
        response = self.client.get("/test/boom")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "internal_error")
        self.assertNotIn("credentials", response.text)
        self.assertIn("X-Request-ID", response.headers)

    def test_transient_database_lock_is_retryable(self):
        response = self.client.get("/test/database-busy")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "database_busy")
        self.assertTrue(response.json()["error"]["retryable"])
        self.assertEqual(response.headers["Retry-After"], "1")

    def test_health_checks_database_connection(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "database": "ok"})


if __name__ == "__main__":
    unittest.main()
