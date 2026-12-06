"""Консервативный разбор коротких ответов на уточнение о событии."""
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


_PATTERNS: tuple[tuple[CheckinIntent, re.Pattern[str]], ...] = (
    (CheckinIntent.DONE, re.compile(r"\b(уже сделал|уже сделала|сделал|сделала|готово|выполнено|закончил|закончила)\b")),
    (CheckinIntent.RESCHEDULE, re.compile(r"\b(перенеси|перенести|перенос|на другое время|попозже|позже|передвинь)\b")),
    (CheckinIntent.CANCEL, re.compile(r"\b(отмени|отменить|отмена|не актуально|не нужно|не надо)\b")),
    (CheckinIntent.CONFIRM, re.compile(r"\b(да|ага|верно|оставляем|все по плану|подтверждаю|актуально)\b")),
)


def parse_checkin(text: str) -> ParsedCheckin:
    normalized = " ".join(text.casefold().replace("ё", "е").split())
    if not normalized or normalized in {"нет", "неа", "не", "не получится", "планы поменялись"}:
        return ParsedCheckin(CheckinIntent.UNCLEAR)

    matches = [intent for intent, pattern in _PATTERNS if pattern.search(normalized)]
    return ParsedCheckin(matches[0] if len(matches) == 1 else CheckinIntent.UNCLEAR)
