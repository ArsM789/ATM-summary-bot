"""Короткий диалог по уточнению разового события."""
from __future__ import annotations

from datetime import datetime
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram import F, Router
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.ui import ui
from database.models import User
from database.repositories import UserEventRepository
from services.event_schedule import end_time_text
from services.task_checkin.parser import CheckinIntent, parse_checkin
from services.task_checkin.policy import matches_checkin_occurrence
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


def _record_matches(record, event) -> bool:
    return (
        record is not None
        and event is not None
        and record.event_start_ts > int(time.time())
        and matches_checkin_occurrence(event, record.occurrence_key, record.event_start_ts)
    )


async def _retire_prompt(message: Message, record) -> None:
    """Удаляет сохранённый вопрос check-in после однозначно обработанного ответа."""
    if record is not None and record.message_id:
        await ui.retire(message.bot, message.chat.id, record.message_id)


async def _answer_no(
    user_id: int, checkin_id: int, checkins: TaskCheckinRepository,
    callback: CallbackQuery | None = None, message: Message | None = None, dialog: bool = False,
    prompt_message_id: int | None = None,
) -> bool:
    updated = await checkins.mark_answered(user_id, checkin_id, "confirm")
    if not updated:
        if callback:
            await callback.answer("Это уточнение уже закрыто.", show_alert=True)
        if message:
            await ui.show(message, "Это уточнение уже закрыто. Событие не изменено.", dialog=dialog)
        return False
    if callback:
        await callback.answer("Оставляем всё как есть.")
        if callback.message:
            await ui.retire(callback.bot, callback.message.chat.id, callback.message.message_id)
    if message:
        await ui.show(message, "Хорошо, ничего не меняю. Оставляем всё как запланировано.", dialog=dialog)
        if prompt_message_id and not dialog:
            await ui.retire(message.bot, message.chat.id, prompt_message_id)
    return True


def _localize_unambiguous(value: datetime, zone: ZoneInfo) -> datetime:
    """Не принимает несуществующее или неоднозначное локальное время при переходе DST."""
    timestamps: set[float] = set()
    for fold in (0, 1):
        candidate = value.replace(tzinfo=zone, fold=fold)
        roundtrip = datetime.fromtimestamp(candidate.timestamp(), zone).replace(tzinfo=None)
        if roundtrip == value:
            timestamps.add(candidate.timestamp())
    if not timestamps:
        raise ValueError("Несуществующее локальное время")
    if len(timestamps) > 1:
        raise ValueError("Неоднозначное локальное время")
    return datetime.fromtimestamp(next(iter(timestamps)), zone)


async def _close_stale(
    user_id: int, checkin_id: int, checkins: TaskCheckinRepository,
    state: FSMContext, message: Message | None = None, callback: CallbackQuery | None = None,
) -> None:
    await checkins.expire_sent(user_id, checkin_id)
    await state.clear()
    if callback:
        await callback.answer("Событие уже изменилось. Это уточнение закрыто.", show_alert=True)
        if callback.message:
            await ui.retire(callback.bot, callback.message.chat.id, callback.message.message_id)
    if message:
        await ui.show(message, "Событие уже изменилось. Ничего не менял.", dialog=True)


@router.callback_query(F.data.regexp(r"^tc:\d+:(yes|no)$"))
async def checkin_yes_no(
    callback: CallbackQuery, user: User, state: FSMContext,
    checkins: TaskCheckinRepository, user_events: UserEventRepository,
) -> None:
    _, raw_id, choice = (callback.data or "").split(":")
    checkin_id = int(raw_id)
    record = await checkins.get(user.telegram_id, checkin_id)
    if record is None or record.status != "sent":
        await callback.answer("Это уточнение уже закрыто.", show_alert=True)
        return
    event = await user_events.get(user.telegram_id, record.event_id)
    if not _record_matches(record, event):
        await _close_stale(user.telegram_id, checkin_id, checkins, state, callback=callback)
        return
    if choice == "no":
        await state.clear()
        await _answer_no(user.telegram_id, checkin_id, checkins, callback=callback)
        return

    await state.clear()
    await state.set_state(CheckinDialog.change_details)
    await state.update_data(
        checkin_id=checkin_id, event_id=event.id,
        occurrence_key=record.occurrence_key, event_effective_from=event.effective_from,
    )
    await callback.answer()
    if callback.message:
        await ui.show(
            callback,
            f"Понял. Что именно поменять с «{event.title}»? "
            "Для переноса укажи новую дату и время строго в формате ДД.ММ.ГГГГ ЧЧ:ММ. "
            "Если передумал — напиши «оставить как есть»."
        )
        await ui.retire(callback.bot, callback.message.chat.id, callback.message.message_id)


