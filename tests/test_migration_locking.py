from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

import aiosqlite

import _shims  # noqa: F401

from database.migrations import LATEST_VERSION, run_migrations
from database.schema import SCHEMA


class ConcurrentMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_parallel_processes_serialize_pending_migrations(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "shared.db"
            connection = await aiosqlite.connect(path)
            try:
                await connection.execute("PRAGMA journal_mode=WAL")
                await connection.execute("PRAGMA foreign_keys=ON")
                await connection.executescript(SCHEMA)
                await connection.execute(
                    """INSERT INTO users
                       (telegram_id, name, city, latitude, longitude, timezone)
                       VALUES (1001, 'Test', 'Казань', 55.79, 49.12, 'Europe/Moscow')"""
                )
                # Represent an existing database immediately before the new API migrations.
                await connection.execute("PRAGMA user_version=9")
                await connection.commit()
            finally:
                await connection.close()

            first = await aiosqlite.connect(path)
            second = await aiosqlite.connect(path)
            try:
                for conn in (first, second):
                    await conn.execute("PRAGMA foreign_keys=ON")
                    await conn.execute("PRAGMA busy_timeout=5000")
                    await conn.execute("PRAGMA journal_mode=WAL")

                await asyncio.gather(
                    run_migrations(first, path, had_data=True),
                    run_migrations(second, path, had_data=True),
                )

                cursor = await first.execute("PRAGMA user_version")
                self.assertEqual((await cursor.fetchone())[0], LATEST_VERSION)

                for table in ("api_sessions", "tasks", "schools", "classes", "homework", "grades"):
                    cursor = await first.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                        (table,),
                    )
                    self.assertIsNotNone(await cursor.fetchone())

                cursor = await first.execute("SELECT telegram_id, name FROM users WHERE telegram_id=1001")
                row = await cursor.fetchone()
                self.assertEqual((row[0], row[1]), (1001, "Test"))
                self.assertTrue(path.with_name(f"{path.name}.v9.bak").exists())
            finally:
                await first.close()
                await second.close()


if __name__ == "__main__":
    unittest.main()
