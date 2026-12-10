"""Тесты парсера ответов и политики проактивных уточнений."""
from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

from database.models import UserEvent
from bot.handlers.task_checkin import _localize_unambiguous
from services.task_checkin.parser import CheckinIntent, parse_checkin
from services.task_checkin.policy import checkin_candidate, format_checkin_question, matches_checkin_occurrence


class CheckinParserTests(unittest.TestCase):
    def assert_intent(self, expected, *phrases):
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertEqual(parse_checkin(phrase).intent, expected)

    def test_no_means_keep_event_unchanged(self):
        self.assert_intent(CheckinIntent.NO, "нет", "Неа", "не", "Нет, всё нормально",
                           "оставь как есть", "ничего не меняй", "всё по плану",
                           "без изменений", "не нужно менять", "не хочу ничего менять")

    def test_yes_means_ask_what_to_change(self):
        self.assert_intent(CheckinIntent.YES, "да", "ага", "угу", "да, хочу поменять",
                           "давай изменим", "хочу изменить", "планы поменялись",
                           "есть изменения", "нужно поменять")

    def test_explicit_reschedule(self):
        self.assert_intent(CheckinIntent.RESCHEDULE, "перенеси", "перенести на завтра",
                           "давай перенесём", "передвинь на 17:00", "на другое время")

    def test_explicit_cancel(self):
        self.assert_intent(CheckinIntent.CANCEL, "отмени", "отменить тренировку",
                           "не актуально", "это уже не нужно")

    def test_done(self):
        self.assert_intent(CheckinIntent.DONE, "уже сделал", "сделала", "готово",
                           "выполнил", "уже закончил")

    def test_ambiguous_is_not_guessed(self):
        self.assert_intent(CheckinIntent.UNCLEAR, "", "может быть", "посмотрим",
                           "не знаю", "наверное", "попробую", "как получится")

    def test_negated_action_is_not_misread(self):
        self.assert_intent(CheckinIntent.NO, "нет, не переноси")
        self.assert_intent(CheckinIntent.UNCLEAR, "не уверен, может перенести")


class CheckinTimezoneTests(unittest.TestCase):
    def test_normal_local_time_is_accepted(self):
        value = datetime(2026, 12, 10, 17, 30)
        localized = _localize_unambiguous(value, ZoneInfo("Europe/Berlin"))
        self.assertEqual(localized.strftime("%Y-%m-%d %H:%M"), "2026-12-10 17:30")

    def test_nonexistent_spring_time_is_rejected(self):
        value = datetime(2026, 3, 29, 2, 30)
        with self.assertRaises(ValueError):
            _localize_unambiguous(value, ZoneInfo("Europe/Berlin"))

    def test_ambiguous_autumn_time_is_rejected(self):
        value = datetime(2026, 10, 25, 2, 30)
        with self.assertRaises(ValueError):
            _localize_unambiguous(value, ZoneInfo("Europe/Berlin"))


class CheckinPolicyTests(unittest.TestCase):
    def setUp(self):
        self.event = UserEvent(
            id=7, user_id=42, title="Тренировка", recurrence="none", weekdays_mask=0,
            month_day=None, event_date="2026-12-10", start_time="16:00", duration_min=60,
            remind_before_min=15, timezone="Europe/Moscow", status="active", effective_from=0,
        )
        self.now = datetime(2026, 12, 10, 13, 5, tzinfo=ZoneInfo("Europe/Moscow")).timestamp()

    def test_candidate_inside_three_hour_window(self):
        candidate = checkin_candidate(self.event, self.now)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate.occurrence_key, "2026-12-10T16:00@Europe/Moscow")

    def test_outside_window_or_too_late(self):
        self.assertIsNone(checkin_candidate(self.event, datetime(2026, 12, 10, 12, 40,
                          tzinfo=ZoneInfo("Europe/Moscow")).timestamp()))
        self.assertIsNone(checkin_candidate(self.event, datetime(2026, 12, 10, 15, 30,
                          tzinfo=ZoneInfo("Europe/Moscow")).timestamp()))

    def test_recently_changed_event_is_not_prompted(self):
        changed = replace(self.event, effective_from=int(self.now) - 60)
        self.assertIsNone(checkin_candidate(changed, self.now))

    def test_inactive_and_recurring_events_are_skipped(self):
        self.assertIsNone(checkin_candidate(replace(self.event, status="disabled"), self.now))
        self.assertIsNone(checkin_candidate(replace(self.event, recurrence="weekly"), self.now))

    def test_question_contains_date_and_time(self):
        candidate = checkin_candidate(self.event, self.now)
        self.assertEqual(format_checkin_question(candidate),
                         "У тебя запланировано событие «Тренировка» на 10.12 в 16:00. Всё в силе?")

    def test_old_checkin_does_not_match_edited_event(self):
        candidate = checkin_candidate(self.event, self.now)
        self.assertIsNotNone(candidate)
        start_ts = int(candidate.start.timestamp())
        self.assertTrue(matches_checkin_occurrence(self.event, candidate.occurrence_key, start_ts))

        edited_date = replace(self.event, event_date="2026-12-11", effective_from=int(self.now) + 1)
        self.assertFalse(matches_checkin_occurrence(edited_date, candidate.occurrence_key, start_ts))

    def test_checkin_is_invalidated_by_any_later_event_edit(self):
        candidate = checkin_candidate(self.event, self.now)
        edited = replace(self.event, effective_from=candidate.checkin_ts + 1)
        self.assertFalse(matches_checkin_occurrence(
            edited, candidate.occurrence_key, int(candidate.start.timestamp())
        ))


if __name__ == "__main__":
    unittest.main()