@router.message(CheckinDialog.change_details, F.text)
async def apply_one_change(
    message: Message, user: User, state: FSMContext,
    checkins: TaskCheckinRepository, user_events: UserEventRepository,
) -> None:
    data = await state.get_data()
    checkin_id, event_id = data.get("checkin_id"), data.get("event_id")
    record = await checkins.get(user.telegram_id, checkin_id) if checkin_id else None
    event = await user_events.get(user.telegram_id, event_id) if event_id else None
    snapshot_matches = (
        record is not None
        and data.get("occurrence_key") == record.occurrence_key
        and event is not None
        and data.get("event_effective_from") == event.effective_from
    )
    if record is None or record.status != "sent" or not snapshot_matches or not _record_matches(record, event):
        if record is not None and record.status == "sent":
            await _close_stale(user.telegram_id, checkin_id, checkins, state, message=message)
        else:
            await state.clear()
            await ui.show(message, "Это уточнение уже закрыто. Ничего не менял.", dialog=True)
        return

    parsed = parse_checkin(message.text or "")
    text = (message.text or "").strip()
    if parsed.intent in {CheckinIntent.NO, CheckinIntent.CONFIRM}:
        await _answer_no(user.telegram_id, checkin_id, checkins, message=message, dialog=True,
                         prompt_message_id=record.message_id)
        await state.clear()
        return
    if parsed.intent is CheckinIntent.CANCEL:
        changed = await user_events.set_status_from_checkin(
            user.telegram_id, event.id, "disabled", expected_effective_from=event.effective_from,
            expected_event_date=event.event_date, expected_start_time=event.start_time,
            expected_timezone=event.timezone,
        )
        if changed:
            await checkins.mark_answered(user.telegram_id, checkin_id, "cancel")
            await ui.show(message, f"Хорошо, «{event.title}» отключено.", dialog=True)
        else:
            await ui.show(message, "Событие успело измениться. Ничего не менял.", dialog=True)
        await state.clear()
        return
    if parsed.intent is CheckinIntent.DONE and event.recurrence == "none":
        changed = await user_events.set_status_from_checkin(
            user.telegram_id, event.id, "done", expected_effective_from=event.effective_from,
            expected_event_date=event.event_date, expected_start_time=event.start_time,
            expected_timezone=event.timezone,
        )
        if changed:
            await checkins.mark_answered(user.telegram_id, checkin_id, "done")
            await ui.show(message, f"Отметил «{event.title}» как выполненное.", dialog=True)
        else:
            await ui.show(message,"Событие успело измениться. Ничего не менял.", dialog=True)
        await state.clear()
        return

    try:
        naive_dt = datetime.strptime(text, "%d.%m.%Y %H:%M")
        zone = ZoneInfo(event.timezone)
        local_dt = _localize_unambiguous(naive_dt, zone)
    except (ValueError, ZoneInfoNotFoundError):
        await ui.show(message,
            "Не смог однозначно применить перенос. Ничего не менял. "
            "Укажи дату и время строго так: 08.12.2026 17:30.",
            dialog=True,
        )
        await checkins.mark_answered(user.telegram_id, checkin_id, "unclear")
        await state.clear()
        return

    now_ts = time.time()
    if local_dt.timestamp() <= now_ts:
        await ui.show(message, "Это время уже прошло. Событие не менял.", dialog=True)
        await checkins.mark_answered(user.telegram_id, checkin_id, "unclear")
        await state.clear()
        return
    if event.recurrence != "none":
        await ui.show(message, "Автоматический перенос доступен только для разовых событий. Ничего не менял.", dialog=True)
        await checkins.mark_answered(user.telegram_id, checkin_id, "unclear")
        await state.clear()
        return

    fields = _fields(event)
    fields["event_date"] = local_dt.date().isoformat()
    fields["start_time"] = local_dt.strftime("%H:%M")
    fields["end_time"] = end_time_text(fields["start_time"], fields["duration_min"])
    changed = await user_events.update_from_checkin(
        user.telegram_id, event.id, fields, expected_effective_from=event.effective_from,
        expected_event_date=event.event_date, expected_start_time=event.start_time,
        expected_timezone=event.timezone,
    )
    if changed:
        await checkins.mark_answered(user.telegram_id, checkin_id, "reschedule")
        await ui.show(message, f"Готово, перенёс «{event.title}» на {local_dt:%d.%m.%Y в %H:%M}.", dialog=True)
    else:
        await ui.show(message, "Событие успело измениться. Перенос не применён.", dialog=True)
    await state.clear()


