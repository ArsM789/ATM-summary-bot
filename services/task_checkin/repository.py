"""Хранилище состояния проактивных уточнений."""
from __future__ import annotations

from dataclasses import dataclass
import time

from database.database import Database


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
        )

    async def claim(self, *, user_id: int, event_id: int, occurrence_key: str,
                    event_start_ts: int, now_ts: int | None = None) -> TaskCheckin | None:
        """Атомарно резервирует одно уточнение. Повторный запуск не создаёт дубль."""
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

    async def mark_sent(self, checkin_id: int, now_ts: int | None = None) -> bool:
        now = int(time.time()) if now_ts is None else int(now_ts)
        return await self._db.execute(
            "UPDATE task_checkins SET status='sent', sent_at=?, updated_at=? "
            "WHERE id=? AND status='pending'", (now, now, checkin_id)
        ) == 1

    async def mark_answered(self, user_id: int, checkin_id: int, response: str,
                            now_ts: int | None = None) -> bool:
        if response not in {"confirm", "reschedule", "cancel", "done", "unclear"}:
            raise ValueError("Недопустимый ответ на уточнение")
        now = int(time.time()) if now_ts is None else int(now_ts)
        return await self._db.execute(
            "UPDATE task_checkins SET status='answered', response=?, answered_at=?, updated_at=? "
            "WHERE id=? AND user_id=? AND status='sent'",
            (response, now, now, checkin_id, user_id),
        ) == 1

    async def mark_expired(self, checkin_id: int, now_ts: int | None = None) -> bool:
        now = int(time.time()) if now_ts is None else int(now_ts)
        return await self._db.execute(
            "UPDATE task_checkins SET status='expired', updated_at=? "
            "WHERE id=? AND status='pending'", (now, checkin_id)
        ) == 1

    async def latest_sent(self, user_id: int) -> TaskCheckin | None:
        row = await self._db.fetchone(
            "SELECT * FROM task_checkins WHERE user_id=? AND status='sent' "
            "ORDER BY sent_at DESC, id DESC LIMIT 1", (user_id,)
        )
        return self._model(row) if row else None

    async def get(self, user_id: int, checkin_id: int) -> TaskCheckin | None:
        row = await self._db.fetchone(
            "SELECT * FROM task_checkins WHERE id=? AND user_id=?", (checkin_id, user_id)
        )
        return self._model(row) if row else None
