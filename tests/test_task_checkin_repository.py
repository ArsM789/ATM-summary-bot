"""Интеграционные тесты жизненного цикла task check-in на реальной SQLite."""
from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path

import _shims  # noqa: F401

from database.database import Database
from database.repositories import UserEventRepository, UserRepository
from services.task_checkin.repository import PENDING_LEASE_SECONDS, TaskCheckinRepository
from test_database import make_settings


class TaskCheckinRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.settings = make_settings(Path(self._tmp.name))
        self.db = Database(self.settings.database_path)
        await self.db.connect()
        self.users = UserRepository(self.db, self.settings)
        await self.users.get_or_create(42, "Test", None)
        self.events = UserEventRepository(self.db)
        self.checkins = TaskCheckinRepository(self.db)
        self.event = await self.events.create(
            42,
            {
                "title": "Тренировка",
                "recurrence": "none",
                "weekdays_mask": 0,
                "month_day": None,
                "event_date": "2027-01-10",
                "start_time": "16:00",
                "end_time": "17:00",
                "duration_min": 60,
                "remind_before_min": 15,
                "timezone": "Europe/Moscow",
            },
            max_active=10,
        )

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def _claim(self, *, now: int, event_start: int = 2_000_000_000):
        return await self.checkins.claim(
            user_id=42,
            event_id=self.event.id,
            occurrence_key="2027-01-10T16:00@Europe/Moscow",
            event_start_ts=event_start,
            now_ts=now,
        )

    async def test_claim_is_idempotent_under_concurrent_calls(self) -> None:
        claims = await asyncio.gather(*(self._claim(now=1_900_000_000) for _ in range(8)))
        self.assertEqual(sum(claim is not None for claim in claims), 1)

    async def test_stale_pending_claim_is_closed_after_lease(self) -> None:
        claim = await self._claim(now=1_900_000_000)
        self.assertIsNotNone(claim)

        expired = await self.checkins.expire_stale_pending(
            now_ts=1_900_000_000 + PENDING_LEASE_SECONDS + 1
        )
        self.assertEqual(expired, 1)
        stored = await self.checkins.get(42, claim.id)
        self.assertEqual(stored.status, "expired")
        self.assertEqual(await self.checkins.users_with_open_checkins(
            now_ts=1_900_000_000 + PENDING_LEASE_SECONDS + 1
        ), set())

        # Уникальность occurrence_key остаётся: повторный проход не создаст второе сообщение.
        self.assertIsNone(await self._claim(now=1_900_000_000 + PENDING_LEASE_SECONDS + 2))

    async def test_sent_checkin_expires_at_event_start(self) -> None:
        start_ts = 2_000_000_000
        claim = await self._claim(now=1_900_000_000, event_start=start_ts)
        self.assertTrue(await self.checkins.mark_sent(claim.id, now_ts=1_900_000_001))
        self.assertEqual(await self.checkins.users_with_open_checkins(now_ts=start_ts - 1), {42})
        self.assertIsNotNone(await self.checkins.latest_sent(42, now_ts=start_ts - 1))
        self.assertIsNone(await self.checkins.latest_sent(42, now_ts=start_ts))

        self.assertEqual(await self.checkins.expire_due_sent(now_ts=start_ts), 1)
        stored = await self.checkins.get(42, claim.id)
        self.assertEqual(stored.status, "expired")
        self.assertFalse(await self.checkins.mark_answered(42, claim.id, "confirm", now_ts=start_ts))

    async def test_compare_and_set_rejects_edited_event_snapshot(self) -> None:
        original = self.event
        changed_fields = {
            "title": original.title,
            "recurrence": original.recurrence,
            "weekdays_mask": original.weekdays_mask,
            "month_day": original.month_day,
            "event_date": "2027-01-11",
            "start_time": "17:00",
            "end_time": "18:00",
            "duration_min": original.duration_min,
            "remind_before_min": original.remind_before_min,
            "timezone": original.timezone,
        }
        self.assertTrue(await self.events.update_from_checkin(
            42, original.id, changed_fields,
            expected_effective_from=original.effective_from,
            expected_event_date=original.event_date,
            expected_start_time=original.start_time,
            expected_timezone=original.timezone,
        ))

        # Старый snapshot не может изменить уже отредактированное событие.
        self.assertFalse(await self.events.set_status_from_checkin(
            42, original.id, "disabled",
            expected_effective_from=original.effective_from,
            expected_event_date=original.event_date,
            expected_start_time=original.start_time,
            expected_timezone=original.timezone,
        ))
        current = await self.events.get(42, original.id)
        self.assertEqual((current.event_date, current.start_time), ("2027-01-11", "17:00"))
        self.assertEqual(current.status, "active")

    async def test_current_snapshot_can_close_event_once(self) -> None:
        current = await self.events.get(42, self.event.id)
        changed = await self.events.set_status_from_checkin(
            42, current.id, "disabled",
            expected_effective_from=current.effective_from,
            expected_event_date=current.event_date,
            expected_start_time=current.start_time,
            expected_timezone=current.timezone,
        )
        self.assertTrue(changed)
        self.assertFalse(await self.events.set_status_from_checkin(
            42, current.id, "disabled",
            expected_effective_from=current.effective_from,
            expected_event_date=current.event_date,
            expected_start_time=current.start_time,
            expected_timezone=current.timezone,
        ))
        self.assertEqual((await self.events.get(42, current.id)).status, "disabled")


if __name__ == "__main__":
    unittest.main()
