"""Хранилище состояния проактивных уточнений."""
from __future__ import annotations

from dataclasses import dataclass
import time

from database.database import Database

# Telegram send + запись результата не образуют общую транзакцию. Зависшие pending
# закрываем по lease, чтобы процессный сбой не блокировал запись навсегда.
PENDING_LEASE_SECONDS = 15 * 60


@dataclass(frozen=True, slots=True)
class TaskCheckin:
    id: int
    user_id: int
    event_id: int
    occurrence_key: str
    event_start_ts: int
    status: str
    response: str | None
    sent_at: int | None
    answered_at: int | None
    message_id: int | None


class TaskCheckinRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _model(row) -> TaskCheckin:
        return TaskCheckin(
            id=row["id"], user_id=row["user_id"], event_id=row["event_id"],
            occurrence_key=row["occurrence_key"], event_start_ts=row["event_start_ts"],
            status=row["status"], response=row["response"], sent_at=row["sent_at"],
            answered_at=row["answered_at"],
            message_id=row["message_id"] if "message_id" in row.keys() else None,
        )

    async def claim(
        self, *, user_id: int, event_id: int, occurrence_key: str,
        event_start_ts: int, now_ts: int | None = None,
    ) -> TaskCheckin | None:
        """Атомарно резервирует одно уточнение; уникальный ключ защищает от дублей."""
        now = int(time.time()) if now_ts is None else int(now_ts)
        async with self._db.transaction() as conn:
            cursor = await conn.execute(
                """INSERT INTO task_checkins
                   (user_id,event_id,occurrence_key,event_start_ts,status,created_at,updated_at)
                   VALUES (?,?,?,?, 'pending', ?, ?)
                   ON CONFLICT(user_id,event_id,occurrence_key) DO NOTHING""",
                (user_id, event_id, occurrence_key, event_start_ts, now, now),
            )
            if cursor.rowcount != 1:
                return None
            cursor = await conn.execute("SELECT * FROM task_checkins WHERE id = last_insert_rowid()")
            row = await cursor.fetchone()
        return self._model(row)

    async def expire_stale_pending(
        self, now_ts: int | None = None, lease_seconds: int = PENDING_LEASE_SECONDS,
    ) -> int:
        """Закрывает резервации, оставшиеся pending после падения процесса."""
        now = int(time.time()) if now_ts is None else int(now_ts)
        if lease_seconds <= 0:
            raise ValueError("lease_seconds должен быть положительным")
        return await self._db.execute(
            "UPDATE task_checkins SET status='expired', updated_at=? "
            "WHERE status='pending' AND updated_at <= ?",
            (now, now - lease_seconds),
        )

    async def expire_due_sent(self, now_ts: int | None = None) -> int:
        """Закрывает unanswered-приглашения после начала события."""
        now = int(time.time()) if now_ts is None else int(now_ts)
        return await self._db.execute(
            "UPDATE task_checkins SET status='expired', updated_at=? "
            "WHERE status='sent' AND event_start_ts <= ?",
            (now, now),
        )

    async def mark_sent(
        self, checkin_id: int, now_ts: int | None = None, message_id: int | None = None,
    ) -> bool:
        now = int(time.time()) if now_ts is None else int(now_ts)
        return await self._db.execute(
            "UPDATE task_checkins SET status='sent', sent_at=?, updated_at=?, message_id=? "
            "WHERE id=? AND status='pending'", (now, now, message_id, checkin_id)
        ) == 1

    async def mark_answered(
        self, user_id: int, checkin_id: int, response: str, now_ts: int | None = None,
    ) -> bool:
        if response not in {"confirm", "reschedule", "cancel", "done", "unclear"}:
            raise ValueError("Недопустимый ответ на уточнение")
        now = int(time.time()) if now_ts is None else int(now_ts)
        return await self._db.execute(
            "UPDATE task_checkins SET status='answered', response=?, answered_at=?, updated_at=? "
            "WHERE id=? AND user_id=? AND status='sent' AND event_start_ts > ?",
            (response, now, now, checkin_id, user_id, now),
        ) == 1

    async def expire_sent(self, user_id: int, checkin_id: int, now_ts: int | None = None) -> bool:
        now = int(time.time()) if now_ts is None else int(now_ts)
        return await self._db.execute(
            "UPDATE task_checkins SET status='expired', updated_at=? "
            "WHERE id=? AND user_id=? AND status='sent'",
            (now, checkin_id, user_id),
        ) == 1

    async def users_with_open_checkins(self, now_ts: int | None = None) -> set[int]:
        """Пользователи с pending/sent уточнением для ещё не начавшегося события."""
        now = int(time.time()) if now_ts is None else int(now_ts)
        rows = await self._db.fetchall(
            "SELECT DISTINCT user_id FROM task_checkins "
            "WHERE status IN ('pending','sent') AND event_start_ts > ?",
            (now,),
        )
        return {int(row["user_id"]) for row in rows}

    async def latest_sent(self, user_id: int, now_ts: int | None = None) -> TaskCheckin | None:
        now = int(time.time()) if now_ts is None else int(now_ts)
        row = await self._db.fetchone(
            "SELECT * FROM task_checkins WHERE user_id=? AND status='sent' AND event_start_ts > ? "
            "ORDER BY sent_at DESC, id DESC LIMIT 1", (user_id, now)
        )
        return self._model(row) if row else None

    async def get(self, user_id: int, checkin_id: int) -> TaskCheckin | None:
        row = await self._db.fetchone(
            "SELECT * FROM task_checkins WHERE id=? AND user_id=?", (checkin_id, user_id)
        )
        return self._model(row) if row else None
