"""Personal task commands backed by the same TaskService as the Mini App API."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import Message

from bot.helpers import reply
from database.models import User
from services.task_service import TaskService
from utils.formatting import esc


router = Router(name="tasks")
router.message.filter(F.chat.type == ChatType.PRIVATE)


def _task_line(task) -> str:
    due = ""
    if task.due_date:
        due = f" — {task.due_date}"
        if task.due_time:
            due += f" в {task.due_time}"
    priority = {1: "высокий", 2: "обычный", 3: "низкий"}.get(task.priority, "обычный")
    return f"• <b>{esc(task.title)}</b>{due} · приоритет: {priority} · <code>#{task.id}</code>"


async def send_task_list(message: Message, user_id: int, tasks: TaskService) -> None:
    items = await tasks.list_for_user(user_id, status="pending", limit=30)
    if not items:
        await reply(
            message,
            "📌 <b>Личные задачи</b>\n\nПока нет активных задач.\n"
            "Добавить: <code>/task Подготовить доклад</code>",
            reply_markup=None,
        )
        return
    lines = ["📌 <b>Личные задачи</b>"]
    lines.extend(_task_line(item) for item in items)
    lines.append("\nДобавить задачу: <code>/task Название задачи</code>")
    lines.append("Завершить: <code>/task_done ID</code>")
    await reply(message, "\n".join(lines), reply_markup=None)


async def create_personal_task(
    message: Message, user_id: int, tasks: TaskService, title: str, *, source: str
) -> None:
    task = await tasks.create(user_id, title=title, source=source)
    await reply(
        message,
        f"✅ Добавил задачу: <b>{esc(task.title)}</b> · <code>#{task.id}</code>",
        reply_markup=None,
    )


async def complete_personal_task(
    message: Message, user_id: int, tasks: TaskService, task_id: int
) -> None:
    task = await tasks.update(user_id, task_id, {"status": "completed"})
    if task is None:
        await reply(message, "Задача не найдена.", reply_markup=None)
        return
    await reply(
        message,
        f"✅ Задача «{esc(task.title)}» выполнена.",
        reply_markup=None,
    )


@router.message(Command("tasks"))
async def list_tasks(message: Message, user: User, tasks: TaskService) -> None:
    await send_task_list(message, user.telegram_id, tasks)


@router.message(Command("task"))
async def create_task(message: Message, user: User, tasks: TaskService) -> None:
    title = (message.text or "").partition(" ")[2].strip()
    if not title:
        await reply(
            message,
            "Напиши название после команды: <code>/task Подготовить доклад</code>",
            reply_markup=None,
        )
        return
    await create_personal_task(message, user.telegram_id, tasks, title, source="bot")


@router.message(Command("task_done"))
async def complete_task(message: Message, user: User, tasks: TaskService) -> None:
    raw_id = (message.text or "").partition(" ")[2].strip()
    if not raw_id.isascii() or not raw_id.isdigit():
        await reply(message, "Укажи ID задачи: <code>/task_done 12</code>", reply_markup=None)
        return
    await complete_personal_task(message, user.telegram_id, tasks, int(raw_id))
