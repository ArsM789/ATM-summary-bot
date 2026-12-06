"""Проактивные уточнения о разовых событиях."""
from __future__ import annotations

import asyncio
import logging
import time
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
    def __init__(self, bot: Any, users: UserRepository, events: UserEventRepository,
                 checkins: TaskCheckinRepository, *, send=send_message_safe, concurrency: int = 5) -> None:
        self._bot = bot
        self._users = users
        self._events = events
        self._checkins = checkins
        self._send = send
        self._semaphore = asyncio.Semaphore(concurrency)

    async def run_once(self, now_utc: datetime | None = None) -> Counter:
        now = now_utc or datetime.now(timezone.utc)
        now_ts = now.timestamp()
        pairs = await self._events.list_active_with_users()
        candidates = []
        for event, user in pairs:
            if not user.event_reminders_enabled or user.bot_blocked or event.recurrence != "none":
                continue
            candidate = checkin_candidate(event, now_ts)
            if candidate is not None:
                candidates.append((candidate, user))

        outcomes: Counter = Counter()
        async def guarded(candidate, snapshot_user) -> str:
            async with self._semaphore:
                try:
                    return await self._deliver(candidate, snapshot_user, int(now_ts))
                except Exception:
                    logger.exception("Ошибка уточнения по событию #%s", candidate.event.id)
                    return "failed"

        results = await asyncio.gather(*(guarded(c, u) for c, u in candidates))
        outcomes.update(results)
        if candidates:
            logger.info("Проактивные уточнения: %d, итоги %s", len(candidates), dict(outcomes))
        return outcomes

    async def _deliver(self, candidate, snapshot_user, now_ts: int) -> str:
        user_id, event_id = candidate.event.user_id, candidate.event.id
        user = await self._users.get(user_id)
        if user is None or user.bot_blocked or not user.event_reminders_enabled:
            return "skipped"
        event = await self._events.get(user_id, event_id)
        if event is None:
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

        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Да, всё по плану", callback_data=f"tc:{claim.id}:confirm")],
            [InlineKeyboardButton(text="Перенести", callback_data=f"tc:{claim.id}:reschedule"),
             InlineKeyboardButton(text="Отменить", callback_data=f"tc:{claim.id}:cancel")],
            [InlineKeyboardButton(text="Уже сделал", callback_data=f"tc:{claim.id}:done")],
        ])
        result = await self._send(self._bot, user_id, format_checkin_question(current), reply_markup=keyboard)
        if result.status is SendStatus.SENT:
            await self._checkins.mark_sent(claim.id, now_ts)
            return "sent"
        # Не оставляем pending: при ошибке не повторяем сообщение каждую минуту.
        await self._checkins.mark_expired(claim.id, now_ts)
        if result.status is SendStatus.BLOCKED:
            await self._users.set_bot_blocked(user_id, True)
            return "blocked"
        logger.warning("Не удалось отправить уточнение #%s: %s", event_id, result.error)
        return "failed"
