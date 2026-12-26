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
from database.database import Database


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
        admin_id=10101,
        broadcast_rate=15.0,
        max_user_events=10,
        database_path=database_path,
        weather_cache_ttl=0,
        weather_timeout=5,
        weather_retries=0,
        log_level="INFO",
        custom_emoji={},
    )


def make_init_data(telegram_id: int) -> str:
    fields = {
        "auth_date": str(int(time.time())),
        "query_id": f"school-query-{telegram_id}",
        "user": json.dumps(
            {"id": telegram_id, "first_name": f"Student{telegram_id}", "username": f"student{telegram_id}"},
            separators=(",", ":"),
        ),
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret_key = hmac.new(BOT_TOKEN.encode(), b"WebAppData", hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class SchoolApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        settings = make_settings(Path(self.temp_dir.name) / "school-api.db")
        self._run(self._seed_school_data(settings.database_path))
        self.client = TestClient(create_app(settings))
        self.client.__enter__()
        self.tokens = {
            10101: self._login(10101),
            20202: self._login(20202),
            30303: self._login(30303),
        }
        self._register(10101, 10)
        self._register(20202, 10)
        self._register(30303, 11)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def _login(self, telegram_id: int) -> str:
        response = self.client.post(
            "/api/v1/auth/telegram",
            json={"init_data": make_init_data(telegram_id)},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["access_token"]

    def _headers(self, telegram_id: int) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[telegram_id]}"}

    async def _seed_school_data(self, database_path: Path) -> None:
        db = Database(database_path)
        await db.connect()
        try:
            await db.execute(
                "INSERT INTO schools (id, name, city, source) VALUES (1, 'Школа №12', 'Казань', 'manual')"
            )
            await db.execute(
                """INSERT INTO academic_years
                   (id, school_id, name, starts_on, ends_on, is_current)
                   VALUES (1, 1, '2026/2027', '2026-09-01', '2027-05-31', 1)"""
            )
            await db.execute(
                """INSERT INTO classes (id, school_id, academic_year_id, name, grade, letter)
                   VALUES (10, 1, 1, '9А', 9, 'А'), (11, 1, 1, '9Б', 9, 'Б')"""
            )
            await db.execute(
                """INSERT INTO subjects (id, school_id, name, source)
                   VALUES (1, 1, 'Математика', 'manual'), (2, 1, 'Физика', 'manual')"""
            )
            await db.execute(
                """INSERT INTO class_timetable_lessons
                   (id, class_id, academic_year_id, weekday, lesson_number, subject_id,
                    starts_at, ends_at, room, valid_from, source)
                   VALUES (1, 10, 1, 3, 1, 1, '08:30', '09:15', '12', '2026-09-01', 'manual'),
                          (2, 11, 1, 3, 1, 2, '08:30', '09:15', '14', '2026-09-01', 'manual')"""
            )
            await db.execute(
                """INSERT INTO homework
                   (id, class_id, academic_year_id, subject_id, assigned_date, due_date, description, source)
                   VALUES (1, 10, 1, 1, '2026-12-17', '2026-12-19', 'Решить упражнения 1–5', 'manual'),
                          (2, 11, 1, 2, '2026-12-17', '2026-12-19', 'Подготовить формулы', 'manual')"""
            )
            for telegram_id in (10101, 20202, 30303):
                await db.execute(
                    """INSERT INTO users
                       (telegram_id, name, city, latitude, longitude, timezone)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (telegram_id, f"Student {telegram_id}", "Казань", 55.79, 49.12, "Europe/Moscow"),
                )
            await db.execute(
                """INSERT INTO grades
                   (id, telegram_id, subject_id, value, grade_date, assessment_type, source)
                   VALUES (1, 10101, 1, '5', '2026-12-17', 'Контрольная', 'manual'),
                          (2, 20202, 2, '4', '2026-12-17', 'Самостоятельная', 'manual')"""
            )
        finally:
            await db.close()

    @staticmethod
    def _run(coro):
        import asyncio
        return asyncio.run(coro)

    def _register(self, telegram_id: int, class_id: int) -> None:
        response = self.client.post(
            "/api/v1/registration",
            headers=self._headers(telegram_id),
            json={"school_id": 1, "class_id": class_id, "academic_year_id": 1},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["registered"])

    def test_registration_schedule_and_class_homework(self):
        first_status = self.client.get(
            "/api/v1/registration/status", headers=self._headers(10101)
        )
        self.assertTrue(first_status.json()["registered"])
        self.assertEqual(first_status.json()["profile"]["class_name"], "9А")

        first_schedule = self.client.get(
            "/api/v1/schedule", params={"date": "2026-12-17"}, headers=self._headers(10101)
        )
        same_class_schedule = self.client.get(
            "/api/v1/schedule", params={"date": "2026-12-17"}, headers=self._headers(20202)
        )
        other_class_schedule = self.client.get(
            "/api/v1/schedule", params={"date": "2026-12-17"}, headers=self._headers(30303)
        )
        self.assertEqual(first_schedule.status_code, 200, first_schedule.text)
        self.assertEqual(first_schedule.json()["lessons"][0]["subject"], "Математика")
        self.assertEqual(same_class_schedule.json()["lessons"][0]["id"], first_schedule.json()["lessons"][0]["id"])
        self.assertEqual(other_class_schedule.json()["lessons"][0]["subject"], "Физика")

        homework_a = self.client.get("/api/v1/homework", headers=self._headers(10101))
        homework_b = self.client.get("/api/v1/homework", headers=self._headers(20202))
        homework_other_class = self.client.get("/api/v1/homework", headers=self._headers(30303))
        self.assertEqual([x["id"] for x in homework_a.json()["items"]], [1])
        self.assertEqual([x["id"] for x in homework_b.json()["items"]], [1])
        self.assertEqual([x["id"] for x in homework_other_class.json()["items"]], [2])

    def test_homework_status_is_personal_and_grades_are_private(self):
        completed = self.client.patch(
            "/api/v1/homework/1/status",
            headers=self._headers(10101),
            json={"status": "completed"},
        )
        self.assertEqual(completed.status_code, 200, completed.text)
        self.assertEqual(completed.json()["status"], "completed")

        another_student = self.client.get(
            "/api/v1/homework/1", headers=self._headers(20202)
        )
        self.assertEqual(another_student.status_code, 200)
        self.assertEqual(another_student.json()["status"], "pending")

        grades_a = self.client.get("/api/v1/grades", headers=self._headers(10101))
        grades_b = self.client.get("/api/v1/grades", headers=self._headers(20202))
        grades_c = self.client.get("/api/v1/grades", headers=self._headers(30303))
        self.assertEqual([x["value"] for x in grades_a.json()["items"]], ["5"])
        self.assertEqual([x["value"] for x in grades_b.json()["items"]], ["4"])
        self.assertEqual(grades_c.json()["items"], [])

        чужая_оценка = self.client.get("/api/v1/grades/1", headers=self._headers(20202))
        self.assertEqual(чужая_оценка.status_code, 404)

    def test_assessments_are_admin_published_and_class_scoped(self):
        forbidden = self.client.post(
            "/api/v1/assessments",
            headers=self._headers(20202),
            json={
                "class_id": 10,
                "academic_year_id": 1,
                "subject_id": 1,
                "assessment_type": "Контрольная",
                "title": "Квадратные уравнения",
                "scheduled_date": "2026-12-29",
            },
        )
        self.assertEqual(forbidden.status_code, 403)

        invalid_date = self.client.post(
            "/api/v1/assessments",
            headers=self._headers(10101),
            json={
                "class_id": 10,
                "academic_year_id": 1,
                "subject_id": 1,
                "assessment_type": "Контрольная",
                "title": "Неверная дата",
                "scheduled_date": "2026-02-31",
            },
        )
        self.assertEqual(invalid_date.status_code, 422)

        created = self.client.post(
            "/api/v1/assessments",
            headers=self._headers(10101),
            json={
                "class_id": 10,
                "academic_year_id": 1,
                "subject_id": 1,
                "assessment_type": "Зачёт по карте",
                "title": "Квадратные уравнения",
                "description": "Повторить тему",
                "scheduled_date": "2026-12-29",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json()["subject"], "Математика")

        class_a = self.client.get("/api/v1/assessments", headers=self._headers(10101))
        class_b = self.client.get("/api/v1/assessments", headers=self._headers(30303))
        self.assertEqual(class_a.status_code, 200)
        self.assertEqual([item["assessment_type"] for item in class_a.json()], ["Зачёт по карте"])
        self.assertEqual(class_b.json(), [])

        feed_a = self.client.get("/api/v1/school/updates", headers=self._headers(10101))
        feed_b = self.client.get("/api/v1/school/updates", headers=self._headers(30303))
        self.assertIn("assessment_added", [item["event_type"] for item in feed_a.json()["items"]])
        self.assertNotIn("assessment_added", [item["event_type"] for item in feed_b.json()["items"]])

    def test_school_endpoints_require_authentication(self):
        response = self.client.get("/api/v1/schools")
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
