"""Проверка сохранения ID сообщения уточнения для последующего удаления."""
from __future__ import annotations

from test_database import DbCase
from database.repositories import UserEventRepository
from services.task_checkin.repository import TaskCheckinRepository


class CheckinMessagePersistenceTests(DbCase):
    async def test_sent_checkin_persists_telegram_message_id(self):
        await self.users.get_or_create(42, "Тест", None)
        events = UserEventRepository(self.db)
        event = await events.create(
            42,
            {
                "title": "Тренировка",
                "recurrence": "none",
                "weekdays_mask": 0,
                "month_day": None,
                "event_date": "2027-01-15",
                "start_time": "17:00",
                "end_time": "18:00",
                "duration_min": 60,
                "remind_before_min": 15,
                "timezone": "Europe/Moscow",
            },
            max_active=10,
        )
        checkins = TaskCheckinRepository(self.db)
        record = await checkins.claim(
            user_id=42,
            event_id=event.id,
            occurrence_key="2027-01-15T17:00@Europe/Moscow",
            event_start_ts=1_800_000_000,
            now_ts=1_700_000_000,
        )
        self.assertIsNotNone(record)
        self.assertTrue(await checkins.mark_sent(record.id, 1_700_000_001, 987654))
        saved = await checkins.get(42, record.id)
        self.assertEqual(saved.message_id, 987654)


if __name__ == "__main__":
    import unittest
    unittest.main()
