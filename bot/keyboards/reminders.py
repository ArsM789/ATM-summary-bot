"""Клавиатуры коротких уведомлений Deylo."""
from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from bot.keyboards.common import button, markup


def event_reminder_keyboard() -> InlineKeyboardMarkup:
    """Подтверждение получения или пропуск только текущего уведомления."""
    return markup([
        button("⏭ Пропустить", "er:skip"),
        button("👌 Понял", "er:ack"),
    ])
