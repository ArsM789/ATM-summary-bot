from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import _shims  # noqa: F401

from database.auth_sessions import AuthSessionRepository
from database.database import Database


class AuthSessionRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp_dir.name) / "test.db")
        await self.db.connect()
        await self.db.execute(
            """INSERT INTO users
               (telegram_id, name, city, latitude, longitude, timezone)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (1001, "Test", "Kazan", 55.79, 49.12, "Europe/Moscow"),
        )
        self.sessions = AuthSessionRepository(self.db)

    async def asyncTearDown(self):
        await self.db.close()
        self.temp_dir.cleanup()

    async def test_session_can_be_created_read_and_revoked(self):
        await self.sessions.create(
            token_hash="a" * 64,
            telegram_id=1001,
            expires_at=2_000,
            now_ts=1_000,
        )
        self.assertEqual(
            await self.sessions.get_active_telegram_id("a" * 64, now_ts=1_500),
            1001,
        )
        self.assertTrue(await self.sessions.revoke("a" * 64, now_ts=1_600))
        self.assertIsNone(await self.sessions.get_active_telegram_id("a" * 64, now_ts=1_700))
        self.assertFalse(await self.sessions.revoke("a" * 64, now_ts=1_800))

    async def test_expired_session_is_not_accepted(self):
        await self.sessions.create(
            token_hash="b" * 64,
            telegram_id=1001,
            expires_at=1_100,
            now_ts=1_000,
        )
        self.assertIsNone(await self.sessions.get_active_telegram_id("b" * 64, now_ts=1_100))


if __name__ == "__main__":
    unittest.main()
