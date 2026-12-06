"""Нормализация коротких ответов на уточнение о событии."""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class CheckinIntent(str, Enum):
    YES = "yes"                 # да: хочу что-то изменить
    NO = "no"                   # нет: оставить событие как есть
    CONFIRM = "confirm"         # подтверждение без изменения
    RESCHEDULE = "reschedule"   # явная просьба перенести
    CANCEL = "cancel"           # явная отмена
    DONE = "done"               # уже выполнено
    UNCLEAR = "unclear"


@dataclass(frozen=True, slots=True)
class ParsedCheckin:
    intent: CheckinIntent


def normalize(text: str) -> str:
    text = text.casefold().replace("ё", "е").replace("—", " ").replace("-", " ")
    return " ".join(re.sub(r"[^\w\s:./]", " ", text, flags=re.UNICODE).split())


# Фразы проверяются от более конкретных к более общим. Никаких substring-проверок:
# «не хочу переносить» не должно сработать как «перенести».
_DONE = re.compile(r"\b(уже\s+(сделал\w*|выполн\w*|закончил\w*)|готово|выполнено|закончил\w*)\b")
_CANCEL = re.compile(r"\b(отмен\w*|не актуальн\w*|не нужн\w*|не надо)\b")
_MOVE = re.compile(r"\b(перенес\w*|перенест\w*|перенос\w*|передвин\w*|сдвин\w*|на другое время|попозже|позже)\b")
_NO = re.compile(r"^(нет|неа|не|не нужно|не надо|не меняй|ничего не меняй|оставь как есть|все нормально|все нормально|все по плану|без изменений|не меняется|не меняем)[.!? ]*$")
_YES = re.compile(r"^(да|ага|угу|хочу|давай|изменить|поменять|нужно поменять|надо поменять|планы поменялись|есть изменения|да,? поменять)[.!? ]*$")
_CONFIRM = re.compile(r"\b(все по плану|оставляем|оставь как есть|подтверждаю|актуально|без изменений)\b")


def parse_checkin(text: str) -> ParsedCheckin:
    value = normalize(text)
    if not value:
        return ParsedCheckin(CheckinIntent.UNCLEAR)
    if _DONE.search(value):
        return ParsedCheckin(CheckinIntent.DONE)
    if _CANCEL.search(value):
        return ParsedCheckin(CheckinIntent.CANCEL)
    if _MOVE.search(value):
        return ParsedCheckin(CheckinIntent.RESCHEDULE)
    if _NO.fullmatch(value):
        return ParsedCheckin(CheckinIntent.NO)
    if _YES.fullmatch(value):
        return ParsedCheckin(CheckinIntent.YES)
    if _CONFIRM.search(value):
        return ParsedCheckin(CheckinIntent.NO)
    return ParsedCheckin(CheckinIntent.UNCLEAR)
