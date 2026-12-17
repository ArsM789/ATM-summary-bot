"""Persistence for Mini App API sessions.

Only a SHA-256 digest of the opaque bearer token is stored in SQLite.
"""
from __future__ import annotations

import re
import time

from database.database import Database


_TOKEN_HASH_RE = re.compile(r"^[0-9a-f]{64}$")


class AuthSessionRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def create(
        self,
        *,
        token_hash: str,
        telegram_id: int,
        expires_at: int,
        now_ts: int | None = None,
    ) -> None:
        now = int(time.time()) if now_ts is None else int(now_ts)
        if not _TOKEN_HASH_RE.fullmatch(token_hash):
            raise ValueError("token_hash должен быть SHA-256 hex digest")
        if telegram_id <= 0 or expires_at <= now:
            raise ValueError("Некорректный пользователь или срок действия сессии")
        async with self._db.transaction() as conn:
            await conn.execute(
                "DELETE FROM api_sessions WHERE expires_at <= ? OR "
                "(revoked_at IS NOT NULL AND revoked_at <= ?)",
                (now, now - 7 * 86400),
            )
            await conn.execute(
                """INSERT INTO api_sessions (token_hash, telegram_id, created_at, expires_at)
                   VALUES (?, ?, ?, ?)""",
                (token_hash, telegram_id, now, expires_at),
            )

    async def get_active_telegram_id(
        self, token_hash: str, *, now_ts: int | None = None
    ) -> int | None:
        now = int(time.time()) if now_ts is None else int(now_ts)
        row = await self._db.fetchone(
            """SELECT telegram_id FROM api_sessions
               WHERE token_hash = ? AND revoked_at IS NULL AND expires_at > ?""",
            (token_hash, now),
        )
        return int(row["telegram_id"]) if row else None

    async def revoke(self, token_hash: str, *, now_ts: int | None = None) -> bool:
        now = int(time.time()) if now_ts is None else int(now_ts)
        changed = await self._db.execute(
            "UPDATE api_sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
            (now, token_hash),
        )
        return changed == 1
