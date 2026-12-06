"""Короткий двухшаговый диалог по уточнению события: да/нет → одно уточнение изменения."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from database.models import User
from database.repositories import UserEventRepository
from services.event_schedule import end_time_text
from services.task_checkin.parser import CheckinIntent, parse_checkin
from services.task_checkin.repository import TaskCheckinRepository

router = Router(name="task_checkin")
router.message.filter(F.chat.type == "private")


class CheckinDialog(StatesGroup):
    change_details = State()


def _fields(event) -> dict:
    return {
        "title": event.title, "recurrence": event.recurrence,
        "weekdays_mask": event.weekdays_mask, "month_day": event.month_day,
        "event_date": event.event_date, "start_time": event.start_time,
        "end_time": end_time_text(event.start_time, event.duration_min),
        "duration_min": event.duration_min, "remind_before_min": event.remind_before_min,
        "timezone": event.timezone,
    }


async def _answer_no(user_id: int, checkin_id: int, checkins: TaskCheckinRepository,
                     callback: CallbackQuery | None = None, message: Message | None = None) -> None:
    await checkins.mark_answered(user_id, checkin_id, "confirm")
    if callback:
        await callback.answer("Оставляем всё как есть.")
    if message:
        await message.answer("Хорошо, ничего не меняю. Оставляем всё как запланировано.")


@router.callback_query(F.data.regexp(r"^tc:\\d+:(yes|no)$"))
async def checkin_yes_no(callback: CallbackQuery, user: User, state: FSMContext,
                         checkins: TaskCheckinRepository, user_events: UserEventRepository) -> None:
    _, raw_id, choice = (callback.data or "").split(":")
    checkin_id = int(raw_id)
    record = await checkins.get(user.telegram_id, checkin_id)
    if record is None or record.status != "sent":
        await callback.answer("Это уточнение уже закрыто.", show_alert=True)
        return
    event = await user_events.get(user.telegram_id, record.event_id)
    if event is None or event.status != "active":
        await callback.answer("Событие уже изменилось или недоступно.", show_alert=True)
        return
    if choice == "no":
        await _answer_no(user.telegram_id, checkin_id, checkins, callback=callback)
        return

    await state.clear()
    await state.set_state(CheckinDialog.change_details)
    await state.update_data(checkin_id=checkin_id, event_id=event.id)
    await callback.answer()
    await callback.message.answer(
        f"Понял. Что именно поменять с «{event.title}»? "
        "Напиши новую дату и время (ДД.ММ.ГГГГ ЧЧ:ММ) или коротко опиши изменение. "
        "Если передумал — напиши «оставить как есть»."
    )


@router.message(CheckinDialog.change_details, F.text)
async def apply_one_change(message: Message, user: User, state: FSMContext,
                           checkins: TaskCheckinRepository, user_events: UserEventRepository) -> None:
    data = await state.get_data()
    checkin_id, event_id = data.get("checkin_id"), data.get("event_id")
    record = await checkins.get(user.telegram_id, checkin_id) if checkin_id else None
    event = await user_events.get(user.telegram_id, event_id) if event_id else None
    if record is None or record.status != "sent" or event is None or event.status != "active":
        await state.clear()
        await message.answer("Событие уже изменилось. Ничего не менял.")
        return

    parsed = parse_checkin(message.text or "")
    text = (message.text or "").strip()
    if parsed.intent in {CheckinIntent.NO, CheckinIntent.CONFIRM}:
        await _answer_no(user.telegram_id, checkin_id, checkins, message=message)
        await state.clear()
        return
    if parsed.intent is CheckinIntent.CANCEL:
        result = await user_events.set_status(user.telegram_id, event.id, "disabled")
        if result in {"ok", "same"}:
            await checkins.mark_answered(user.telegram_id, checkin_id, "cancel")
            await message.answer(f"Хорошо, «{event.title}» отключено.")
        else:
            await message.answer("Не получилось изменить событие. Оно осталось без изменений.")
        await state.clear()
        return
    if parsed.intent is CheckinIntent.DONE and event.recurrence == "none":
        if await user_events.mark_done(event.id):
            await checkins.mark_answered(user.telegram_id, checkin_id, "done")
            await message.answer(f"Отметил «{event.title}» как выполненное.")
        else:
            await message.answer("Не получилось отметить событие. Оно осталось без изменений.")
        await state.clear()
        return

    try:
        local_dt = datetime.strptime(text, "%d.%m.%Y %H:%M")
        zone = ZoneInfo(event.timezone)
        local_dt = local_dt.replace(tzinfo=zone)
        # Отсекаем несуществующее локальное время в момент весеннего перехода DST.
        roundtrip = datetime.fromtimestamp(local_dt.timestamp(), zone)
        if roundtrip.replace(tzinfo=None) != local_dt.replace(tzinfo=None):
            raise ValueError("Несуществующее локальное время")
    except (ValueError, ZoneInfoNotFoundError):
        await message.answer(
            "Не смог однозначно применить изменение, поэтому ничего не менял. "
            "Для переноса укажи дату и время так: 08.12.2026 17:30."
        )
        await checkins.mark_answered(user.telegram_id, checkin_id, "unclear")
        await state.clear()
        return

    if local_dt.timestamp() <= datetime.now(ZoneInfo(event.timezone)).timestamp():
        await message.answer("Это время уже прошло. Событие не менял.")
        await checkins.mark_answered(user.telegram_id, checkin_id, "unclear")
        await state.clear()
        return
    if event.recurrence != "none":
        await message.answer("Автоматический перенос пока доступен только для разовых событий. Ничего не менял.")
        await checkins.mark_answered(user.telegram_id, checkin_id, "unclear")
        await state.clear()
        return

    fields = _fields(event)
    fields["event_date"] = local_dt.date().isoformat()
    fields["start_time"] = local_dt.strftime("%H:%M")
    fields["end_time"] = end_time_text(fields["start_time"], fields["duration_min"])
    if await user_events.update(user.telegram_id, event.id, fields):
        await checkins.mark_answered(user.telegram_id, checkin_id, "reschedule")
        await message.answer(f"Готово, перенёс «{event.title}» на {local_dt:%d.%m.%Y в %H:%M}.")
    else:
        await message.answer("Не удалось сохранить перенос. Событие осталось без изменений.")
    await state.clear()


@router.message(CheckinDialog.change_details)
async def change_details_non_text(message: Message, state: FSMContext) -> None:
    await message.answer("Нужно описать изменение текстом. Если ничего менять не нужно — напиши «нет».")
    await state.clear()


@router.message(F.text)
async def handle_natural_reply(message: Message, user: User, state: FSMContext,
                               checkins: TaskCheckinRepository, user_events: UserEventRepository):
    if await state.get_state() is not None:
        return
    record = await checkins.latest_sent(user.telegram_id)
    if record is None:
        from aiogram.dispatcher.event.bases import UNHANDLED
        return UNHANDLED

    parsed = parse_checkin(message.text or "")
    if parsed.intent is CheckinIntent.UNCLEAR:
        from aiogram.dispatcher.event.bases import UNHANDLED
        return UNHANDLED
    event = await user_events.get(user.telegram_id, record.event_id)
    if event is None or event.status != "active":
        from aiogram.dispatcher.event.bases import UNHANDLED
        return UNHANDLED
    if parsed.intent in {CheckinIntent.NO, CheckinIntent.CONFIRM}:
        await _answer_no(user.telegram_id, record.id, checkins, message=message)
        return
    if parsed.intent is CheckinIntent.YES:
        await state.set_state(CheckinDialog.change_details)
        await state.update_data(checkin_id=record.id, event_id=event.id)
        await message.answer(f"Хорошо, что именно изменить в «{event.title}»?")
        return
    if parsed.intent is CheckinIntent.CANCEL:
        await user_events.set_status(user.telegram_id, event.id, "disabled")
        await checkins.mark_answered(user.telegram_id, record.id, "cancel")
        await message.answer(f"Понял, «{event.title}» отключено.")
        return
    if parsed.intent is CheckinIntent.DONE and event.recurrence == "none":
        await user_events.mark_done(event.id)
        await checkins.mark_answered(user.telegram_id, record.id, "done")
        await message.answer(f"Отметил «{event.title}» как выполненное.")
        return
    if parsed.intent is CheckinIntent.RESCHEDULE:
        await state.set_state(CheckinDialog.change_details)
        await state.update_data(checkin_id=record.id, event_id=event.id)
        await message.answer("На какую дату и время перенести? Укажи ДД.ММ.ГГГГ ЧЧ:ММ.")
