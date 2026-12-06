"""Тесты чистой логики проактивных уточнений."""
from __future__ import annotations

import unittest
from datetime import date

from database.models import UserEvent
from services.task_checkin.parser import CheckinIntent, parse_checkin
from services.task_checkin.policy import checkin_candidate


class CheckinParserTests(unittest.TestCase):
    def test_explicit_intents(self):
        cases = {
            "Да, всё по плану": CheckinIntent.CONFIRM,
            "Перенеси на попозже": CheckinIntent.RESCHEDULE,
            "Отмени встречу": CheckinIntent.CANCEL,
            "Уже сделал": CheckinIntent.DONE,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_checkin(text).intent, expected)

    def test_ambiguous_answers_are_not_guessed(self):
        for text in ("нет", "неа", "планы поменялись", "потом", ""):
            with self.subTest(text=text):
                self.assertEqual(parse_checkin(text).intent, CheckinIntent.UNCLEAR)


class CheckinPolicyTests(unittest.TestCase):
    def setUp(self):
        self.event = UserEvent(
            id=7, user_id=42, title="Английский", recurrence="none", weekdays_mask=0,
            month_day=None, event_date="2026-12-10", start_time="16:00", duration_min=60,
            remind_before_min=15, timezone="Europe/Moscow", status="active",
            effective_from=0,
        )

    def test_candidate_inside_three_hour_window(self):
        # 13:05 по Москве: пять минут после точки опроса для события в 16:00.
        now = date(2026, 12, 10)
        from datetime import datetime
        from zoneinfo import ZoneInfo
        ts = datetime(2026, 12, 10, 13, 5, tzinfo=ZoneInfo("Europe/Moscow")).timestamp()
        candidate = checkin_candidate(self.event, ts)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate.occurrence_key, "2026-12-10T16:00@Europe/Moscow")

    def test_outside_window_or_too_late(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Europe/Moscow")
        before = datetime(2026, 12, 10, 12, 40, tzinfo=tz).timestamp()
        late = datetime(2026, 12, 10, 15, 30, tzinfo=tz).timestamp()
        self.assertIsNone(checkin_candidate(self.event, before))
        self.assertIsNone(checkin_candidate(self.event, late))

    def test_recently_changed_event_is_not_prompted(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        ts = datetime(2026, 12, 10, 13, 5, tzinfo=ZoneInfo("Europe/Moscow")).timestamp()
        changed = UserEvent(**{**self.event.__dict__, "effective_from": int(ts) - 60})
        self.assertIsNone(checkin_candidate(changed, ts))


if __name__ == "__main__":
    unittest.main()
