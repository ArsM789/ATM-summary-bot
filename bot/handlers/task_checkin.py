"""Обработчики ответов на проактивные уточнения."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from database.repositories import UserEventRepository, UserRepository
from database.models import User
from services.task_checkin.parser import CheckinIntent, parse_checkin
from services.task_checkin.repository import TaskCheckinRepository

router = Router(name="task_checkin")
router.message.filter(F.chat.type == "private")


class CheckinReschedule(StatesGroup):
    datetime = State()


def _event_fields(event) -> dict:
    return {
        "title": event.title,
        "recurrence": event.recurrence,
        "weekdays_mask": event.weekdays_mask,
        "month_day": event.month_day,
        "event_date": event.event_date,
        "start_time": event.start_time,
        "duration_min": event.duration_min,
        "remind_before_min": event.remind_before_min,
        "timezone": event.timezone,
    }


@router.callback_query(F.data.regexp(r"^tc:\\d+:(confirm|reschedule|cancel|done)$"))
async def checkin_action(callback: CallbackQuery, user: User, state: FSMContext,
                         checkins: TaskCheckinRepository, user_events: UserEventRepository) -> None:
    parts = (callback.data or "").split(":")
    checkin_id, action = int(parts[1]), parts[2]
    record = await checkins.get(user.telegram_id, checkin_id)
    if record is None or record.status != "sent":
        await callback.answer("Это уточнение уже обработано.", show_alert=True)
        return
    event = await user_events.get(user.telegram_id, record.event_id)
    if event is None or event.status != "active":
        await callback.answer("Событие больше недоступно.", show_alert=True)
        return

    if action == "reschedule":
        await state.clear()
        await state.set_state(CheckinReschedule.datetime)
        await state.update_data(checkin_id=checkin_id, event_id=event.id)
        await callback.answer()
        await callback.message.answer(
            "Напиши новую дату и время в формате ДД.ММ.ГГГГ ЧЧ:ММ. "
            "Например: 08.12.2026 17:30. Событие пока не изменено."
        )
        return

    response = action
    if action == "cancel":
        result = await user_events.set_status(user.telegram_id, event.id, "disabled")
        if result not in {"ok", "same"}:
            await callback.answer("Не удалось отменить событие.", show_alert=True)
            return
        answer = "Событие отключено."
    elif action == "done":
        if event.recurrence != "none" or not await user_events.mark_done(event.id):
            await callback.answer("Не удалось отметить событие выполненным.", show_alert=True)
            return
        answer = "Отметил событие как выполненное."
    else:
        answer = "Хорошо, оставляем всё как есть."

    await checkins.mark_answered(user.telegram_id, checkin_id, response)
    await callback.answer(answer, show_alert=True)


@router.message(CheckinReschedule.datetime, F.text)
async def save_rescheduled_event(message: Message, user: User, state: FSMContext,
                                 checkins: TaskCheckinRepository, user_events: UserEventRepository) -> None:
    data = await state.get_data()
    checkin_id, event_id = data.get("checkin_id"), data.get("event_id")
    record = await checkins.get(user.telegram_id, checkin_id) if checkin_id else None
    event = await user_events.get(user.telegram_id, event_id) if event_id else None
    if record is None or record.status != "sent" or event is None or event.status != "active":
        await state.clear()
        await message.answer("Не удалось найти актуальное событие. Оно не изменено.")
        return
    try:
        local_dt = datetime.strptime(message.text.strip(), "%d.%m.%Y %H:%M")
        local_dt = local_dt.replace(tzinfo=ZoneInfo(event.timezone))
    except (ValueError, ZoneInfoNotFoundError):
        await message.answer("Формат не распознан. Введи ДД.ММ.ГГГГ ЧЧ:ММ, например 08.12.2026 17:30.")
        return
    if local_dt.timestamp() <= datetime.now(ZoneInfo(event.timezone)).timestamp():
        await message.answer("Новое время должно быть в будущем. Событие не изменено.")
        return

    fields = _event_fields(event)
    fields["event_date"] = local_dt.date().isoformat()
    fields["start_time"] = local_dt.strftime("%H:%M")
    from services.event_schedule import end_time_text
    fields["end_time"] = end_time_text(fields["start_time"], fields["duration_min"])
    if not await user_events.update(user.telegram_id, event.id, fields):
        await message.answer("Не удалось обновить событие. Оно не изменено.")
        return
    await checkins.mark_answered(user.telegram_id, checkin_id, "reschedule")
    await state.clear()
    await message.answer(f"Перенёс «{event.title}» на {local_dt:%d.%m.%Y в %H:%M}.")


@router.message(CheckinReschedule)
async def reschedule_non_text(message: Message) -> None:
    await message.answer("Нужно отправить дату и время текстом: ДД.ММ.ГГГГ ЧЧ:ММ.")


@router.message(F.text)
async def parse_free_text_answer(message: Message, user: User, state: FSMContext,
                                 checkins: TaskCheckinRepository, user_events: UserEventRepository) -> None:
    if await state.get_state() is not None:
        return
    rows = await checkins._db.fetchall(
        "SELECT id, event_id FROM task_checkins WHERE user_id=? AND status='sent' "
        "ORDER BY sent_at DESC LIMIT 1", (user.telegram_id,)
    ) if hasattr(checkins, "_db") else []
    if not rows:
        return
    parsed = parse_checkin(message.text or "")
    if parsed.intent is CheckinIntent.UNCLEAR:
        return
    row = rows[0]
    event = await user_events.get(user.telegram_id, row["event_id"])
    if event is None or event.status != "active":
        return
    if parsed.intent is CheckinIntent.CONFIRM:
        await checkins.mark_answered(user.telegram_id, row["id"], "confirm")
        await message.answer("Хорошо, оставляем всё как есть.")
    elif parsed.intent is CheckinIntent.CANCEL:
        await user_events.set_status(user.telegram_id, event.id, "disabled")
        await checkins.mark_answered(user.telegram_id, row["id"], "cancel")
        await message.answer("Событие отключено.")
    elif parsed.intent is CheckinIntent.DONE and event.recurrence == "none":
        await user_events.mark_done(event.id)
        await checkins.mark_answered(user.telegram_id, row["id"], "done")
        await message.answer("Отметил событие как выполненное.")
    elif parsed.intent is CheckinIntent.RESCHEDULE:
        await message.answer("На какую дату и время перенести? Напиши: ДД.ММ.ГГГГ ЧЧ:ММ.")
        await state.set_state(CheckinReschedule.datetime)
        await state.update_data(checkin_id=row["id"], event_id=event.id)
