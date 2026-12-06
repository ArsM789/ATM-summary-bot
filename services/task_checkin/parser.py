"""Нормализация коротких ответов на уточнение о событии."""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class CheckinIntent(str, Enum):
    YES = "yes"
    NO = "no"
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


_DONE = re.compile(r"\b(уже\s+(сделал\w*|выполн\w*|закончил\w*)|готово|выполнено|закончил\w*)\b")
_CANCEL = re.compile(r"\b(отмен\w*|не актуальн\w*|не нужн\w*)\b")
_MOVE = re.compile(r"\b(перенес\w*|перенест\w*|перенос\w*|передвин\w*|сдвин\w*|на другое время|попозже|позже)\b")
# Отрицание действия имеет приоритет над глаголом «перенести».
_NO = re.compile(
    r"^(нет|неа|не|не нужно( ничего)?( менять)?|не надо( ничего)?( менять)?|"
    r"не меняй( ничего)?|ничего не меняй|оставь как есть|оставляем как есть|"
    r"все нормально|все по плану|без изменений|не хочу( ничего)? менять|"
    r"нет не переноси|не переноси|не надо переносить)[.!? ]*$"
)
_YES = re.compile(
    r"^(да|ага|угу)( хочу)?( что то)?( поменять| изменить| перенести)?[.!? ]*$|"
    r"^(давай )?(изменим|поменяем|перенесем|перенесем|хочу изменить|хочу поменять|"
    r"нужно поменять|надо поменять|планы поменялись|есть изменения)[.!? ]*$"
)
_CONFIRM = re.compile(r"\b(все по плану|оставляем|оставь как есть|подтверждаю|актуально|без изменений)\b")


def parse_checkin(text: str) -> ParsedCheckin:
    value = normalize(text)
    if not value:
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
    if _CONFIRM.search(value):
        return ParsedCheckin(CheckinIntent.NO)
    return ParsedCheckin(CheckinIntent.UNCLEAR)
