"""Business rules for personal tasks, shared by Bot handlers and HTTP API."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from database.task_models import Task
from database.task_repository import TaskRepository


TASK_STATUSES = frozenset({"pending", "completed", "cancelled"})
TASK_SOURCES = frozenset({"bot", "miniapp", "ai", "homework"})
MAX_TITLE_LENGTH = 200
MAX_DESCRIPTION_LENGTH = 2_000


class TaskValidationError(ValueError):
    """Invalid task input suitable for conversion to an API validation response."""


class TaskService:
    def __init__(self, repository: TaskRepository) -> None:
        self._repository = repository

    async def create(
        self,
        user_id: int,
        *,
        title: str,
        description: str | None = None,
        due_date: str | None = None,
        due_time: str | None = None,
        priority: int = 2,
        source: str = "bot",
    ) -> Task:
        values = self._validate(
            {
                "title": title,
                "description": description,
                "due_date": due_date,
                "due_time": due_time,
                "priority": priority,
                "source": source,
            },
            creating=True,
        )
        return await self._repository.create(user_id=user_id, **values)

    async def get(self, user_id: int, task_id: int) -> Task | None:
        return await self._repository.get(user_id, task_id)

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
        if status is not None and status not in TASK_STATUSES:
            raise TaskValidationError("Неизвестный статус задачи")
        self._validate_date(due_from, "due_from")
        self._validate_date(due_to, "due_to")
        if due_from and due_to and due_from > due_to:
            raise TaskValidationError("Начало периода не может быть позже его окончания")
        if not 1 <= limit <= 100 or offset < 0:
            raise TaskValidationError("Некорректные параметры пагинации")
        return await self._repository.list_for_user(
            user_id,
            status=status,
            due_from=due_from,
            due_to=due_to,
            limit=limit,
            offset=offset,
        )

    async def update(self, user_id: int, task_id: int, changes: dict[str, Any]) -> Task | None:
        allowed = {"title", "description", "due_date", "due_time", "priority", "status"}
        unknown = set(changes) - allowed
        if unknown:
            raise TaskValidationError("Недопустимые поля задачи")
        validated = self._validate(changes, creating=False)
        return await self._repository.update(user_id, task_id, validated)

    async def delete(self, user_id: int, task_id: int) -> bool:
        return await self._repository.delete(user_id, task_id)

    @classmethod
    def _validate(cls, values: dict[str, Any], *, creating: bool) -> dict[str, Any]:
        result = dict(values)
        if "title" in result:
            title = result["title"]
            if not isinstance(title, str):
                raise TaskValidationError("Название задачи должно быть текстом")
            title = " ".join(title.split())
            if not title or len(title) > MAX_TITLE_LENGTH:
                raise TaskValidationError(f"Название должно содержать от 1 до {MAX_TITLE_LENGTH} символов")
            result["title"] = title
        elif creating:
            raise TaskValidationError("У задачи должно быть название")

        if "description" in result:
            description = result["description"]
            if description is not None and not isinstance(description, str):
                raise TaskValidationError("Описание задачи должно быть текстом")
            if description is not None:
                description = description.strip()
                if len(description) > MAX_DESCRIPTION_LENGTH:
                    raise TaskValidationError(
                        f"Описание не может быть длиннее {MAX_DESCRIPTION_LENGTH} символов"
                    )
            result["description"] = description or None if description is not None else None

        for field in ("due_date", "due_time"):
            if field in result:
                value = result[field]
                if value is not None and not isinstance(value, str):
                    raise TaskValidationError(f"Поле {field} должно быть строкой")
                if value is not None:
                    try:
                        if field == "due_date":
                            date.fromisoformat(value)
                        else:
                            if len(value) != 5:
                                raise ValueError
                            datetime.strptime(value, "%H:%M")
                    except ValueError as exc:
                        example = "ГГГГ-ММ-ДД" if field == "due_date" else "ЧЧ:ММ"
                        raise TaskValidationError(f"Некорректное поле {field}; ожидается {example}") from exc

        if "priority" in result:
            priority = result["priority"]
            if type(priority) is not int or priority not in {1, 2, 3}:
                raise TaskValidationError("Приоритет должен быть 1, 2 или 3")
        elif creating:
            result["priority"] = 2

        if "status" in result:
            if result["status"] not in TASK_STATUSES:
                raise TaskValidationError("Неизвестный статус задачи")

        if "source" in result:
            if result["source"] not in TASK_SOURCES:
                raise TaskValidationError("Неизвестный источник задачи")
        elif creating:
            result["source"] = "bot"

        return result

    @staticmethod
    def _validate_date(value: str | None, field: str) -> None:
        if value is None:
            return
        try:
            date.fromisoformat(value)
        except (TypeError, ValueError) as exc:
            raise TaskValidationError(f"Некорректное значение {field}; ожидается ГГГГ-ММ-ДД") from exc
