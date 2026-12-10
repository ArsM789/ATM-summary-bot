"""Намерения из обычного текста: «что надеть», «покажи расписание», «отмена». Чистая функция без aiogram."""
from __future__ import annotations

import re
from enum import Enum

from services.russian_text import lemmatize_words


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

def detect_intent(text: str) -> Intent | None:
    """Определяет раздел по естественной фразе. Короткие «да/нет» без контекста не маршрутизируются."""
    value = normalize(text)
    if not value or len(value.split()) > 20:
        return None
    lemma_value = normalize(lemmatize_words(value))
    forms = tuple(dict.fromkeys((value, lemma_value)))

    if any(form in {normalize(word) for word in CANCEL_WORDS} for form in forms):
        return Intent.CANCEL
    if any(form in _HOME_WORDS for form in forms):
        return Intent.HOME
    if any(form in {"помощь", "help", "справка", "инструкция", "start"} or _has_any_phrase(
        form, ("как пользоваться", "что умеешь", "что ты умеешь", "как это работает", "что ты можешь")
    ) for form in forms):
        return Intent.HELP

    # Команды создания события имеют приоритет над словами «задача», «урок» и т. п.
    if any(any(form.startswith(verb) for verb in _ADD_VERBS) for form in forms) and len(value.split()) >= 2:
        return Intent.ADD_EVENT
    if any(_has_any_phrase(form, NEW_YEAR_PHRASES) for form in forms):
        return Intent.NEW_YEAR
    if any(_has_any_phrase(form, _SUMMARY_PHRASES) or _has_any_marker(form, ("сводк",)) for form in forms):
        return Intent.SUMMARY

    wants_weather = any(_has_any_marker(form, _WEATHER_MARKERS) for form in forms)
    wants_clothing = any(
        _has_any_phrase(form, _CLOTHING_PHRASES) or _has_any_marker(form, _CLOTHING_MARKERS)
        for form in forms
    )
    if wants_weather and wants_clothing:
        return Intent.WEATHER_AND_CLOTHING
    if wants_clothing:
        return Intent.CLOTHING
    if wants_weather:
        return Intent.WEATHER

    if any(_has_any_marker(form, ("событи", "задач", "напомин", "кружок", "кружки", "план")) for form in forms):
        return Intent.EVENTS
    if any(_has_any_marker(form, ("расписан", "урок", "предмет", "заняти")) for form in forms):
        return Intent.LESSONS
    if any(_has_any_marker(form, ("настройк", "часовой пояс", "часовой", "сменить город", "поменять город", "мой город")) for form in forms):
        return Intent.SETTINGS
    if any(_has_any_marker(form, ("ошибк", "баг", "предложени", "отзыв", "жалоб", "не работает", "сломал")) for form in forms):
        return Intent.FEEDBACK
    return None
