"""Детерминированная политика: когда уместно спросить о разовом событии."""
from __future__ import annotations

from dataclasses import dataclass
from html import escape
from datetime import date, datetime, timezone

from database.models import UserEvent
from services.event_schedule import rule_from_event, start_datetime

UTC = timezone.utc


@dataclass(frozen=True, slots=True)
class CheckinCandidate:
    event: UserEvent
    start: datetime
    occurrence_key: str
    checkin_ts: int


LEAD_SECONDS = 3 * 60 * 60
WINDOW_SECONDS = 15 * 60
MIN_REMAINING_SECONDS = 60 * 60


def occurrence_key_for(event: UserEvent) -> str | None:
    """Канонический идентификатор конкретного разового вхождения."""
    if event.recurrence != "none" or not event.event_date:
        return None
    return f"{event.event_date}T{event.start_time}@{event.timezone}"


def matches_checkin_occurrence(
    event: UserEvent, occurrence_key: str, event_start_ts: int,
) -> bool:
    """Проверяет, что запись уточнения всё ещё относится к текущей версии события."""
    if event.status != "active" or event.recurrence != "none" or not event.event_date:
        return False
    try:
        start = start_datetime(rule_from_event(event), date.fromisoformat(event.event_date))
    except (ValueError, TypeError, KeyError):
        return False
    checkin_ts = int(start.timestamp()) - LEAD_SECONDS
    return (
        occurrence_key_for(event) == occurrence_key
        and int(start.timestamp()) == int(event_start_ts)
        and event.effective_from <= checkin_ts
    )


def checkin_candidate(event: UserEvent, now_ts: float) -> CheckinCandidate | None:
    """MVP ограничен разовыми событиями; повторения требуют отдельного состояния вхождений."""
    if event.status != "active" or event.recurrence != "none" or not event.event_date:
        return None
    try:
        rule = rule_from_event(event)
        start = start_datetime(rule, date.fromisoformat(event.event_date))
    except (ValueError, TypeError, KeyError):
        return None

    start_ts = start.timestamp()
    checkin_ts = int(start_ts - LEAD_SECONDS)
    now_int = int(now_ts)
    if not (checkin_ts <= now_int < checkin_ts + WINDOW_SECONDS):
        return None
    if start_ts - now_ts < MIN_REMAINING_SECONDS:
        return None
    if event.effective_from > checkin_ts:
        return None

    key = occurrence_key_for(event)
    if key is None:
        return None
    return CheckinCandidate(event=event, start=start, occurrence_key=key, checkin_ts=checkin_ts)


def format_checkin_question(candidate: CheckinCandidate) -> str:
    title = escape(candidate.event.title, quote=False)
    return (
        f"У тебя запланировано событие «{title}» на "
        f"{candidate.start:%d.%m} в {candidate.start:%H:%M}. Всё в силе?"
    )
