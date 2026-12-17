"""Read and update school records from the Telegram bot.

These handlers deliberately use the same services/repositories as the Mini App API.
"""
from __future__ import annotations

from datetime import date

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import Message

from bot.helpers import reply
from bot.keyboards.nav import hub_keyboard
from database.models import User
from database.school_models import GradeItem, HomeworkItem, StudentProfile, TimetableLesson
from services.registration_service import RegistrationService
from services.school_services import (
    GradeService,
    HomeworkService,
    ScheduleService,
    StudentProfileRequired,
)
from services.time_service import WEEKDAYS, now_in
from utils.formatting import esc


router = Router(name="school_data")
router.message.filter(F.chat.type == ChatType.PRIVATE)


def format_profile(profile: StudentProfile) -> str:
    return (
        "🏫 <b>Школьный профиль</b>\n\n"
        f"<b>{esc(profile.school_name)}</b>\n"
        f"Класс: {esc(profile.class_name)}\n"
        f"Учебный год: {esc(profile.academic_year_name)}\n\n"
        "<i>Это школьный профиль, используемый для расписания и домашних заданий.</i>"
    )


def format_schedule(target_date: date, lessons: list[TimetableLesson]) -> str:
    day_name = WEEKDAYS[target_date.weekday()].capitalize()
    lines = [f"📅 <b>Расписание на {day_name}, {target_date:%d.%m}</b>\n"]
    if not lessons:
        lines.append("На этот день уроков нет.")
    else:
        for lesson in lessons:
            time_range = (
                f"{lesson.starts_at or '—'}–{lesson.ends_at or '—'}"
            )
            room = f" · каб. {esc(lesson.room)}" if lesson.room else ""
            lines.append(
                f"<b>{lesson.lesson_number}.</b> {esc(lesson.subject)}"
                f" — {time_range}{room}"
            )
    return "\n".join(lines)


def format_school_week(
    days: list[tuple[date, list[TimetableLesson]]]
) -> str:
    lines = ["📅 <b>Школьное расписание на неделю</b>"]
    for target_date, lessons in days:
        day_name = WEEKDAYS[target_date.weekday()].capitalize()
        lines.append(f"\n<b>{day_name}, {target_date:%d.%m}</b>")
        if not lessons:
            lines.append("Уроков нет.")
            continue
        for lesson in lessons:
            time_range = f"{lesson.starts_at or '—'}–{lesson.ends_at or '—'}"
            room = f" · каб. {esc(lesson.room)}" if lesson.room else ""
            lines.append(
                f"{lesson.lesson_number}. {esc(lesson.subject)} — {time_range}{room}"
            )
    return "\\n".join(lines)


def format_homework(items: list[HomeworkItem]) -> str:
    lines = ["📚 <b>Домашние задания</b>\n"]
    if not items:
        lines.append("Домашних заданий пока нет.")
    else:
        for item in items:
            marker = "✅" if item.status == "completed" else "▫️"
            due = f" · до {item.due_date}" if item.due_date else ""
            lines.append(
                f"{marker} <b>#{item.id} · {esc(item.subject)}</b>{due}\n"
                f"{esc(item.description)}"
            )
    lines.append("\nОтметить выполненным: <code>/homework_done ID</code>")
    return "\n\n".join(lines)


def format_grades(items: list[GradeItem]) -> str:
    lines = ["📊 <b>Мои оценки</b>\n"]
    if not items:
        lines.append("Оценок пока нет.")
    else:
        for item in items:
            kind = f" · {esc(item.assessment_type)}" if item.assessment_type else ""
            lines.append(
                f"<b>{esc(item.value)}</b> — {esc(item.subject)}"
                f" · {item.grade_date}{kind}"
            )
    return "\n".join(lines)


@router.message(Command("school"))
async def show_school_profile(
    message: Message, user: User, registration: RegistrationService
) -> None:
    profile = await registration.get_profile(user.telegram_id)
    if profile is None:
        await reply(
            message,
            "Школьный профиль ещё не настроен. Сначала выбери школу и класс в Mini App.",
            fresh=True, reply_markup=hub_keyboard(),
        )
        return
    await reply(message, format_profile(profile), fresh=True, reply_markup=hub_keyboard())


@router.message(Command("school_schedule"))
async def show_school_schedule(
    message: Message, user: User, school_schedule: ScheduleService
) -> None:
    target_date = now_in(user.timezone).date()
    try:
        lessons = await school_schedule.get_day(user.telegram_id, target_date)
    except StudentProfileRequired:
        await reply(message, "Сначала выбери школу и класс в регистрации.", fresh=True, reply_markup=hub_keyboard())
        return
    await reply(message, format_schedule(target_date, lessons), fresh=True, reply_markup=hub_keyboard())


@router.message(Command("school_week"))
async def show_school_week(
    message: Message, user: User, school_schedule: ScheduleService
) -> None:
    start_date = now_in(user.timezone).date()
    try:
        days = await school_schedule.get_week(user.telegram_id, start_date)
    except StudentProfileRequired:
        await reply(
            message,
            "Сначала выбери школу и класс в регистрации.",
            fresh=True, reply_markup=hub_keyboard(),
        )
        return
    await reply(
        message, format_school_week(days), fresh=True, reply_markup=hub_keyboard()
    )


@router.message(Command("homework"))
async def show_school_homework(
    message: Message, user: User, school_homework: HomeworkService
) -> None:
    try:
        items = await school_homework.list_for_student(user.telegram_id, limit=20)
    except StudentProfileRequired:
        await reply(message, "Сначала выбери школу и класс в регистрации.", fresh=True, reply_markup=hub_keyboard())
        return
    await reply(message, format_homework(items), fresh=True, reply_markup=hub_keyboard())


@router.message(Command("homework_done"))
async def complete_school_homework(
    message: Message, user: User, school_homework: HomeworkService
) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        await reply(message, "Укажи номер задания: <code>/homework_done 12</code>.", fresh=True, reply_markup=hub_keyboard())
        return
    try:
        item = await school_homework.set_status(user.telegram_id, int(parts[1]), "completed")
    except StudentProfileRequired:
        await reply(message, "Сначала выбери школу и класс в регистрации.", fresh=True, reply_markup=hub_keyboard())
        return
    except ValueError:
        await reply(message, "Не удалось изменить статус задания.", fresh=True, reply_markup=hub_keyboard())
        return
    if item is None:
        await reply(message, "Домашнее задание не найдено в твоём классе.", fresh=True, reply_markup=hub_keyboard())
        return
    await reply(message, f"✅ Задание <b>#{item.id}</b> отмечено выполненным.", fresh=True, reply_markup=hub_keyboard())


@router.message(Command("grades"))
async def show_school_grades(
    message: Message, user: User, school_grades: GradeService
) -> None:
    items = await school_grades.list_for_student(user.telegram_id, limit=20)
    await reply(message, format_grades(items), fresh=True, reply_markup=hub_keyboard())
