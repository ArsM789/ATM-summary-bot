"""Тесты разделения обычного чата и диалоговых экранов bot/ui.py."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

import _shims  # noqa: F401

from aiogram.exceptions import TelegramBadRequest
from bot.ui import UI


class FakeBot:
    def __init__(self):
        self.calls: list[tuple] = []
        self.fail: dict[str, Exception] = {}
        self._next_id = 1000

    def _maybe_fail(self, name):
        exc = self.fail.get(name)
        if exc:
            raise exc

    async def edit_message_text(self, text, chat_id, message_id, reply_markup=None):
        self.calls.append(("edit", chat_id, message_id, text, reply_markup))
        self._maybe_fail("edit")

    async def send_message(self, chat_id, text, reply_markup=None):
        self._next_id += 1
        self.calls.append(("send", chat_id, text, reply_markup))
        self._maybe_fail("send")
        return SimpleNamespace(message_id=self._next_id)

    async def delete_message(self, chat_id, message_id):
        self.calls.append(("delete", chat_id, message_id))
        self._maybe_fail("delete")

    async def edit_message_reply_markup(self, chat_id, message_id, reply_markup=None):
        self.calls.append(("strip", chat_id, message_id, reply_markup))
        self._maybe_fail("strip")

    async def set_message_reaction(self, chat_id, message_id, reaction):
        self.calls.append(("react", chat_id, message_id, reaction))
        self._maybe_fail("react")

    def kinds(self):
        return [call[0] for call in self.calls]


def bad(text):
    return TelegramBadRequest(method=None, message=text)


def msg(bot, uid=1, mid=50, chat=None):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=uid),
        chat=SimpleNamespace(id=chat or uid),
        message_id=mid,
        bot=bot,
    )


def cb(bot, uid=1, mid=60, data="x"):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=uid),
        data=data,
        bot=bot,
        message=SimpleNamespace(chat=SimpleNamespace(id=uid), message_id=mid),
    )


class ScreenTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot, self.ui = FakeBot(), UI()

    async def test_button_press_edits_the_message_with_keyboard(self):
        mid = await self.ui.show(cb(self.bot, mid=60), "Новый экран", "KB", dialog=True)
        self.assertEqual(mid, 60)
        self.assertEqual(self.bot.calls, [("edit", 1, 60, "Новый экран", "KB")])
        self.assertEqual(self.ui.anchor_of(1), 60)

    async def test_button_press_when_text_unchanged_is_silent(self):
        self.bot.fail["edit"] = bad("Bad Request: message is not modified")
        await self.ui.show(cb(self.bot, mid=60), "То же", None, dialog=True)
        self.assertEqual(self.bot.kinds(), ["edit"])
        self.assertEqual(self.ui.anchor_of(1), 60)

    async def test_unchanged_summary_callback_keeps_append_mode(self):
        self.bot.fail["edit"] = bad("Bad Request: message is not modified")
        await self.ui.show(cb(self.bot, mid=60), "Сводка", "KB", dialog=False)
        await self.ui.show(msg(self.bot, mid=77), "Следующий обычный ответ", fresh=True)
        self.assertEqual(self.bot.kinds(), ["edit", "send"])
        self.assertEqual(self.bot.calls[-1][0], "send")

    async def test_explicit_append_callback_preserves_source_screen(self):
        self.ui.remember(1, 60, dialog=True)
        mid = await self.ui.show(cb(self.bot, mid=60), "Новая сводка", "summary-kb",
                                 dialog=False, append_callback=True)
        self.assertNotEqual(mid, 60)
        self.assertEqual(self.bot.kinds(), ["strip", "send"])
        self.assertEqual(self.ui.anchor_of(1), mid)

    async def test_navigation_from_ordinary_message_appends_and_strips_old_keyboard(self):
        old = await self.ui.show(msg(self.bot, mid=77), "Погода", "weather-kb")
        new = await self.ui.show(cb(self.bot, mid=old), "Раздел", "section-kb")
        self.assertNotEqual(old, new)
        self.assertEqual(self.bot.kinds(), ["send", "strip", "send"])
        self.assertEqual(self.ui.anchor_of(1), new)

    async def test_navigation_from_active_dialog_edits_in_place(self):
        old = await self.ui.show(msg(self.bot, mid=77), "Форма", "form-kb", fresh=True, dialog=True)
        new = await self.ui.show(cb(self.bot, mid=old), "Следующий экран", "next-kb")
        self.assertEqual(old, new)
        self.assertEqual(self.bot.kinds(), ["send", "edit"])

    async def test_button_on_deleted_message_falls_back_to_new_message(self):
        self.bot.fail["edit"] = bad("Bad Request: message to edit not found")
        mid = await self.ui.show(cb(self.bot, mid=60), "Экран", "KB", dialog=True)
        self.assertEqual(self.bot.kinds(), ["edit", "send"])
        self.assertEqual(self.ui.anchor_of(1), mid)
        self.assertNotEqual(mid, 60)

    async def test_ordinary_message_is_preserved_and_bot_appends_reply(self):
        mid = await self.ui.show(msg(self.bot, mid=77), "Погода", "KB")
        self.assertEqual(self.bot.calls, [("send", 1, "Погода", "KB")])
        self.assertEqual(self.ui.anchor_of(1), mid)

    async def test_consecutive_ordinary_messages_never_edit_previous_reply(self):
        first = await self.ui.show(msg(self.bot, mid=77), "Ответ 1")
        second = await self.ui.show(msg(self.bot, mid=78), "Ответ 2")
        self.assertNotEqual(first, second)
        self.assertEqual(self.bot.kinds(), ["send", "send"])
        self.assertEqual(self.ui.anchor_of(1), second)

    async def test_dialog_input_is_deleted_and_anchor_is_edited(self):
        self.ui.remember(1, 60)
        mid = await self.ui.show(msg(self.bot, mid=77), "Шаг 2", "KB", dialog=True)
        self.assertEqual(mid, 60)
        self.assertEqual(
            self.bot.calls,
            [("delete", 1, 77), ("edit", 1, 60, "Шаг 2", "KB")],
        )

    async def test_first_dialog_prompt_preserves_triggering_user_message(self):
        self.ui.remember(1, 60)
        mid = await self.ui.show(msg(self.bot, mid=77), "Уточни время", "KB", fresh=True, dialog=True)
        self.assertEqual(self.bot.kinds(), ["delete", "send"])
        self.assertEqual(self.bot.calls[0], ("delete", 1, 60))
        self.assertEqual(self.bot.calls[1], ("send", 1, "Уточни время", "KB"))
        self.assertEqual(self.ui.anchor_of(1), mid)

    async def test_dialog_without_anchor_deletes_input_then_sends_screen(self):
        mid = await self.ui.show(msg(self.bot, mid=77), "Шаг", dialog=True)
        self.assertEqual(self.bot.kinds(), ["delete", "send"])
        self.assertEqual(self.ui.anchor_of(1), mid)

    async def test_lost_dialog_anchor_is_replaced(self):
        self.ui.remember(1, 60)
        self.bot.fail["edit"] = bad("Bad Request: message to edit not found")
        mid = await self.ui.show(msg(self.bot, mid=77), "Шаг", dialog=True)
        self.assertEqual(self.bot.kinds(), ["delete", "edit", "send"])
        self.assertEqual(self.ui.anchor_of(1), mid)

    async def test_fresh_ordinary_reply_does_not_retire_previous_ordinary_message(self):
        self.ui.remember(1, 60, dialog=False)
        mid = await self.ui.show(msg(self.bot, mid=77), "Новая сводка", fresh=True)
        self.assertEqual(self.bot.kinds(), ["send"])
        self.assertEqual(self.ui.anchor_of(1), mid)

    async def test_fresh_ordinary_reply_closes_only_previous_dialog_screen(self):
        self.ui.remember(1, 60, dialog=True)
        mid = await self.ui.show(msg(self.bot, mid=77), "Новая сводка", fresh=True)
        self.assertEqual(self.bot.kinds(), ["delete", "send"])
        self.assertEqual(self.ui.anchor_of(1), mid)

    async def test_new_dialog_does_not_delete_previous_ordinary_reply(self):
        old = await self.ui.show(msg(self.bot, mid=70), "Предыдущий обычный ответ")
        mid = await self.ui.show(msg(self.bot, mid=71), "Новый диалог", fresh=True, dialog=True)
        self.assertNotEqual(old, mid)
        self.assertEqual(self.bot.kinds(), ["send", "send"])
        self.assertEqual(self.ui.anchor_of(1), mid)

    async def test_old_dialog_keyboard_is_stripped_if_it_cannot_be_deleted(self):
        self.ui.remember(1, 60)
        self.bot.fail["delete"] = bad("Bad Request: message can't be deleted")
        await self.ui.show(msg(self.bot, mid=77), "Новый диалог", fresh=True, dialog=True)
        self.assertIn(("strip", 1, 60, None), self.bot.calls)
        self.assertEqual(self.bot.kinds()[-1], "send")

    async def test_failure_to_delete_dialog_input_is_harmless(self):
        self.bot.fail["delete"] = bad("Bad Request: message can't be deleted")
        mid = await self.ui.show(msg(self.bot, mid=77), "Экран", dialog=True)
        self.assertIsNotNone(mid)
        self.assertEqual(self.bot.kinds(), ["delete", "send"])

    async def test_users_do_not_share_anchors(self):
        await self.ui.show(cb(self.bot, uid=1, mid=60), "A", dialog=True)
        await self.ui.show(cb(self.bot, uid=2, mid=70), "B", dialog=True)
        self.assertEqual((self.ui.anchor_of(1), self.ui.anchor_of(2)), (60, 70))
        self.ui.forget(1)
        self.assertEqual((self.ui.anchor_of(1), self.ui.anchor_of(2)), (None, 70))
        await self.ui.show(msg(self.bot, uid=2, mid=71), "Обычный ответ")
        self.assertEqual(self.bot.kinds()[-1], "send")
        self.assertEqual(self.ui.anchor_of(2), 1001)

    async def test_reaction_is_set_without_affecting_message_flow(self):
        event = msg(self.bot, mid=77)
        self.assertTrue(await self.ui.react(event, "👍"))
        call = self.bot.calls[0]
        self.assertEqual(call[:3], ("react", 1, 77))
        self.assertEqual(call[3][0].emoji, "👍")

    async def test_reaction_api_failure_is_non_fatal(self):
        self.bot.fail["react"] = bad("Bad Request: reaction not allowed")
        self.assertFalse(await self.ui.react(msg(self.bot), "👍"))

    async def test_long_text_is_clipped(self):
        await self.ui.show(cb(self.bot), "я" * 6000, None, dialog=True)
        self.assertLessEqual(len(self.bot.calls[0][3]), 4096)

    async def test_strip_keyboard(self):
        await self.ui.strip_keyboard(cb(self.bot, mid=60))
        self.assertEqual(self.bot.calls, [("strip", 1, 60, None)])
        self.bot.fail["strip"] = bad("Bad Request: message is not modified")
        await self.ui.strip_keyboard(cb(self.bot, mid=61))


if __name__ == "__main__":
    unittest.main()
