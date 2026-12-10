"""Плановая отправка одного yes/no уточнения по разовым событиям."""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database.repositories import UserEventRepository, UserRepository
from services.task_checkin.policy import checkin_candidate, format_checkin_question
from services.task_checkin.repository import TaskCheckinRepository
from services.telegram_send import SendStatus, send_message_safe

logger = logging.getLogger(__name__)


class TaskCheckinDispatcher:
    def __init__(
        self, bot: Any, users: UserRepository, events: UserEventRepository,
        checkins: TaskCheckinRepository, *, send=send_message_safe, concurrency: int = 5,
    ) -> None:
        if concurrency < 1:
            raise ValueError("concurrency должен быть не меньше 1")
        self._bot, self._users, self._events, self._checkins = bot, users, events, checkins
        self._send = send
        self._semaphore = asyncio.Semaphore(concurrency)

    async def run_once(self, now_utc: datetime | None = None) -> Counter:
        now_ts = int((now_utc or datetime.now(timezone.utc)).timestamp())

        # Восстановление после падения и закрытие вопросов, на которые уже поздно отвечать.
        await self._checkins.expire_stale_pending(now_ts)
        await self._checkins.expire_due_sent(now_ts)

        pairs = await self._events.list_active_with_users()
        candidates = []
        for event, user in pairs:
            if not user.event_reminders_enabled or user.bot_blocked or event.recurrence != "none":
                continue
            candidate = checkin_candidate(event, now_ts)
            if candidate is not None:
                candidates.append(candidate)

        async def guarded(candidate) -> str:
            async with self._semaphore:
                try:
                    return await self._deliver(candidate, now_ts)
                except Exception:
                    logger.exception("Ошибка уточнения по событию #%s", candidate.event.id)
                    return "failed"

        # Естественный текстовый ответ не содержит event_id. Оставляем не более одного
        # открытого уточнения на пользователя, чтобы такой ответ был однозначен.
        open_users = await self._checkins.users_with_open_checkins(now_ts)
        selected = []
        seen_users = set(open_users)
        for candidate in sorted(candidates, key=lambda item: item.start.timestamp()):
            user_id = candidate.event.user_id
            if user_id in seen_users:
                continue
            seen_users.add(user_id)
            selected.append(candidate)
        candidates = selected

        outcomes: Counter = Counter(await asyncio.gather(*(guarded(c) for c in candidates)))
        if candidates:
            logger.info("Проактивные уточнения: %d; итоги: %s", len(candidates), dict(outcomes))
        return outcomes

    async def _deliver(self, candidate, now_ts: int) -> str:
        user_id, event_id = candidate.event.user_id, candidate.event.id
        user = await self._users.get(user_id)
        if user is None or user.bot_blocked or not user.event_reminders_enabled:
            return "skipped"
        event = await self._events.get(user_id, event_id)
        if event is None or event.status != "active":
            return "skipped"
        current = checkin_candidate(event, now_ts)
        if current is None or current.occurrence_key != candidate.occurrence_key:
            return "skipped"

        claim = await self._checkins.claim(
            user_id=user_id, event_id=event_id, occurrence_key=current.occurrence_key,
            event_start_ts=int(current.start.timestamp()), now_ts=now_ts,
        )
        if claim is None:
            return "duplicate"

        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="Да, хочу изменить", callback_data=f"tc:{claim.id}:yes"),
            InlineKeyboardButton(text="Нет, всё в силе", callback_data=f"tc:{claim.id}:no"),
        ]])
        result = await self._send(
            self._bot, user_id, format_checkin_question(current), reply_markup=keyboard
        )
        if result.status is SendStatus.SENT:
            if await self._checkins.mark_sent(claim.id, now_ts, result.message_id):
                return "sent"
            # Не отправляем повторно автоматически: Telegram не поддерживает idempotency key
            # для sendMessage, поэтому повтор мог бы создать дубликат после неопределённого сбоя.
            logger.error("Сообщение check-in отправлено, но запись #%s не перешла в sent", claim.id)
            return "delivery_state_lost"
        await self._checkins.mark_expired(claim.id, now_ts)
        if result.status is SendStatus.BLOCKED:
            await self._users.set_bot_blocked(user_id, True)
            return "blocked"
        logger.warning("Не удалось отправить уточнение #%s: %s", event_id, result.error)
        return "failed"
