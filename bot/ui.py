"""Управление сообщениями интерфейса Telegram.

Обычные ответы добавляются в историю чата. Диалоговые шаги (FSM) обновляют один экран:
ввод пользователя удаляется, а сообщение бота редактируется. Inline-кнопки всегда редактируют
сообщение, на котором нажали. Якоря хранятся в памяти процесса.
"""
from __future__ import annotations

import logging
from typing import Any

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import ReactionTypeEmoji

from utils.formatting import clip

logger = logging.getLogger(__name__)


def _is_callback(event: Any) -> bool:
    """CallbackQuery имеет .data и .message, у Message есть .chat."""
    return hasattr(event, "data") and not hasattr(event, "chat")


def _not_modified(exc: Exception) -> bool:
    return "message is not modified" in str(exc).lower()


class UI:
    def __init__(self) -> None:
        self._anchors: dict[int, int] = {}  # user_id -> id последнего управляемого сообщения бота
        self._anchor_dialog: dict[int, bool] = {}  # true, если якорь относится к FSM/inline-экрану

    # ----------------------------- якоря -----------------------------

    def anchor_of(self, user_id: int) -> int | None:
        return self._anchors.get(user_id)

    def remember(self, user_id: int, message_id: int, *, dialog: bool = True) -> None:
        self._anchors[user_id] = message_id
        self._anchor_dialog[user_id] = dialog

    def forget(self, user_id: int) -> None:
        self._anchors.pop(user_id, None)
        self._anchor_dialog.pop(user_id, None)

    # ----------------------------- безопасные операции -----------------------------

    @staticmethod
    async def delete(bot: Any, chat_id: int, message_id: int | None) -> bool:
        """Удаляет сообщение, если Telegram разрешает это."""
        if not message_id:
            return False
        try:
            await bot.delete_message(chat_id, message_id)
            return True
        except TelegramAPIError as exc:
            logger.debug("Не удалось удалить сообщение %s: %s", message_id, exc)
            return False

    async def retire(self, bot: Any, chat_id: int, message_id: int | None) -> None:
        """Убирает старый диалоговый экран; если удалить нельзя, снимает inline-кнопки."""
        if not message_id:
            return
        if await self.delete(bot, chat_id, message_id):
            return
        try:
            await bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id, reply_markup=None)
        except TelegramAPIError:
            pass

    async def react(self, event: Any, emoji: str) -> bool:
        """Ставит одну реакцию на сообщение пользователя. Ошибка реакции не ломает основной ответ."""
        if _is_callback(event) or not getattr(event, "message_id", None):
            return False
        setter = getattr(event.bot, "set_message_reaction", None)
        if setter is None:
            return False
        try:
            await setter(
                chat_id=event.chat.id,
                message_id=event.message_id,
                reaction=[ReactionTypeEmoji(emoji=emoji)],
            )
            return True
        except TelegramAPIError as exc:
            logger.debug("Не удалось поставить реакцию на сообщение %s: %s", event.message_id, exc)
            return False

    # ----------------------------- показ сообщения -----------------------------

    async def show(
        self,
        event: Any,
        text: str,
        kb: Any = None,
        *,
        fresh: bool = False,
        dialog: bool | None = None,
        append_callback: bool = False,
        append_callback_if_ordinary: bool = False,
    ) -> int | None:
        """Показывает ответ.

        Для Message dialog=False (по умолчанию) добавляет новое сообщение; dialog=True обновляет FSM-экран.
        Для CallbackQuery редактирует активный диалоговый экран; с обычного сообщения открывает новый экран, сохраняя исходный текст.
        fresh=True начинает новый верхнеуровневый ответ: закрывает только предыдущий диалоговый экран,
        но не удаляет обычные ответы и не удаляет сообщение, которым пользователь начал действие.
        """
        text = clip(text)
        if _is_callback(event):
            return await self._show_callback(
                event, text, kb,
                dialog=dialog,
                append=append_callback,
                append_if_ordinary=append_callback_if_ordinary,
            )
        return await self._show_message(event, text, kb, fresh=fresh, dialog=bool(dialog))

    async def _show_callback(
        self, event: Any, text: str, kb: Any, *, dialog: bool | None,
        append: bool = False, append_if_ordinary: bool = False,
    ) -> int | None:
        user_id = event.from_user.id
        message = getattr(event, "message", None)
        source_is_active_dialog = (
            message is not None
            and self._anchors.get(user_id) == message.message_id
            and self._anchor_dialog.get(user_id, False)
        )
        should_append = (
            append
            or (append_if_ordinary and not source_is_active_dialog)
            or (dialog is None and not source_is_active_dialog)
        )
        if should_append and message is not None:
            # При переходе с обычного сообщения сохраняем его текст, но отключаем старые кнопки.
            await self.strip_keyboard(event)
        if message is not None and not should_append:
            try:
                await event.bot.edit_message_text(
                    text, chat_id=message.chat.id, message_id=message.message_id, reply_markup=kb
                )
                self.remember(user_id, message.message_id, dialog=True if dialog is None else dialog)
                return message.message_id
            except TelegramBadRequest as exc:
                if _not_modified(exc):
                    self.remember(user_id, message.message_id, dialog=True if dialog is None else dialog)
                    return message.message_id
                logger.debug("edit_message_text не удался (%s) — присылаю новое сообщение", exc)
            except TelegramAPIError as exc:
                logger.debug("edit_message_text не удался (%s) — присылаю новое сообщение", exc)
        sent = await event.bot.send_message(user_id, text, reply_markup=kb)
        self.remember(user_id, sent.message_id, dialog=True if dialog is None else dialog)
        return sent.message_id

    async def _show_message(
        self, event: Any, text: str, kb: Any, *, fresh: bool, dialog: bool
    ) -> int | None:
        user_id, chat_id, bot = event.from_user.id, event.chat.id, event.bot

        if fresh:
            # Новый верхнеуровневый ответ закрывает только активный диалоговый экран.
            # Обычные ответы бота остаются в истории и никогда не редактируются/удаляются.
            old_anchor = self._anchors.get(user_id) if self._anchor_dialog.get(user_id, False) else None
            if old_anchor is not None:
                self.forget(user_id)
                await self.retire(bot, chat_id, old_anchor)

        if dialog and not fresh:
            # Удаляем только уточнение внутри уже идущего диалога, но не бытовые сообщения
            # и не исходную фразу, которой пользователь начал новый сценарий.
            await self.delete(bot, chat_id, getattr(event, "message_id", None))
            anchor = self._anchors.get(user_id)
            if anchor:
                try:
                    await bot.edit_message_text(text, chat_id=chat_id, message_id=anchor, reply_markup=kb)
                    self.remember(user_id, anchor, dialog=True)
                    return anchor
                except TelegramBadRequest as exc:
                    if _not_modified(exc):
                        self.remember(user_id, anchor, dialog=True)
                        return anchor
                    logger.debug("Якорь %s не отредактировать (%s) — присылаю новое сообщение", anchor, exc)
                except TelegramAPIError as exc:
                    logger.debug("Якорь %s не отредактировать (%s) — присылаю новое сообщение", anchor, exc)

        # Обычный ответ или резервный экран диалога: всегда новое сообщение.
        sent = await bot.send_message(chat_id, text, reply_markup=kb)
        self.remember(user_id, sent.message_id, dialog=dialog)
        return sent.message_id

    # ----------------------------- устаревшие кнопки -----------------------------

    async def strip_keyboard(self, event: Any) -> None:
        """Снимает inline-кнопки с сообщения, по которому нажали устаревшую кнопку."""
        message = getattr(event, "message", None)
        if message is None:
            return
        try:
            await event.bot.edit_message_reply_markup(
                chat_id=message.chat.id, message_id=message.message_id, reply_markup=None
            )
        except TelegramAPIError:
            pass


ui = UI()  # общий менеджер экранов процесса
