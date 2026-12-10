"""Тесты удаления вопроса после подтверждённого ответа на check-in."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from bot.handlers.task_checkin import _answer_no


class FakeCheckins:
    async def mark_answered(self, user_id, checkin_id, response):
        return True


class CheckinPromptRetirementTests(unittest.IsolatedAsyncioTestCase):
    async def test_text_answer_retires_original_question(self):
        bot = object()
        message = SimpleNamespace(bot=bot, chat=SimpleNamespace(id=42))
        with patch("bot.handlers.task_checkin.ui.show", new=AsyncMock()) as show, patch(
            "bot.handlers.task_checkin.ui.retire", new=AsyncMock()
        ) as retire:
            result = await _answer_no(
                42, 7, FakeCheckins(), message=message, prompt_message_id=1234
            )
        self.assertTrue(result)
        show.assert_awaited_once()
        retire.assert_awaited_once_with(bot, 42, 1234)

    async def test_dialog_answer_keeps_updated_confirmation_screen(self):
        bot = object()
        message = SimpleNamespace(bot=bot, chat=SimpleNamespace(id=42))
        with patch("bot.handlers.task_checkin.ui.show", new=AsyncMock()), patch(
            "bot.handlers.task_checkin.ui.retire", new=AsyncMock()
        ) as retire:
            result = await _answer_no(
                42, 7, FakeCheckins(), message=message, dialog=True, prompt_message_id=1234
            )
        self.assertTrue(result)
        retire.assert_not_awaited()

    async def test_button_answer_retires_button_message(self):
        bot = object()
        callback_message = SimpleNamespace(chat=SimpleNamespace(id=42), message_id=5678)
        callback = SimpleNamespace(
            bot=bot, message=callback_message, answer=AsyncMock()
        )
        with patch("bot.handlers.task_checkin.ui.retire", new=AsyncMock()) as retire:
            result = await _answer_no(42, 7, FakeCheckins(), callback=callback)
        self.assertTrue(result)
        callback.answer.assert_awaited_once()
        retire.assert_awaited_once_with(bot, 42, 5678)


if __name__ == "__main__":
    unittest.main()
