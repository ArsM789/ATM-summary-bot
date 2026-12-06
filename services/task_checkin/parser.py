"""Rule-based understanding of short Russian replies to event check-ins."""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class CheckinIntent(str, Enum):
    YES = "yes"                 # user wants to change something
    NO = "no"                   # leave the event unchanged
    CONFIRM = "confirm"
    RESCHEDULE = "reschedule"
    CANCEL = "cancel"
    DONE = "done"
    UNCLEAR = "unclear"


@dataclass(frozen=True, slots=True)
class ParsedCheckin:
    intent: CheckinIntent


def normalize(text: str) -> str:
    text = text.casefold().replace("ё", "е").replace("—", " ").replace("-", " ")
    return " ".join(re.sub(r"[^\w\s:./]", " ", text, flags=re.UNICODE).split())


# First detect explicit negation so "не уверен, может перенести" is never treated
# as a definite request to reschedule.
_NEGATIVE_UNCERTAIN = re.compile(r"\b(не уверен\w*|не знаю|сомневаюсь|может быть|наверное)\b")
_NO = re.compile(
    r"^(нет|неа|не|нет все нормально|нет ничего не меняй|нет не переноси|не переноси|"
    r"не надо переносить|не нужно менять|не надо менять|ничего не меняй|"
    r"оставь как есть|оставляем как есть|все нормально|все по плану|"
    r"без изменений|не хочу ничего менять)[.!? ]*$"
)
_YES = re.compile(
    r"^(да|ага|угу|да хочу поменять|да хочу изменить|давай поменяем|давай изменим|"
    r"хочу поменять|хочу изменить|нужно поменять|надо поменять|планы поменялись|"
    r"есть изменения)[.!? ]*$"
)
_DONE = re.compile(r"\b(сделал\w*|сделала\w*|выполнил\w*|выполнила\w*|готово|закончил\w*|закончила\w*)\b")
_CANCEL = re.compile(r"\b(отмен\w*|не актуальн\w*|не нужн\w*)\b")
_MOVE = re.compile(r"\b(перенес\w*|перенест\w*|перенос\w*|передвин\w*|сдвин\w*|на другое время|попозже|позже)\b")


def parse_checkin(text: str) -> ParsedCheckin:
    value = normalize(text)
    if not value:
        return ParsedCheckin(CheckinIntent.UNCLEAR)
    if _NEGATIVE_UNCERTAIN.search(value):
        return ParsedCheckin(CheckinIntent.UNCLEAR)
    if _NO.fullmatch(value):
        return ParsedCheckin(CheckinIntent.NO)
    if _DONE.search(value):
        return ParsedCheckin(CheckinIntent.DONE)
    if _CANCEL.search(value):
        return ParsedCheckin(CheckinIntent.CANCEL)
    if _MOVE.search(value):
        return ParsedCheckin(CheckinIntent.RESCHEDULE)
    if _YES.fullmatch(value):
        return ParsedCheckin(CheckinIntent.YES)
    return ParsedCheckin(CheckinIntent.UNCLEAR)