@router.message(CheckinDialog.change_details)
async def change_details_non_text(message: Message, state: FSMContext) -> None:
    await ui.show(message, "Нужно указать новую дату и время текстом. Если ничего менять не нужно — напиши «нет».", dialog=True)
    await state.clear()


@router.message(F.text)
async def handle_natural_reply(
    message: Message, user: User, state: FSMContext,
    checkins: TaskCheckinRepository, user_events: UserEventRepository,
):
    if await state.get_state() is not None:
        return UNHANDLED
    record = await checkins.latest_sent(user.telegram_id)
    if record is None:
        return UNHANDLED

    event = await user_events.get(user.telegram_id, record.event_id)
    if not _record_matches(record, event):
        await checkins.expire_sent(user.telegram_id, record.id)
        return UNHANDLED

    parsed = parse_checkin(message.text or "")
    if parsed.intent is CheckinIntent.UNCLEAR:
        return UNHANDLED
    if parsed.intent in {CheckinIntent.NO, CheckinIntent.CONFIRM}:
        await _answer_no(user.telegram_id, record.id, checkins, message=message,
                         prompt_message_id=record.message_id)
        return
    if parsed.intent is CheckinIntent.YES or parsed.intent is CheckinIntent.RESCHEDULE:
        await state.set_state(CheckinDialog.change_details)
        await state.update_data(
            checkin_id=record.id, event_id=event.id,
            occurrence_key=record.occurrence_key, event_effective_from=event.effective_from,
        )
        await ui.react(message, "👍")
        await ui.show(
            message,
            f"Хорошо, что именно поменять в «{event.title}»? "
            "Для переноса укажи новую дату и время строго в формате ДД.ММ.ГГГГ ЧЧ:ММ.",
            fresh=True,
            dialog=True,
        )
        await _retire_prompt(message, record)
        return
    if parsed.intent is CheckinIntent.CANCEL:
        changed = await user_events.set_status_from_checkin(
            user.telegram_id, event.id, "disabled", expected_effective_from=event.effective_from,
            expected_event_date=event.event_date, expected_start_time=event.start_time,
            expected_timezone=event.timezone,
        )
        if changed:
            await checkins.mark_answered(user.telegram_id, record.id, "cancel")
            await message.answer(f"Понял, «{event.title}» отключено.")
            await _retire_prompt(message, record)
        else:
            await message.answer("Событие успело измениться. Ничего не менял.")
        return
    if parsed.intent is CheckinIntent.DONE and event.recurrence == "none":
        changed = await user_events.set_status_from_checkin(
            user.telegram_id, event.id, "done", expected_effective_from=event.effective_from,
            expected_event_date=event.event_date, expected_start_time=event.start_time,
            expected_timezone=event.timezone,
        )
        if changed:
            await checkins.mark_answered(user.telegram_id, record.id, "done")
            await message.answer(f"Отметил «{event.title}» как выполненное.")
            await _retire_prompt(message, record)
        else:
            await message.answer("Событие успело измениться. Ничего не менял.")
        return
    return UNHANDLED
