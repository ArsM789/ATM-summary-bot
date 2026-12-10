"""Тесты морфологической нормализации русского языка и её интеграции с check-in."""
from __future__ import annotations

import unittest

from services.russian_text import lemmatize_words
from services.task_checkin.parser import CheckinIntent, parse_checkin


class RussianMorphologyTests(unittest.TestCase):
    def test_inflected_verbs_share_lemma(self):
        self.assertEqual(lemmatize_words("перенесу"), "перенести")
        self.assertEqual(lemmatize_words("передвинуть"), "передвинуть")
        self.assertEqual(lemmatize_words("сделала"), "сделать")

    def test_reschedule_infinitive_is_understood(self):
        self.assertEqual(parse_checkin("хочу перенести").intent, CheckinIntent.RESCHEDULE)
        self.assertEqual(parse_checkin("давай передвинуть").intent, CheckinIntent.RESCHEDULE)

    def test_done_inflected_form_is_understood(self):
        self.assertEqual(parse_checkin("я сделаю").intent, CheckinIntent.DONE)

    def test_uncertainty_is_not_converted_to_confirmation(self):
        self.assertEqual(parse_checkin("не уверен, может перенести").intent, CheckinIntent.UNCLEAR)


if __name__ == "__main__":
    unittest.main()
