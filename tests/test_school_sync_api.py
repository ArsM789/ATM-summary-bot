from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import tempfile
import threading
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

import _shims  # noqa: F401

from fastapi import Request
from fastapi.testclient import TestClient

from api.app import create_app
from config import Settings


BOT_TOKEN = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi"


def make_settings(path: Path, *, demo_enabled: bool = True) -> Settings:
    return Settings(
        bot_token=BOT_TOKEN, bot_name="Deylo", default_city="Казань",
        default_latitude=55.79, default_longitude=49.12,
        default_timezone="Europe/Moscow", default_send_time="07:00",
        default_evening_time="18:00", admin_id=10101, broadcast_rate=15.0,
        max_user_events=10, database_path=path, weather_cache_ttl=0,
        weather_timeout=5, weather_retries=0, log_level="INFO", custom_emoji={},
        app_environment="development", enable_demo_tools=demo_enabled,
    )


def make_init_data(telegram_id: int) -> str:
    fields = {
        "auth_date": str(int(time.time())),
        "query_id": f"demo-query-{telegram_id}",
        "user": json.dumps({"id": telegram_id, "first_name": f"Student{telegram_id}"},
                           separators=(",", ":")),
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret_key = hmac.new(BOT_TOKEN.encode(), b"WebAppData", hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class DemoSyncApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        settings = make_settings(Path(self.temp_dir.name) / "demo-sync.db")
        app = create_app(settings)

        self.writer_started = threading.Event()
        self.release_writer = threading.Event()

        @app.post("/_test/hold-writer")
        async def hold_writer(request: Request):
            database = request.app.state.database
            await database.execute(
                "UPDATE data_sync_status SET status = 'running' "
                "WHERE provider = 'demo' AND entity_type = 'schedule' AND entity_key = 'user:10101'"
            )
            async with database.transaction() as conn:
                await conn.execute("UPDATE users SET name = name WHERE telegram_id = 10101")
                self.writer_started.set()
                await asyncio.to_thread(self.release_writer.wait, 2)
            return {"ok": True}

        self.client = TestClient(app)
        self.client.__enter__()
        self.admin_token = self._login(10101)
        self.other_token = self._login(20202)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def _login(self, telegram_id: int) -> str:
        response = self.client.post("/api/v1/auth/telegram", json={"init_data": make_init_data(telegram_id)})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["access_token"]

    @staticmethod
    def _headers(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_seed_reload_and_read_endpoints(self):
        headers = self._headers(self.admin_token)
        first = self.client.post("/api/v1/dev/demo/reload", headers=headers)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["status"], "success")
        self.assertEqual(first.json()["data"]["timetable_lessons"], 20)

        monday = date.today() + timedelta(days=(7 - date.today().weekday()) % 7)
        schedule = self.client.get(
            "/api/v1/schedule", params={"date": monday.isoformat()}, headers=headers
        )
        homework = self.client.get("/api/v1/homework", headers=headers)
        grades = self.client.get("/api/v1/grades", headers=headers)
        profile = self.client.get("/api/v1/registration/status", headers=headers)

        self.assertEqual(schedule.status_code, 200, schedule.text)
        self.assertEqual(len(schedule.json()["lessons"]), 4)
        self.assertEqual(len(homework.json()["items"]), 5)
        self.assertEqual(len(grades.json()["items"]), 3)
        self.assertEqual(profile.json()["profile"]["class_name"], "9Д")

        homework_id = homework.json()["items"][0]["id"]
        completed = self.client.patch(
            f"/api/v1/homework/{homework_id}/status", headers=headers, json={"status": "completed"}
        )
        self.assertEqual(completed.status_code, 200)

        second = self.client.post("/api/v1/dev/demo/reload", headers=headers)
        self.assertEqual(second.status_code, 200, second.text)
        homework_again = self.client.get("/api/v1/homework", headers=headers)
        self.assertEqual(len(homework_again.json()["items"]), 5)
        refreshed_item = next(item for item in homework_again.json()["items"] if item["id"] == homework_id)
        self.assertEqual(refreshed_item["status"], "completed")

        sync = self.client.get("/api/v1/sync/status", headers=headers)
        self.assertEqual(sync.status_code, 200, sync.text)
        self.assertEqual(
            {item["entity_type"] for item in sync.json()["items"]},
            {"profile", "schedule", "homework", "grades"},
        )
        self.assertTrue(all(item["status"] == "success" for item in sync.json()["items"]))
        self.assertTrue(all(item["is_loading"] is False for item in sync.json()["items"]))

    def test_running_status_is_visible_while_shared_database_writer_is_locked(self):
        from concurrent.futures import ThreadPoolExecutor

        headers = self._headers(self.admin_token)
        self.client.post("/api/v1/dev/demo/reload", headers=headers)
        # Keep the shared Database transaction lock held while a second HTTP request
        # reads sync state through its independent SQLite WAL reader connection.
        with ThreadPoolExecutor(max_workers=1) as executor:
            writer = executor.submit(self.client.post, "/_test/hold-writer")
            self.assertTrue(self.writer_started.wait(timeout=2))
            response = self.client.get("/api/v1/sync/status", headers=headers)
            self.release_writer.set()
            self.assertEqual(writer.result(timeout=3).status_code, 200)
        self.assertEqual(response.status_code, 200, response.text)
        schedule_state = next(x for x in response.json()["items"] if x["entity_type"] == "schedule")
        self.assertTrue(schedule_state["is_loading"])
        self.assertEqual(schedule_state["status"], "running")

    def test_reload_is_admin_only_and_demo_route_can_be_disabled(self):
        forbidden = self.client.post(
            "/api/v1/dev/demo/reload", headers=self._headers(self.other_token)
        )
        self.assertEqual(forbidden.status_code, 403)

        settings = make_settings(Path(self.temp_dir.name) / "disabled.db", demo_enabled=False)
        with TestClient(create_app(settings)) as disabled:
            token = self._login_with(disabled, 10101)
            response = disabled.post(
                "/api/v1/dev/demo/reload", headers=self._headers(token)
            )
            self.assertEqual(response.status_code, 404)

    @staticmethod
    def _login_with(client: TestClient, telegram_id: int) -> str:
        response = client.post("/api/v1/auth/telegram", json={"init_data": make_init_data(telegram_id)})
        if response.status_code != 200:
            raise AssertionError(response.text)
        return response.json()["access_token"]


if __name__ == "__main__":
    unittest.main()
