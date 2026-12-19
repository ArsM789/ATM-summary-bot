from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import _shims  # noqa: F401

from database.database import Database
from database.task_repository import TaskRepository
from services.task_service import TaskService, TaskValidationError


class TaskServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp_dir.name) / "tasks.db")
        await self.db.connect()
        for user_id in (101, 202):
            await self.db.execute(
                """INSERT INTO users
                   (telegram_id, name, city, latitude, longitude, timezone)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (user_id, f"User {user_id}", "Kazan", 55.79, 49.12, "Europe/Moscow"),
            )
        self.service = TaskService(TaskRepository(self.db))

    async def asyncTearDown(self):
        await self.db.close()
        self.temp_dir.cleanup()

    async def test_create_list_update_and_delete(self):
        task = await self.service.create(
            101,
            title="  Подготовить   доклад ",
            description="История",
            due_date="2026-12-20",
            due_time="15:30",
            priority=1,
            source="miniapp",
        )
        self.assertEqual(task.title, "Подготовить доклад")
        self.assertEqual(task.status, "pending")
        self.assertEqual(len(await self.service.list_for_user(101, status="pending")), 1)

        completed = await self.service.update(101, task.id, {"status": "completed"})
        self.assertIsNotNone(completed)
        self.assertEqual(completed.status, "completed")
        self.assertIsNotNone(completed.completed_at)

        reopened = await self.service.update(101, task.id, {"status": "pending", "due_time": None})
        self.assertIsNotNone(reopened)
        self.assertEqual(reopened.status, "pending")
        self.assertIsNone(reopened.completed_at)
        self.assertIsNone(reopened.due_time)

        self.assertTrue(await self.service.delete(101, task.id))
        self.assertFalse(await self.service.delete(101, task.id))

    async def test_user_cannot_read_or_change_another_users_task(self):
        task = await self.service.create(101, title="Private task")
        self.assertIsNone(await self.service.get(202, task.id))
        self.assertIsNone(await self.service.update(202, task.id, {"title": "Changed"}))
        self.assertFalse(await self.service.delete(202, task.id))
        self.assertEqual((await self.service.get(101, task.id)).title, "Private task")

    async def test_validation_rejects_bad_title_date_time_priority_and_status(self):
        cases = [
            {"title": "   "},
            {"title": "A" * 201},
            {"title": "Task", "due_date": "2026-02-30"},
            {"title": "Task", "due_time": "25:90"},
            {"title": "Task", "priority": 4},
            {"title": "Task", "source": "unknown"},
        ]
        for data in cases:
            with self.subTest(data=data):
                with self.assertRaises(TaskValidationError):
                    await self.service.create(101, **data)

        task = await self.service.create(101, title="Valid task")
        with self.assertRaises(TaskValidationError):
            await self.service.update(101, task.id, {"status": "unknown"})

    async def test_filters_validate_date_range_and_pagination(self):
        await self.service.create(101, title="First", due_date="2026-12-20")
        await self.service.create(101, title="Second", due_date="2026-12-22")
        result = await self.service.list_for_user(101, due_from="2026-12-21", due_to="2026-12-22")
        self.assertEqual([task.title for task in result], ["Second"])
        with self.assertRaises(TaskValidationError):
            await self.service.list_for_user(101, due_from="2026-12-23", due_to="2026-12-20")
        with self.assertRaises(TaskValidationError):
            await self.service.list_for_user(101, limit=101)


if __name__ == "__main__":
    unittest.main()
