"""Консервативный разбор коротких ответов на уточнение о событии.

Не пытается угадывать действие по одному неоднозначному «нет» или «потом».
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum


class CheckinIntent(StrEnum):
    CONFIRM = "confirm"
    RESCHEDULE = "reschedule"
    CANCEL = "cancel"
    DONE = "done"
    UNCLEAR = "unclear"


@dataclass(frozen=True, slots=True)
class ParsedCheckin:
    intent: CheckinIntent
    # Время намеренно не извлекается на этом этапе: перенос требует отдельного
    # валидатора даты/времени и подтверждения пользователя.


_PATTERNS: tuple[tuple[CheckinIntent, re.Pattern[str]], ...] = (
    (CheckinIntent.DONE, re.compile(r"\\b(уже сделал|уже сделала|сделал|сделала|готово|выполнено|закончил|закончила)\\b")),
    (CheckinIntent.RESCHEDULE, re.compile(r"\\b(перенеси|перенести|перенос|на другое время|попозже|по позже|передвинь)\\b")),
    (CheckinIntent.CANCEL, re.compile(r"\\b(отмени|отменить|отмена|не актуально|не нужно|не надо)\\b")),
    (CheckinIntent.CONFIRM, re.compile(r"\\b(да|ага|верно|оставляем|всё по плану|все по плану|подтверждаю|актуально)\\b")),
)


def parse_checkin(text: str) -> ParsedCheckin:
    normalized = " ".join(text.casefold().replace("ё", "е").split())
    if not normalized:
        return ParsedCheckin(CheckinIntent.UNCLEAR)

    # Отрицание без явного действия неоднозначно: «нет» может означать и отмену,
    # и перенос. Не трактуем его как отмену автоматически.
    if normalized in {"нет", "неа", "не", "не получится", "планы поменялись"}:
        return ParsedCheckin(CheckinIntent.UNCLEAR)

    matches = [intent for intent, pattern in _PATTERNS if pattern.search(normalized)]
    if len(matches) == 1:
        return ParsedCheckin(matches[0])
    return ParsedCheckin(CheckinIntent.UNCLEAR)
