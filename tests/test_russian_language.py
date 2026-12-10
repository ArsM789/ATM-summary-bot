"""Тесты морфологической нормализации русского языка и её интеграции с check-in."""
from __future__ import annotations

import unittest

from services.russian_text import lemmatize_words
from services.task_checkin.parser import CheckinIntent, parse_checkin
from services.intents import Intent, detect_intent


class RussianMorphologyTests(unittest.TestCase):
    def test_inflected_verbs_share_lemma(self):
        self.assertEqual(lemmatize_words("перенесу"), "перенести")
        self.assertEqual(lemmatize_words("передвинуть"), "передвинуть")
        self.assertEqual(lemmatize_words("сделала"), "сделать")

    def test_reschedule_infinitive_is_understood(self):
        self.assertEqual(parse_checkin("хочу перенести").intent, CheckinIntent.RESCHEDULE)
        self.assertEqual(parse_checkin("давай передвинуть").intent, CheckinIntent.RESCHEDULE)

    def test_past_tense_is_understood_but_future_is_not_marked_done(self):
        self.assertEqual(parse_checkin("я уже сделала").intent, CheckinIntent.DONE)
        self.assertEqual(parse_checkin("я сделаю").intent, CheckinIntent.UNCLEAR)

    def test_uncertainty_is_not_converted_to_confirmation(self):
        self.assertEqual(parse_checkin("не уверен, может перенести").intent, CheckinIntent.UNCLEAR)

    def test_main_intent_router_uses_inflected_russian_forms(self):
        self.assertEqual(detect_intent("покажи расписания"), Intent.LESSONS)
        self.assertEqual(detect_intent("добавь тренировку на завтра"), Intent.ADD_EVENT)
        self.assertEqual(detect_intent("какую одежду надеть при морозе"), Intent.WEATHER_AND_CLOTHING)


if __name__ == "__main__":
    unittest.main()
