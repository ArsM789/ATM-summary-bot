"""SQLite repository for user-owned personal tasks."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from database.database import Database
from database.task_models import Task


class TaskRepository:
    _UPDATABLE = {"title", "description", "due_date", "due_time", "priority", "status"}

    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _model(row) -> Task:
        return Task(
            id=int(row["id"]),
            user_id=int(row["user_id"]),
            title=row["title"],
            description=row["description"],
            due_date=row["due_date"],
            due_time=row["due_time"],
            priority=int(row["priority"]),
            status=row["status"],
            source=row["source"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
        )

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    async def create(
        self,
        *,
        user_id: int,
        title: str,
        description: str | None = None,
        due_date: str | None = None,
        due_time: str | None = None,
        priority: int = 2,
        source: str = "bot",
    ) -> Task:
        now = self._now()
        async with self._db.transaction() as conn:
            cursor = await conn.execute(
                """INSERT INTO tasks
                   (user_id, title, description, due_date, due_time, priority, status, source,
                    created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)""",
                (user_id, title, description, due_date, due_time, priority, source, now, now),
            )
            task_id = int(cursor.lastrowid)
            cursor = await conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
            row = await cursor.fetchone()
        return self._model(row)

    async def get(self, user_id: int, task_id: int) -> Task | None:
        row = await self._db.fetchone(
            "SELECT * FROM tasks WHERE id = ? AND user_id = ?",
            (task_id, user_id),
        )
        return self._model(row) if row else None

    async def list_for_user(
        self,
        user_id: int,
        *,
        status: str | None = None,
        due_from: str | None = None,
        due_to: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Task]:
        clauses = ["user_id = ?"]
        params: list[Any] = [user_id]
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if due_from is not None:
            clauses.append("due_date >= ?")
            params.append(due_from)
        if due_to is not None:
            clauses.append("due_date <= ?")
            params.append(due_to)
        params.extend((limit, offset))
        rows = await self._db.fetchall(
            f"""SELECT * FROM tasks WHERE {' AND '.join(clauses)}
                ORDER BY (due_date IS NULL), due_date, (due_time IS NULL), due_time,
                         created_at DESC, id DESC
                LIMIT ? OFFSET ?""",
            params,
        )
        return [self._model(row) for row in rows]

    async def update(self, user_id: int, task_id: int, changes: dict[str, Any]) -> Task | None:
        unknown = set(changes) - self._UPDATABLE
        if unknown:
            raise ValueError(f"Недопустимые поля задачи: {', '.join(sorted(unknown))}")
        if not changes:
            return await self.get(user_id, task_id)

        values = dict(changes)
        now = self._now()
        values["updated_at"] = now
        if "status" in values:
            values["completed_at"] = now if values["status"] == "completed" else None
        assignments = ", ".join(f"{column} = ?" for column in values)
        params = [*values.values(), task_id, user_id]

        async with self._db.transaction() as conn:
            cursor = await conn.execute(
                f"UPDATE tasks SET {assignments} WHERE id = ? AND user_id = ?",
                params,
            )
            if cursor.rowcount != 1:
                return None
            cursor = await conn.execute(
                "SELECT * FROM tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id),
            )
            row = await cursor.fetchone()
        return self._model(row) if row else None

    async def delete(self, user_id: int, task_id: int) -> bool:
        changed = await self._db.execute(
            "DELETE FROM tasks WHERE id = ? AND user_id = ?",
            (task_id, user_id),
        )
        return changed == 1
