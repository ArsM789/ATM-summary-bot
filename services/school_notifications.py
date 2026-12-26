"""Class-wide school update delivery with durable cursor and per-user deduplication."""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from typing import Any

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from database.repositories import NotificationLogRepository, UserRepository
from database.database import Database
from services.telegram_send import SendStatus, send_message_safe
from utils.formatting import esc

logger = logging.getLogger(__name__)

NOTIFICATION_TYPE = "school_update"
ASSESSMENT_ICONS = {
    "контрольная": "📝",
    "самостоятельная": "✍️",
    "сочинение": "📄",
    "тест": "📋",
    "опрос": "❓",
    "зачёт по карте": "🗺️",
    "зачет по карте": "🗺️",
    "зачёт": "🎓",
    "зачет": "🎓",
}


class SchoolUpdateDispatcher:
    """Deliver class timetable, homework and assessment changes to registered students.

    The global cursor advances after each event so one unreachable recipient cannot
    block notifications for every class. Failed/stale per-user deliveries are retried
    separately; successful recipients are deduplicated by NotificationLogRepository.
    """

    def __init__(
        self,
        bot: Any,
        database: Database,
        users: UserRepository,
        notification_log: NotificationLogRepository,
        *,
        app_url: str | None = None,
        send=send_message_safe,
    ) -> None:
        self._bot = bot
        self._db = database
        self._users = users
        self._log = notification_log
        self._app_url = app_url
        self._send = send
        self._lock = asyncio.Lock()

    async def run_once(self) -> Counter:
        results: Counter = Counter()
        if self._lock.locked():
            return results
        async with self._lock:
            cursor = await self._db.fetchone(
                "SELECT last_event_id FROM school_notification_cursor WHERE id = 1"
            )
            if cursor is None:
                return results
            last_id = int(cursor["last_event_id"])
            events = await self._db.fetchall(
                "SELECT * FROM school_change_events WHERE id > ? ORDER BY id LIMIT 100",
                (last_id,),
            )
            for event in events:
                outcome = await self._deliver_event(event)
                results[outcome] += 1
                # A transient failure for one recipient must not block other classes.
                # Failed/stale sends are retried independently below.
                await self._db.execute(
                    "UPDATE school_notification_cursor SET last_event_id = ? WHERE id = 1 AND last_event_id = ?",
                    (int(event["id"]), last_id),
                )
                last_id = int(event["id"])

            retry_events = await self._db.fetchall(
                """SELECT DISTINCT e.*
                   FROM school_change_events e
                   JOIN notification_log n
                     ON n.notification_type = ?
                    AND n.slot = 'event:' || e.id
                   WHERE n.status IN ('failed', 'sending')
                     AND n.attempts < 3
                     AND n.updated_ts <= CAST(strftime('%s', 'now') AS INTEGER)
                         - CASE n.status WHEN 'failed' THEN 60 ELSE 300 END
                   ORDER BY e.id
                   LIMIT 100""",
                (NOTIFICATION_TYPE,),
            )
            for event in retry_events:
                outcome = await self._deliver_event(event)
                results[f"retry_{outcome}"] += 1
        return results

    async def _deliver_event(self, event) -> str:
        targets = await self._db.fetchall(
            """SELECT p.telegram_id
               FROM student_profiles p
               JOIN users u ON u.telegram_id = p.telegram_id
               WHERE p.class_id = ? AND p.academic_year_id = ?
                 AND u.notifications_enabled = 1 AND u.bot_blocked = 0
               ORDER BY p.telegram_id""",
            (event["class_id"], event["academic_year_id"]),
        )
        if not targets:
            return "sent"

        text = self._format_event(event)
        keyboard = self._keyboard(event["event_type"])
        event_date = (event["created_at"] or "school")[:10]
        had_failures = False
        for target in targets:
            user_id = int(target["telegram_id"])
            claim = await self._log.claim(
                user_id, NOTIFICATION_TYPE, f"event:{event['id']}", event_date,
                max_attempts=3, retry_gap=60, stale_after=300,
            )
            if claim is None:
                previous = await self._log.get(
                    user_id, NOTIFICATION_TYPE, f"event:{event['id']}", event_date
                )
                if previous is not None and previous["status"] in {"sent", "blocked"}:
                    continue
                if previous is not None and previous["attempts"] >= 3:
                    logger.error(
                        "School notification %s exhausted retries for user %s",
                        event["id"], user_id,
                    )
                    continue
                had_failures = True
                continue

            sent = await self._send(
                self._bot, user_id, text, reply_markup=keyboard
            )
            if sent.status is SendStatus.SENT:
                await self._log.finish(claim.log_id, "sent")
                continue
            if sent.status is SendStatus.BLOCKED:
                await self._log.finish(claim.log_id, "blocked", sent.error)
                await self._users.set_bot_blocked(user_id, True)
                continue
            await self._log.finish(claim.log_id, "failed", sent.error)
            logger.warning(
                "School notification %s failed for %s: %s",
                event["id"], user_id, sent.error,
            )
            had_failures = True
            continue
        return "failed" if had_failures else "sent"

    def _keyboard(self, event_type: str) -> InlineKeyboardMarkup | None:
        if not self._app_url or event_type != "schedule_changed":
            return None
        return InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="📱 Посмотреть в приложении",
                web_app=WebAppInfo(url=f"{self._app_url}?screen=schedule"),
            )
        ]])

    @staticmethod
    def _format_event(event) -> str:
        kind = event["event_type"]
        subject = esc(event["subject"] or "Предмет")
        if kind == "schedule_changed":
            return (
                "📅 <b>Расписание изменилось</b>\n"
                "Проверь актуальные уроки в приложении."
            )
        if kind in {"homework_added", "homework_changed"}:
            heading = "Новое домашнее задание" if kind == "homework_added" else "Домашнее задание изменилось"
            lines = [f"📚 <b>{heading}</b>", f"<b>{subject}</b>"]
            if event["description"]:
                lines.append(esc(event["description"]))
            if event["event_date"]:
                lines.append(f"Срок: {event['event_date']}")
            return "\n".join(lines)

        assessment_type = (event["assessment_type"] or "Проверочная работа").strip()
        icon = next(
            (emoji for label, emoji in ASSESSMENT_ICONS.items() if label in assessment_type.lower()),
            "⚠️",
        )
        if kind == "assessment_deleted":
            heading = "Проверочная работа отменена"
        elif kind == "assessment_changed":
            heading = f"{assessment_type} — изменения"
        else:
            heading = assessment_type
        lines = [f"{icon} <b>{esc(heading)}</b>", f"<b>{subject}</b>"]
        if event["title"]:
            lines.append(esc(event["title"]))
        if event["event_date"]:
            lines.append(f"Дата: {event['event_date']}")
        if event["description"]:
            lines.append(esc(event["description"]))
        return "\n".join(lines)
