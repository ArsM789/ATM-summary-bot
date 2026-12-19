from __future__ import annotations

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

import _shims  # noqa: F401

from database.database import Database
from database.demo_seed import seed_demo_school
from database.school_repository import SchoolDataRepository
from services.registration_service import RegistrationService
from services.school_services import GradeService, HomeworkService, ScheduleService
from bot.handlers.school_data import (
    format_grades, format_homework, format_profile, format_schedule, format_school_week,
)


class DemoSeedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp_dir.name) / "demo.db")
        await self.db.connect()
        self.telegram_id = 76543210

    async def asyncTearDown(self):
        await self.db.close()
        self.temp_dir.cleanup()

    async def _counts(self):
        rows = await self.db.fetchall(
            """
            SELECT 'school' AS kind, COUNT(*) AS count FROM schools
                WHERE source = 'demo' AND external_id = 'deylo-demo-school-12'
            UNION ALL
            SELECT 'schedule', COUNT(*) FROM class_timetable_lessons WHERE source = 'demo'
            UNION ALL
            SELECT 'homework', COUNT(*) FROM homework WHERE source = 'demo'
            UNION ALL
            SELECT 'grades', COUNT(*) FROM grades
                WHERE source = 'demo' AND telegram_id = ?
            """,
            (self.telegram_id,),
        )
        return {row["kind"]: row["count"] for row in rows}

    async def test_seed_creates_complete_profile_and_school_data(self):
        result = await seed_demo_school(self.db, self.telegram_id)
        repository = SchoolDataRepository(self.db)
        profile = await RegistrationService(repository).get_profile(self.telegram_id)
        self.assertIsNotNone(profile)
        self.assertEqual(profile.school_name, "DEMO — Школа № 12")
        self.assertEqual(profile.class_name, "9Д")

        monday = date.today() + timedelta(days=(7 - date.today().weekday()) % 7)
        if monday.weekday() != 0:
            monday += timedelta(days=(7 - monday.weekday()) % 7)
        lessons = await ScheduleService(repository).get_day(self.telegram_id, monday)
        homework = await HomeworkService(repository).list_for_student(self.telegram_id)
        grades = await GradeService(repository).list_for_student(self.telegram_id)

        self.assertEqual(len(lessons), 4)
        self.assertEqual(len(homework), 5)
        self.assertEqual(len(grades), 3)
        self.assertEqual(result["timetable_lessons"], 20)
        self.assertIn("9Д", format_profile(profile))
        self.assertIn(lessons[0].subject, format_schedule(monday, lessons))
        week_start = date.today() - timedelta(days=date.today().weekday())
        week = await ScheduleService(repository).get_week(self.telegram_id, week_start)
        weekly_text = format_school_week(week)
        self.assertIn("Понедельник", weekly_text)
        self.assertIn("Пятница", weekly_text)
        self.assertEqual(weekly_text.count("Математика"), 4)
        self.assertIn(homework[0].description, format_homework(homework))
        self.assertIn(grades[0].value, format_grades(grades))
        self.assertEqual(result["status"], "success")

    async def test_repeated_seed_is_idempotent_and_preserves_personal_homework_status(self):
        await self.db.execute(
            """
            INSERT INTO users (telegram_id, name, city, latitude, longitude, timezone)
            VALUES (?, 'Existing name', 'Казань', 55.79, 49.12, 'Europe/Moscow')
            """,
            (self.telegram_id,),
        )
        await seed_demo_school(self.db, self.telegram_id)
        first_counts = await self._counts()

        item = await self.db.fetchone("SELECT id FROM homework WHERE source = 'demo' LIMIT 1")
        await HomeworkService(SchoolDataRepository(self.db)).set_status(
            self.telegram_id, int(item["id"]), "completed"
        )

        await seed_demo_school(self.db, self.telegram_id)
        second_counts = await self._counts()
        self.assertEqual(first_counts, second_counts)
        self.assertEqual(second_counts, {"school": 1, "schedule": 20, "homework": 5, "grades": 3})

        user = await self.db.fetchone("SELECT name FROM users WHERE telegram_id = ?", (self.telegram_id,))
        self.assertEqual(user["name"], "Existing name")
        personal_status = await self.db.fetchone(
            "SELECT status FROM user_homework_status WHERE homework_id = ? AND telegram_id = ?",
            (item["id"], self.telegram_id),
        )
        self.assertEqual(personal_status["status"], "completed")

        statuses = await self.db.fetchall(
            "SELECT entity_type, status FROM data_sync_status WHERE provider = 'demo' AND entity_key = ?",
            (f"user:{self.telegram_id}",),
        )
        self.assertEqual({row["entity_type"] for row in statuses}, {"profile", "schedule", "homework", "grades"})
        self.assertTrue(all(row["status"] == "success" for row in statuses))

    async def test_invalid_telegram_id_is_rejected(self):
        with self.assertRaises(ValueError):
            await seed_demo_school(self.db, 0)


if __name__ == "__main__":
    unittest.main()
