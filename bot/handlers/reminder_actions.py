"""Обработка кнопок коротких напоминаний."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery

router = Router(name="reminder_actions")


@router.callback_query(F.data.in_({"er:skip", "er:ack"}))
async def handle_reminder_action(callback: CallbackQuery) -> None:
    """Закрывает кнопки текущего уведомления, не меняя само событие."""
    action = callback.data
    await callback.answer("Пропущено" if action == "er:skip" else "Хорошо")

    message = callback.message
    if message is None or not hasattr(message, "edit_reply_markup"):
        return

    try:
        await message.edit_reply_markup(reply_markup=None)
    except TelegramBadRequest as exc:
        # Повторный клик или уже удалённое сообщение не должны превращаться в ошибку бота.
        error = str(exc).casefold()
        if "message is not modified" not in error and "message to edit not found" not in error:
            raise
