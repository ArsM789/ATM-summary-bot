from __future__ import annotations

import hashlib
import hmac
import json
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


def make_settings(database_path: Path) -> Settings:
    return Settings(
        bot_token=BOT_TOKEN,
        bot_name="Deylo",
        default_city="Казань",
        default_latitude=55.79,
        default_longitude=49.12,
        default_timezone="Europe/Moscow",
        default_send_time="07:00",
        default_evening_time="18:00",
        admin_id=None,
        broadcast_rate=15.0,
        max_user_events=10,
        database_path=database_path,
        weather_cache_ttl=0,
        weather_timeout=5,
        weather_retries=0,
        log_level="INFO",
        custom_emoji={},
    )


def make_init_data(telegram_id: int, *, auth_date: int | None = None) -> str:
    auth_date = int(time.time()) if auth_date is None else auth_date
    fields = {
        "auth_date": str(auth_date),
        "query_id": f"query-{telegram_id}",
        "user": json.dumps(
            {
                "id": telegram_id,
                "first_name": f"User{telegram_id}",
                "username": f"user{telegram_id}",
                "language_code": "ru",
            },
            separators=(",", ":"),
        ),
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret_key = hmac.new(BOT_TOKEN.encode(), b"WebAppData", hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class MiniAppApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        settings = make_settings(Path(self.temp_dir.name) / "miniapp.db")
        self.client = TestClient(create_app(settings))
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def login(self, telegram_id: int) -> str:
        response = self.client.post(
            "/api/v1/auth/telegram",
            json={"init_data": make_init_data(telegram_id)},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["access_token"]

    def test_auth_profile_and_logout(self):
        token = self.login(12345)
        headers = {"Authorization": f"Bearer {token}"}

        profile = self.client.get("/api/v1/me", headers=headers)
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["telegram_id"], 12345)

        session = self.client.get("/api/v1/auth/session", headers=headers)
        self.assertEqual(session.status_code, 200)
        self.assertTrue(session.json()["authenticated"])

        logout = self.client.post("/api/v1/auth/logout", headers=headers)
        self.assertEqual(logout.status_code, 200)
        denied = self.client.get("/api/v1/me", headers=headers)
        self.assertEqual(denied.status_code, 401)

    def test_invalid_init_data_is_rejected(self):
        response = self.client.post(
            "/api/v1/auth/telegram",
            json={"init_data": make_init_data(12345).replace("user12345", "changed")},
        )
        self.assertEqual(response.status_code, 401)

    def test_task_crud_and_user_isolation_through_http_api(self):
        owner_token = self.login(11111)
        other_token = self.login(22222)
        owner_headers = {"Authorization": f"Bearer {owner_token}"}
        other_headers = {"Authorization": f"Bearer {other_token}"}

        created = self.client.post(
            "/api/v1/tasks",
            headers=owner_headers,
            json={
                "title": "Подготовить доклад",
                "description": "История",
                "due_date": "2026-12-20",
                "due_time": "15:30",
                "priority": 1,
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        task = created.json()
        self.assertEqual(task["source"], "miniapp")

        listed = self.client.get("/api/v1/tasks", headers=owner_headers)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["items"]), 1)

        hidden = self.client.get(f"/api/v1/tasks/{task['id']}", headers=other_headers)
        self.assertEqual(hidden.status_code, 404)

        updated = self.client.patch(
            f"/api/v1/tasks/{task['id']}",
            headers=owner_headers,
            json={"status": "completed"},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["status"], "completed")

        deleted = self.client.delete(f"/api/v1/tasks/{task['id']}", headers=owner_headers)
        self.assertEqual(deleted.status_code, 204)

    def test_malformed_bearer_token_is_rejected(self):
        response = self.client.get(
            "/api/v1/me",
            headers={"Authorization": "Bearer not-a-real-session-token"},
        )
        self.assertEqual(response.status_code, 401)

    def test_api_requires_authentication_and_validates_task_dates(self):
        unauthenticated = self.client.get("/api/v1/tasks")
        self.assertEqual(unauthenticated.status_code, 401)

        token = self.login(33333)
        response = self.client.post(
            "/api/v1/tasks",
            headers={"Authorization": f"Bearer {token}"},
            json={"title": "Bad date", "due_date": "not-a-date"},
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
