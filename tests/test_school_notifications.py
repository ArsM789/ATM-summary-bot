from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import _shims  # noqa: F401

from config import Settings
from database.database import Database
from database.repositories import NotificationLogRepository, UserRepository
from database.school_repository import SchoolDataRepository
from services.registration_service import RegistrationService
from services.school_notifications import SchoolUpdateDispatcher
from services.telegram_send import SendResult, SendStatus


class SchoolNotificationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "school.db")
        await self.db.connect()
        settings = Settings(
            bot_token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi",
            bot_name="Deylo", default_city="Казань", default_latitude=55.79,
            default_longitude=49.12, default_timezone="Europe/Moscow",
            default_send_time="07:00", default_evening_time="18:00",
            admin_id=None, broadcast_rate=15.0, max_user_events=10,
            database_path=Path(self.temp.name) / "school.db",
            weather_cache_ttl=0, weather_timeout=5, weather_retries=0,
            log_level="INFO", custom_emoji={},
        )
        self.users = UserRepository(self.db, settings)
        self.log = NotificationLogRepository(self.db)
        await self.users.get_or_create(101, "Student")
        await self.db.execute(
            "INSERT INTO schools (id, name, city, source) VALUES (1, 'Школа № 12', 'Казань', 'manual')"
        )
        await self.db.execute(
            """INSERT INTO academic_years
               (id, school_id, name, starts_on, ends_on, is_current)
               VALUES (1, 1, '2026/2027', '2026-09-01', '2027-05-31', 1)"""
        )
        await self.db.execute(
            """INSERT INTO classes (id, school_id, academic_year_id, name, grade, letter)
               VALUES (10, 1, 1, '9А', 9, 'А')"""
        )
        await self.db.execute(
            "INSERT INTO subjects (id, school_id, name, source) VALUES (1, 1, 'Математика', 'manual')"
        )
        self.registration = RegistrationService(SchoolDataRepository(self.db))
        await self.registration.register(101, school_id=1, class_id=10, academic_year_id=1)

    async def asyncTearDown(self):
        await self.db.close()
        self.temp.cleanup()

    async def test_schedule_homework_and_assessment_events_are_delivered_once(self):
        await self.db.execute(
            """INSERT INTO class_timetable_lessons
               (class_id, academic_year_id, weekday, lesson_number, subject_id, starts_at, ends_at, source)
               VALUES (10, 1, 0, 1, 1, '08:30', '09:15', 'manual')"""
        )
        # Multiple timetable row writes in one import are debounced into one class alert.
        await self.db.execute(
            """INSERT INTO class_timetable_lessons
               (class_id, academic_year_id, weekday, lesson_number, subject_id, starts_at, ends_at, source)
               VALUES (10, 1, 0, 2, 1, '09:25', '10:10', 'manual')"""
        )
        await self.db.execute(
            """INSERT INTO homework
               (class_id, academic_year_id, subject_id, assigned_date, due_date, description, source)
               VALUES (10, 1, 1, '2026-12-26', '2026-12-28', 'Упражнения 1–5', 'manual')"""
        )
        await self.db.execute(
            """INSERT INTO class_assessments
               (class_id, academic_year_id, subject_id, assessment_type, title, scheduled_date, source)
               VALUES (10, 1, 1, 'Зачёт по карте', 'Тема: квадратные уравнения', '2026-12-29', 'manual')"""
        )

        sent = []

        async def fake_send(bot, chat_id, text, *, reply_markup=None):
            sent.append((chat_id, text, reply_markup))
            return SendResult(SendStatus.SENT)

        dispatcher = SchoolUpdateDispatcher(
            object(), self.db, self.users, self.log,
            app_url="https://example.test/deylo/", send=fake_send,
        )
        first = await dispatcher.run_once()
        second = await dispatcher.run_once()

        self.assertEqual(first["sent"], 3)
        self.assertEqual(sum(first.values()), 3)
        self.assertEqual(sum(second.values()), 0)
        self.assertEqual(len(sent), 3)
        messages = "\n".join(item[1] for item in sent)
        self.assertIn("Расписание изменилось", messages)
        self.assertIn("Новое домашнее задание", messages)
        self.assertIn("Упражнения 1–5", messages)
        self.assertIn("Зачёт по карте", messages)
        self.assertIn("2026-12-29", messages)
        schedule_message = next(item for item in sent if "Расписание изменилось" in item[1])
        self.assertEqual(
            schedule_message[2].inline_keyboard[0][0].web_app.url,
            "https://example.test/deylo/?screen=schedule",
        )
        homework_message = next(item for item in sent if "Новое домашнее задание" in item[1])
        self.assertIsNone(homework_message[2])

    async def test_one_failed_recipient_does_not_block_other_students_or_later_events(self):
        await self.users.get_or_create(202, "Second")
        await self.registration.register(202, school_id=1, class_id=10, academic_year_id=1)
        await self.db.execute(
            """INSERT INTO homework
               (class_id, academic_year_id, subject_id, assigned_date, description, source)
               VALUES (10, 1, 1, '2026-12-26', 'Первая задача', 'manual')"""
        )
        failed_once = {101}
        delivered = []

        async def fake_send(bot, chat_id, text, *, reply_markup=None):
            if chat_id in failed_once:
                failed_once.remove(chat_id)
                return SendResult(SendStatus.FAILED, "temporary")
            delivered.append((chat_id, text))
            return SendResult(SendStatus.SENT)

        dispatcher = SchoolUpdateDispatcher(object(), self.db, self.users, self.log, send=fake_send)
        first = await dispatcher.run_once()
        self.assertEqual(first["failed"], 1)
        self.assertEqual({uid for uid, _ in delivered}, {202})

        await self.db.execute("UPDATE notification_log SET updated_ts = 0 WHERE notification_type = 'school_update'")
        await self.db.execute(
            """INSERT INTO homework
               (class_id, academic_year_id, subject_id, assigned_date, description, source)
               VALUES (10, 1, 1, '2026-12-26', 'Вторая задача', 'manual')"""
        )
        second = await dispatcher.run_once()
        self.assertEqual(second["sent"], 1)
        self.assertEqual(second["retry_sent"], 1)
        self.assertIn((101, next(text for uid, text in delivered if uid == 101)), delivered)
        self.assertEqual(len([1 for uid, text in delivered if "Первая задача" in text and uid == 101]), 1)
        self.assertEqual(len([1 for uid, text in delivered if "Первая задача" in text and uid == 202]), 1)

    async def test_assessment_card_uses_specific_icon_and_escapes_content(self):
        event = {
            "event_type": "assessment_added",
            "subject": "Математика",
            "assessment_type": "Зачёт по карте",
            "title": "<script>не исполнять</script>",
            "description": None,
            "event_date": "2026-12-29",
        }
        text = SchoolUpdateDispatcher._format_event(event)
        self.assertIn("🗺️", text)
        self.assertIn("&lt;script&gt;", text)
        self.assertNotIn("<script>", text)

    async def test_demo_seed_records_do_not_create_student_alerts(self):
        await self.db.execute(
            """INSERT INTO homework
               (class_id, academic_year_id, subject_id, assigned_date, description, source)
               VALUES (10, 1, 1, '2026-12-26', 'Demo homework', 'demo')"""
        )
        events = await self.db.fetchall("SELECT * FROM school_change_events")
        self.assertEqual(events, [])


if __name__ == "__main__":
    unittest.main()
