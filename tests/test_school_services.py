from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

import _shims  # noqa: F401

from database.database import Database
from database.school_repository import SchoolDataRepository, SchoolSelectionError
from services.registration_service import RegistrationService
from services.school_services import GradeService, HomeworkService, ScheduleService


class SchoolDataServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp_dir.name) / "school.db")
        await self.db.connect()
        for telegram_id in (101, 202, 303):
            await self.db.execute(
                """INSERT INTO users
                   (telegram_id, name, city, latitude, longitude, timezone)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (telegram_id, f"User {telegram_id}", "Kazan", 55.79, 49.12, "Europe/Moscow"),
            )
        await self.db.execute(
            "INSERT INTO schools (id, name, city, source) VALUES (1, 'School 12', 'Kazan', 'manual')"
        )
        await self.db.execute(
            """INSERT INTO academic_years (id, school_id, name, starts_on, ends_on, is_current)
               VALUES (1, 1, '2026/2027', '2026-09-01', '2027-05-31', 1)"""
        )
        await self.db.execute(
            """INSERT INTO classes (id, school_id, academic_year_id, name, grade, letter)
               VALUES (10, 1, 1, '9А', 9, 'А'), (11, 1, 1, '9Б', 9, 'Б')"""
        )
        await self.db.execute(
            """INSERT INTO subjects (id, school_id, name, source)
               VALUES (1, 1, 'Математика', 'manual'), (2, 1, 'Физика', 'manual')"""
        )
        await self.db.execute(
            """INSERT INTO class_timetable_lessons
               (id, class_id, academic_year_id, weekday, lesson_number, subject_id,
                starts_at, ends_at, room, valid_from, source)
               VALUES (1, 10, 1, 3, 1, 1, '08:30', '09:15', '12', '2026-09-01', 'manual'),
                      (2, 11, 1, 3, 1, 2, '08:30', '09:15', '14', '2026-09-01', 'manual')"""
        )
        await self.db.execute(
            """INSERT INTO homework
               (id, class_id, academic_year_id, subject_id, assigned_date, due_date, description, source)
               VALUES (1, 10, 1, 1, '2026-12-17', '2026-12-19', 'Решить упражнения 1–5', 'manual'),
                      (2, 11, 1, 2, '2026-12-17', '2026-12-19', 'Подготовить формулы', 'manual')"""
        )
        await self.db.execute(
            """INSERT INTO grades
               (id, telegram_id, subject_id, value, grade_date, assessment_type, source)
               VALUES (1, 101, 1, '5', '2026-12-17', 'Контрольная', 'manual'),
                      (2, 202, 2, '4', '2026-12-17', 'Самостоятельная', 'manual')"""
        )
        self.repo = SchoolDataRepository(self.db)
        self.registration = RegistrationService(self.repo)
        self.schedule = ScheduleService(self.repo)
        self.homework = HomeworkService(self.repo)
        self.grades = GradeService(self.repo)
        for user_id in (101, 202):
            await self.registration.register(user_id, school_id=1, class_id=10, academic_year_id=1)
        await self.registration.register(303, school_id=1, class_id=11, academic_year_id=1)

    async def asyncTearDown(self):
        await self.db.close()
        self.temp_dir.cleanup()

    async def test_registration_rejects_mismatched_school_or_year(self):
        with self.assertRaises(SchoolSelectionError):
            await self.registration.register(101, school_id=999, class_id=10, academic_year_id=1)
        with self.assertRaises(SchoolSelectionError):
            await self.registration.register(101, school_id=1, class_id=10, academic_year_id=999)

    async def test_schedule_is_shared_by_class_not_copied_per_student(self):
        first = await self.schedule.get_day(101, date(2026, 12, 17))
        second = await self.schedule.get_day(202, date(2026, 12, 17))
        other_class = await self.schedule.get_day(303, date(2026, 12, 17))
        self.assertEqual(first[0].subject, "Математика")
        self.assertEqual(second[0].id, first[0].id)
        self.assertEqual(other_class[0].subject, "Физика")

    async def test_homework_is_class_wide_but_completion_is_personal(self):
        first = await self.homework.list_for_student(101)
        other_same_class = await self.homework.list_for_student(202)
        other_class = await self.homework.list_for_student(303)
        self.assertEqual([x.id for x in first], [1])
        self.assertEqual([x.id for x in other_same_class], [1])
        self.assertEqual([x.id for x in other_class], [2])

        await self.homework.set_status(101, 1, "completed")
        first_after = await self.homework.get_for_student(101, 1)
        second_after = await self.homework.get_for_student(202, 1)
        self.assertEqual(first_after.status, "completed")
        self.assertEqual(second_after.status, "pending")

    async def test_grades_are_visible_only_to_their_owner(self):
        self.assertEqual([g.value for g in await self.grades.list_for_student(101)], ["5"])
        self.assertEqual([g.value for g in await self.grades.list_for_student(202)], ["4"])
        self.assertEqual(await self.grades.list_for_student(303), [])
        self.assertIsNone(await self.grades.get_for_student(202, 1))

    async def test_school_schedule_requires_student_profile(self):
        await self.db.execute(
            """INSERT INTO users
               (telegram_id, name, city, latitude, longitude, timezone)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (404, "User 404", "Kazan", 55.79, 49.12, "Europe/Moscow"),
        )
        with self.assertRaises(Exception):
            await self.schedule.get_day(404, date(2026, 12, 17))


if __name__ == "__main__":
    unittest.main()
