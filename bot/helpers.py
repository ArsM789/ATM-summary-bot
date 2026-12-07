"""Мелкие помощники хендлеров для ответов через bot/ui.py."""
from __future__ import annotations

from typing import Any

from aiogram.types import CallbackQuery, Message

from bot.ui import ui
from utils.formatting import MAX_TEXT, clip  # noqa: F401  (реэкспорт для обратной совместимости)


async def reply(
    event: Message | CallbackQuery,
    text: str,
    *,
    reply_markup: Any = None,
    fresh: bool = False,
    dialog: bool | None = None,
    append_callback: bool = False,
    append_callback_if_ordinary: bool = False,
) -> None:
    """Обычный ответ добавляется в чат; dialog=True включает обновление одного FSM-экрана."""
    await ui.show(event, text, reply_markup, fresh=fresh, dialog=dialog,
                   append_callback=append_callback, append_callback_if_ordinary=append_callback_if_ordinary)


async def edit_or_reply(event: CallbackQuery | Message, text: str, *, reply_markup: Any = None) -> None:
    """Активный диалог редактируется; с обычного сообщения навигация открывает новый экран."""
    await ui.show(event, text, reply_markup)
