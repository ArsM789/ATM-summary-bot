"""Детерминированная политика: когда уместно спросить о разовом событии."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from database.models import UserEvent
from services.event_schedule import rule_from_event, start_datetime


@dataclass(frozen=True, slots=True)
class CheckinCandidate:
    event: UserEvent
    start: datetime
    occurrence_key: str
    checkin_ts: int


LEAD_SECONDS = 3 * 60 * 60
WINDOW_SECONDS = 15 * 60
MIN_REMAINING_SECONDS = 60 * 60


def checkin_candidate(event: UserEvent, now_ts: float) -> CheckinCandidate | None:
    """Возвращает событие, если его точка уточнения попала в окно прохода.

    MVP намеренно ограничен разовыми событиями. Повторяющееся событие — правило,
    и для него потребуется отдельное состояние на каждое вычисленное вхождение.
    """
    if event.status != "active" or event.recurrence != "none" or not event.event_date:
        return None
    try:
        rule = rule_from_event(event)
        start = start_datetime(rule, datetime.fromisoformat(event.event_date).date())
    except (ValueError, TypeError, KeyError):
        return None

    start_ts = start.timestamp()
    checkin_ts = int(start_ts - LEAD_SECONDS)
    now_int = int(now_ts)
    if not (checkin_ts <= now_int < checkin_ts + WINDOW_SECONDS):
        return None
    if start_ts - now_ts < MIN_REMAINING_SECONDS:
        return None
    # Если событие создали/изменили уже после планового момента вопроса,
    # не задаём устаревший вопрос сразу после изменения.
    if event.effective_from > checkin_ts:
        return None

    return CheckinCandidate(
        event=event,
        start=start,
        occurrence_key=f"{event.event_date}T{event.start_time}@{event.timezone}",
        checkin_ts=checkin_ts,
    )


def format_checkin_question(candidate: CheckinCandidate) -> str:
    return (
        f"У тебя «{candidate.event.title}» {candidate.start:%d.%m} в "
        f"{candidate.start:%H:%M} — оставляем, или планы поменялись?"
    )
