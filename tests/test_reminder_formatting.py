"""Форматирование и кнопки персональных напоминаний."""
from __future__ import annotations

import unittest
from datetime import date, datetime
from zoneinfo import ZoneInfo

import _shims  # noqa: F401

from bot.keyboards.reminders import event_reminder_keyboard
from services.event_text import event_emoji, reminder_text

MSK = ZoneInfo("Europe/Moscow")


class ReminderFormattingTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 12, 28, 18, 30, tzinfo=MSK)
        self.end = datetime(2026, 12, 28, 19, 30, tzinfo=MSK)

    def test_personal_message_uses_natural_address_without_greeting(self):
        text = reminder_text("Арсений", "Тренировка", 60, self.start, self.end, date(2026, 12, 28))
        self.assertTrue(text.startswith("Арсений, через 1 час у тебя "))
        self.assertIn("<b>Тренировка</b> 💪", text)
        self.assertIn("🕓 18:30–19:30", text)
        self.assertNotIn("Привет", text)
        self.assertNotIn("Напоминание", text)
        self.assertEqual(text.count("18:30"), 1)

    def test_neutral_or_missing_name_does_not_insert_placeholder(self):
        for name in ("друг", "", "   ", None):
            with self.subTest(name=name):
                text = reminder_text(name, "Позвонить маме", 5, self.start, self.end, date(2026, 12, 28))
                self.assertFalse(text.startswith("друг"))
                self.assertFalse(text.startswith(","))
                self.assertIn("у тебя", text)

    def test_name_and_title_are_html_escaped(self):
        text = reminder_text("<b>Сеня</b>", "<i>Событие</i>", 5, self.start, self.end, date(2026, 12, 28))
        self.assertIn("&lt;b&gt;Сеня&lt;/b&gt;", text)
        self.assertIn("&lt;i&gt;Событие&lt;/i&gt;", text)
        self.assertNotIn("<b>Сеня</b>", text)

    def test_russian_plural_forms(self):
        cases = ((1, "1 минуту"), (2, "2 минуты"), (5, "5 минут"), (60, "1 час"), (120, "2 часа"))
        for minutes, expected in cases:
            with self.subTest(minutes=minutes):
                text = reminder_text("Рома", "Дело", minutes, self.start, self.end, date(2026, 12, 28))
                self.assertIn(f"через {expected}", text)

    def test_tomorrow_and_later_dates_are_not_expressed_as_hours(self):
        tomorrow = reminder_text("Андрей", "Встреча", 1440, self.start, self.end, date(2026, 12, 27))
        self.assertTrue(tomorrow.startswith("Андрей, завтра у тебя"))
        later = reminder_text("Андрей", "Встреча", 2880, self.start, self.end, date(2026, 12, 26))
        self.assertTrue(later.startswith("Андрей, 28 декабря у тебя"))

    def test_event_emoji_uses_meaningful_categories_and_word_boundaries(self):
        self.assertEqual(event_emoji("Тренировка в зале"), "💪")
        self.assertEqual(event_emoji("Домашка по физике"), "📚")
        self.assertEqual(event_emoji("Позвонить маме"), "📞")
        self.assertEqual(event_emoji("Уборка комнаты"), "🧹")
        self.assertEqual(event_emoji("Посмотреть фильм"), "🎬")
        self.assertEqual(event_emoji("Неизвестное дело"), "📌")
        self.assertEqual(event_emoji("Залог оформить"), "📌")

    def test_reminder_keyboard_has_two_clear_actions(self):
        keyboard = event_reminder_keyboard()
        buttons = [button for row in keyboard.inline_keyboard for button in row]
        self.assertEqual([button.text for button in buttons], ["⏭ Пропустить", "👌 Понял"])
        self.assertEqual([button.callback_data for button in buttons], ["er:skip", "er:ack"])


if __name__ == "__main__":
    unittest.main()
