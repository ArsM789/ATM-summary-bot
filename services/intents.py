"""Намерения из обычного текста: «что надеть», «покажи расписание», «отмена». Чистая функция без aiogram."""
from __future__ import annotations

import re
from enum import Enum


class Intent(str, Enum):
    SUMMARY = "summary"
    WEATHER = "weather"
    CLOTHING = "clothing"
    WEATHER_AND_CLOTHING = "weather_and_clothing"
    LESSONS = "lessons"
    EVENTS = "events"
    SETTINGS = "settings"
    FEEDBACK = "feedback"
    HELP = "help"
    HOME = "home"
    CANCEL = "cancel"
    ADD_EVENT = "add_event"
    TASK_CREATE = "task_create"
    TASK_LIST = "task_list"
    TASK_COMPLETE = "task_complete"
    NEW_YEAR = "new_year"


CANCEL_WORDS = frozenset({"отмена", "отменить", "отмена!", "cancel", "стоп", "хватит", "выход", "выйти", "не надо", "не нужно"})
_HOME_WORDS = frozenset({"меню", "главное меню", "в меню", "домой", "в главное меню", "на главную", "главная"})
_ADD_VERBS = ("добавь", "добавить", "создай", "создать", "запиши", "записать", "поставь", "поставить", "напомни", "напомнить",
              "хочу добавить", "хочу создать", "новое событие", "новая задача", "новая встреча",)
NEW_YEAR_PHRASES = (
    "сколько осталось до нового года",
    "сколько дней до нового года",
    "когда новый год",
    "сколько до нового года",
    "обратный отсчет до нового года",
    "обратный отсчет до нг",
    "сколько осталось до нг",
    "сколько дней до нг",
)

def normalize(text: str) -> str:
    """Нижний регистр, ё -> е, без знаков препинания по краям, одиночные пробелы."""
    cleaned = (text or "").lower().replace("ё", "е")
    cleaned = re.sub(r"[^\w\s:.\-/]", " ", cleaned)
    return " ".join(cleaned.split()).strip(" .-")


def is_cancel(text: str) -> bool:
    return normalize(text) in {normalize(w) for w in CANCEL_WORDS}


_SUMMARY_PHRASES = (
    "сводка", "полная сводка", "мой день", "что меня ждет", "что меня ждёт",
    "что сегодня по плану", "план на сегодня", "план на завтра", "что у меня сегодня",
    "что у меня завтра", "покажи мой день",
)
_WEATHER_MARKERS = (
    "погод", "прогноз", "температур", "градус", "осадк", "дожд", "снег", "ветер",
    "мороз", "за окном", "на улице", "тепло ли", "холодно ли", "будет ли тепло",
    "облач", "солнц", "ясно",
)
_CLOTHING_PHRASES = (
    "что надеть", "что одеть", "во что одеться", "как одеться", "как одеваться",
    "в чем выйти", "в чём выйти", "какую одежду", "что выбрать из одежды",
    "что лучше надеть", "как лучше одеться", "что мне надеть", "во что мне одеться",
    "погода и одежда", "одежда на сегодня", "одежда на завтра", "что по одежде", "подобрать одежду",
)
_CLOTHING_MARKERS = ("одеть", "одев",)


def _has_phrase(text: str, phrase: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text, flags=re.UNICODE) is not None


def _has_any_phrase(text: str, phrases: tuple[str, ...]) -> bool:
    return any(_has_phrase(text, phrase) for phrase in phrases)


def _has_any_marker(text: str, markers: tuple[str, ...]) -> bool:
    # Avoid matching the start of unrelated words such as «снегурочка» or «ветеринар».
    inflected = {
        "снег": r"снег(?:а|у|ом|е|и|ов|ами|ах|опад\w*)?",
        "ветер": r"ветер(?:а|у|ом|е|ы|ов|ам|ами|ах)?",
        "план": r"план(?:ы|а|у|ом|е|ов|ам|ами|ах)?",
    }
    for marker in markers:
        pattern = inflected.get(marker, re.escape(marker) + r"\w*")
        if re.search(r"(?<!\w)" + pattern + r"(?!\w)", text, flags=re.UNICODE):
            return True
    return False



