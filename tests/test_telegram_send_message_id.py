"""Проверка, что безопасная отправка возвращает ID Telegram-сообщения."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from services.telegram_send import SendStatus, send_message_safe


class FakeBot:
    async def send_message(self, chat_id, text, **kwargs):
        return SimpleNamespace(message_id=4321)


class SafeSendMessageIdTests(unittest.IsolatedAsyncioTestCase):
    async def test_send_result_contains_message_id(self):
        result = await send_message_safe(FakeBot(), 100, "Уточнение")
        self.assertIs(result.status, SendStatus.SENT)
        self.assertEqual(result.message_id, 4321)


if __name__ == "__main__":
    unittest.main()