TASK_LIST_PHRASES = ("мои задачи", "список задач", "покажи задачи", "покажи мои задачи", "задачи")
_TASK_CREATE_RE = re.compile(
    r"^(?:пожалуйста\s+)?(?:добавь|добавить|создай|создать|запиши|записать)\s+"
    r"(?:мне\s+)?(?:новую\s+)?задач[уи]\b",
    flags=re.UNICODE,
)
_TASK_COMPLETE_RE = re.compile(
    r"\b(?:отметь|заверши|закрой)\s+(?:мне\s+)?задач[уе]\s*#?(\d+)\b",
    flags=re.UNICODE,
)


def extract_task_title(text: str) -> str:
    """Extract a personal-task title from a simple natural-language creation phrase."""
    original = (text or "").strip()
    normalized = original.lower().replace("ё", "е")
    match = _TASK_CREATE_RE.match(normalized)
    return normalized[match.end():].strip(" \t:—-") if match else original


def extract_task_id(text: str) -> int | None:
    match = _TASK_COMPLETE_RE.search(normalize(text))
    return int(match.group(1)) if match else None


def detect_intent(text: str) -> Intent | None:
    """Определяет раздел по естественной фразе. Короткие «да/нет» без контекста не маршрутизируются."""
    value = normalize(text)
    if not value or len(value.split()) > 20:
        return None
    if value in {normalize(word) for word in CANCEL_WORDS}:
        return Intent.CANCEL
    if value in _HOME_WORDS:
        return Intent.HOME
    if value in {"помощь", "help", "справка", "инструкция", "start"} or _has_any_phrase(
        value, ("как пользоваться", "что умеешь", "что ты умеешь", "как это работает", "что ты можешь")
    ):
        return Intent.HELP

    # Explicit personal-task phrases are separate from recurring calendar events.
    if _has_any_phrase(value, TASK_LIST_PHRASES):
        return Intent.TASK_LIST
    if _TASK_COMPLETE_RE.search(value):
        return Intent.TASK_COMPLETE
    if _TASK_CREATE_RE.match(value):
        return Intent.TASK_CREATE

    # Calendar event creation keeps its existing behavior.
    if any(value.startswith(verb) for verb in _ADD_VERBS) and len(value.split()) >= 2:
        return Intent.ADD_EVENT
    if _has_any_phrase(value, NEW_YEAR_PHRASES):
        return Intent.NEW_YEAR
    if _has_any_phrase(value, _SUMMARY_PHRASES) or _has_any_marker(value, ("сводк",)):
        return Intent.SUMMARY

    wants_weather = _has_any_marker(value, _WEATHER_MARKERS)
    wants_clothing = _has_any_phrase(value, _CLOTHING_PHRASES) or _has_any_marker(value, _CLOTHING_MARKERS)
    if wants_weather and wants_clothing:
        return Intent.WEATHER_AND_CLOTHING
    if wants_clothing:
        return Intent.CLOTHING
    if wants_weather:
        return Intent.WEATHER

    if _has_any_marker(value, ("событи", "задач", "напомин", "кружок", "кружки", "план")):
        return Intent.EVENTS
    if _has_any_marker(value, ("расписан", "урок", "предмет", "заняти")):
        return Intent.LESSONS
    if _has_any_marker(value, ("настройк", "часовой пояс", "часовой", "сменить город", "поменять город", "мой город")):
        return Intent.SETTINGS
    if _has_any_marker(value, ("ошибк", "баг", "предложени", "отзыв", "жалоб", "не работает", "сломал")):
        return Intent.FEEDBACK
    return None
