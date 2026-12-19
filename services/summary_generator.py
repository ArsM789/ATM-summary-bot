"""Генератор персональных сводок.

Чистая логика без сети и БД: на вход — пользователь, расписание, время и прогноз,
на выход — готовый HTML для Telegram. Фразы собираются из вариантов (приветствие, погода,
одежда, уроки, концовка) и комбинируются так, чтобы части не противоречили друг другу:
и описание погоды, и советы по одежде строятся от одних и тех же «фактов» и одного
теплового уровня.
"""
from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from database.models import LessonItem, User
from services.clothing_advisor import (
    CORE, EXTRAS, FEET, HANDS, HEAD, LEGS, NECK, OUTER,
    ClothingAdvice, Thermal, WeatherFacts, advise, build_facts,
)
from services.seasonal import (
    get_new_year_countdown,
    is_new_year_season,
    format_countdown,
)
from services.time_service import DayPart, WEEKDAYS_ACC, day_part, format_date, weekday_name
from services.weather_models import WeatherReport, describe_code
from services.schedule_parser import format_day_quote, total_lessons
from utils.formatting import (
    EmojiPack, capitalize_first, esc, fmt_span, fmt_speed, fmt_temp,
    join_ru, lessons_phrase, round_half_up,
)

_PRECIP_OF_KIND = {"drizzle": "rain", "rain": "rain", "snow": "snow", "freezing": "freezing", "thunder": "thunder"}
_PRECIP_WORDS = {
    "rain": ("дождь", "дождя"),
    "snow": ("снег", "снега"),
    "freezing": ("ледяной дождь", "ледяного дождя"),
    "mixed": ("дождь и снег", "дождя и снега"),
    "thunder": ("гроза", "грозы"),
}


@dataclass(frozen=True)
class NextEvent:
    """Ближайшая задача пользователя (из «Мои события»): название и локальное время начала."""

    title: str
    start: datetime


@dataclass(frozen=True)
class SummaryContext:
    user: User
    schedule: Mapping[int, Sequence[LessonItem]]  # расписание ЭТОГО пользователя: 0 = понедельник ... 4 = пятница
    now: datetime                                 # aware, в часовом поясе пользователя
    report: WeatherReport | None                  # None — погоду получить не удалось
    address: str | None = None                    # выбранный вариант обращения (None -> основное имя)
    next_event: NextEvent | None = None           # ближайшая задача на сегодня (показывается утром и днём)


@dataclass(frozen=True)
class Focus:
    """О каком дне и каком окне времени говорит сводка."""

    part: DayPart
    focus_date: date
    is_tomorrow: bool
    window_start: datetime
    window_end: datetime


def _at(d: date, hour: int, like: datetime) -> datetime:
    return datetime.combine(d, time(hour), tzinfo=like.tzinfo)


def resolve_focus(now: datetime) -> Focus:
    part = day_part(now)
    today = now.date()
    midnight = _at(today + timedelta(days=1), 0, now)
    hour_start = now.replace(minute=0, second=0, microsecond=0)

    if part is DayPart.MORNING:
        return Focus(part, today, False, hour_start, min(hour_start + timedelta(hours=10), midnight))
    if part is DayPart.DAY:
        return Focus(part, today, False, hour_start, min(hour_start + timedelta(hours=7), midnight))
    if now.hour < 5:  # глубокая ночь: «завтра» — это уже сегодняшний день
        return Focus(part, today, False, _at(today, 7, now), _at(today, 17, now))
    tomorrow = today + timedelta(days=1)
    return Focus(part, tomorrow, True, _at(tomorrow, 7, now), _at(tomorrow, 17, now))


class SummaryGenerator:
    def __init__(self, emoji: EmojiPack | None = None, rng: random.Random | None = None) -> None:
        self._emo = emoji or EmojiPack()
        self._rng = rng or random.Random()
        self._last: dict[tuple[int, str], int] = {}  # чтобы не повторять один вариант подряд

    # ----------------------------- публичный API -----------------------------

    def generate(self, ctx: SummaryContext) -> str:
        """Формирует единую сводку: дата, погода, расписание и ближайшая задача."""
        focus = resolve_focus(ctx.now)
        uid = ctx.user.telegram_id
        name = esc(ctx.address or ctx.user.name)
        greeting = self._greeting(uid, focus.part, name)

        day = focus.focus_date
        if focus.is_tomorrow:
            date_line = f"Завтра, {weekday_name(day)}, {format_date(day)}"
        else:
            date_line = f"{capitalize_first(weekday_name(day))}, {format_date(day)}"

        blocks: list[str] = [greeting, date_line]

        if ctx.report is not None:
            advice = advise(self._facts(ctx.report, focus))
            blocks.append(self._weather_card(uid, ctx, focus, advice))
        else:
            city = esc(ctx.user.city)
            blocks.append(f"Погода сейчас недоступна. Проверь прогноз для города {city} позже.")

        lessons_block, _, _ = self._lessons_block(uid, focus, ctx.schedule)
        blocks.append(lessons_block)
        if ctx.next_event is not None and not focus.is_tomorrow:
            blocks.append(self._event_block(ctx.next_event))
        # Без декоративной концовки: в сводке остаются только полезные данные.

        if is_new_year_season(focus.focus_date):
            countdown = get_new_year_countdown(focus.focus_date)
            if countdown.days == 0:
                blocks.append("🎆 С Новым годом!")
            else:
                blocks.append(f"🎄 До Нового года {format_countdown(countdown)}")

        return "\n\n".join(blocks)

    def generate_weather_only(self, ctx: SummaryContext, mode: str) -> str:
        """Короткий ответ на запрос погоды/одежды без расписания и остальных блоков сводки."""
        if mode not in {"weather", "clothing", "both"}:
            raise ValueError(f"Неизвестный режим погодного ответа: {mode!r}")

        focus = resolve_focus(ctx.now)
        day_label = "Завтра" if focus.is_tomorrow else "Сегодня"
        city = esc(ctx.user.city)
        if ctx.report is None:
            if mode == "clothing":
                return f"Не могу надёжно подобрать одежду: прогноз для {city} сейчас недоступен."
            return f"Погода для {city} сейчас недоступна. Попробуй запросить её немного позже."

        advice = advise(self._facts(ctx.report, focus))
        report = ctx.report
        sky = describe_code(advice.facts.dominant_code)
        forecast = report.day(focus.focus_date)
        headline = capitalize_first(sky.text)
        if forecast is not None:
            headline += f", {fmt_span(forecast.temp_min, forecast.temp_max)}"

        title = {
            "weather": f"Погода · {day_label}",
            "clothing": f"Что надеть · {day_label}",
            "both": f"Погода и одежда · {day_label}",
        }[mode]
        lines = [f"{sky.emoji} <b>{headline}</b>"]

        if mode in {"weather", "both"}:
            details: list[str] = []
            if not focus.is_tomorrow:
                current = report.current
                current_text = f"Сейчас {fmt_temp(current.temp)}"
                if abs(current.apparent - current.temp) >= 2:
                    current_text += f" (ощущается как {fmt_temp(current.apparent)})"
                details.append(current_text)
            facts = advice.facts
            if facts.hours_count and facts.max_wind >= 6:
                wind = f"{self._emo('wind')} ветер {fmt_speed(facts.max_wind)}"
                if facts.max_gust - facts.max_wind >= 4:
                    wind += f" (порывы до {fmt_speed(facts.max_gust)})"
                details.append(wind)
            precip, probability = facts.precip_kind, facts.max_precip_prob
            if precip:
                icon = "❄️" if precip in ("snow", "mixed") else "☔"
                already_in_headline = _PRECIP_OF_KIND.get(sky.kind) == precip
                word = "" if already_in_headline else f"{_PRECIP_WORDS[precip][0]} "
                details.append(
                    f"{icon} {word}до {round_half_up(probability)}%"
                    if probability is not None else f"{icon} {word}".strip()
                )
            elif probability is not None and probability >= 20:
                details.append(f"☔ вероятность осадков до {round_half_up(probability)}%")
            if details:
                lines.append(" · ".join(details))

        if mode in {"clothing", "both"}:
            lines.extend(self._clothing_lines(ctx.user.telegram_id, advice))

        return f"<b>{title}</b> · {city}\n\n<blockquote>" + "\n".join(lines) + "</blockquote>"


    # ----------------------------- выбор вариантов -----------------------------

    def _pick(self, uid: int, key: str, options: Sequence[str]) -> str:
        """Случайный вариант, не совпадающий с прошлым для этого пользователя и ключа."""
        if len(options) == 1:
            return options[0]
        last = self._last.get((uid, key))
        indices = [i for i in range(len(options)) if i != last]
        choice = self._rng.choice(indices)
        self._last[(uid, key)] = choice
        return options[choice]

    # ----------------------------- приветствие -----------------------------

    def _greeting(self, uid: int, part: DayPart, name: str) -> str:
        """Короткое нейтральное приветствие без шуток и навязчивой фамильярности."""
        options = {
            DayPart.MORNING: [
                f"Доброе утро, {name}.",
                f"{name}, доброе утро.",
                f"Хорошего утра, {name}.",
                f"{name}, начинаем день.",
            ],
            DayPart.DAY: [
                f"Добрый день, {name}.",
                f"{name}, добрый день.",
                f"Хорошего дня, {name}.",
            ],
            DayPart.EVENING: [
                f"{name}, добрый вечер.",
                f"Добрый вечер, {name}.",
                f"Хорошего вечера, {name}.",
            ],
            DayPart.NIGHT: [
                f"Доброй ночи, {name}.",
                f"{name}, доброй ночи.",
            ],
        }[part]
        return self._pick(uid, f"greet:{part.value}", options)

    # ----------------------------- данные о погоде -----------------------------

    @staticmethod
    def _facts(report: WeatherReport, focus: Focus) -> WeatherFacts:
        hours = report.hours_between(focus.window_start, focus.window_end)
        return build_facts(hours, report.current)

    @staticmethod
    def _day_word(focus: Focus) -> str:
        return "Завтра" if focus.is_tomorrow else "Сегодня"

    def _weather_card(self, uid: int, ctx: SummaryContext, focus: Focus, advice: ClothingAdvice) -> str:
        """Компактный погодный блок: прогноз, важные условия и рекомендация по одежде."""
        facts = advice.facts
        report = ctx.report
        assert report is not None
        sky = describe_code(facts.dominant_code)
        forecast = report.day(focus.focus_date)

        head = capitalize_first(sky.text)
        if forecast is not None:
            head += f", {fmt_span(forecast.temp_min, forecast.temp_max)}"
        lines = [f"{sky.emoji} <b>{head}</b> · {esc(ctx.user.city)}"]

        details: list[str] = []
        if not focus.is_tomorrow:
            cur = report.current
            now_part = f"Сейчас {fmt_temp(cur.temp)}"
            if abs(cur.apparent - cur.temp) >= 2:
                now_part += f" (ощущается как {fmt_temp(cur.apparent)})"
            details.append(now_part)
        if facts.hours_count and facts.max_wind >= 6:
            wind = f"Ветер {fmt_speed(facts.max_wind)}"
            if facts.max_gust - facts.max_wind >= 4:
                wind += f" (порывы до {fmt_speed(facts.max_gust)})"
            details.append(wind)
        precip, prob = facts.precip_kind, facts.max_precip_prob
        if precip:
            already_in_headline = _PRECIP_OF_KIND.get(sky.kind) == precip
            word = "" if already_in_headline else f"{_PRECIP_WORDS[precip][0]} "
            details.append(f"{word}до {round_half_up(prob)}% осадков" if prob is not None else word.rstrip())
        elif prob is not None and prob >= 20:
            details.append(f"До {round_half_up(prob)}% осадков")
        if details:
            lines.append(" · ".join(details))

        lines.extend(self._clothing_lines(uid, advice, compact=True))
        return "\n".join(lines)

    def _clothing_lines(
        self, uid: int, advice: ClothingAdvice, *, compact: bool = False
    ) -> list[str]:
        """Формирует рекомендации по одежде; для общей сводки использует короткий вариант."""
        o = advice.outfit
        wear = self._short_wear(o, advice.level)
        take = o.texts((EXTRAS,), optional=False)

        if compact:
            lines: list[str] = []
            if wear:
                lines.append(f"Надеть: <b>{join_ru(wear[:3])}</b>")
            if take:
                lines.append(f"Взять: <b>{join_ru(take)}</b>")
            if not lines:
                lines.append("Одежду можно выбрать по погоде.")
            return lines

        maybe = o.texts((OUTER, CORE, LEGS, FEET, HEAD, HANDS, NECK), optional=True)
        maybe_take = o.texts((EXTRAS,), optional=True)
        lines = []
        if wear:
            lines.append(f"Рекомендуем надеть: <b>{join_ru(wear[:4])}</b>")
        if take:
            lines.append(f"Также взять: <b>{join_ru(take)}</b>")
        extra: list[str] = []
        if maybe:
            extra.append("Можно добавить: " + join_ru(maybe[:2]))
        if maybe_take:
            extra.append("При необходимости взять " + join_ru(maybe_take))
        if extra:
            lines.append("; ".join(extra) + ".")
        if o.warnings:
            lines.append(f"Важно: {capitalize_first(o.warnings[0])}")
        if not lines:
            lines.append("Одежду можно выбрать по текущим условиям.")
        return lines

    @staticmethod
    def _short_wear(o, level: Thermal) -> list[str]:
        """Только главное: верхняя одежда, аксессуары и «особая» обувь. Базовые вещи под курткой (кофта, штаны)
        перечислять незачем; в тёплую погоду, когда куртки нет, — сама одежда (футболка, шорты)."""
        items = list(o.texts((OUTER,), optional=False))
        if items:
            items += [it.text for key, it in o.slots[CORE].items() if key == "base" and not it.optional]  # термобельё
        else:
            items += o.texts((CORE,), optional=False)
        if level >= Thermal.WARM:
            items += o.texts((LEGS,), optional=False)
        items += [t for t in o.texts((FEET,), optional=False) if any(w in t for w in ("непромокаем", "зимн", "утепл"))]
        items += o.texts((HEAD, HANDS, NECK), optional=False)
        return items

    @staticmethod
    def _event_block(event: NextEvent) -> str:
        """Ближайшая задача: название и время начала (сразу после расписания уроков)."""
        return f"Ближайшая задача: <b>{esc(event.title)}</b> — {event.start:%H:%M}"

    # ----------------------------- уроки -----------------------------

    def _lessons_block(
        self, uid: int, focus: Focus, schedule: Mapping[int, Sequence[LessonItem]]
    ) -> tuple[str, str, int]:
        """Возвращает блок расписания, режим дня и количество уроков."""
        when = self._day_word(focus)
        weekday_index = focus.focus_date.weekday()

        if weekday_index >= 5:
            return f"{when} выходной — уроков нет.", "weekend", 0

        items = list(schedule.get(weekday_index, ()))
        if not items:
            return (
                f"Расписание на {WEEKDAYS_ACC[weekday_index]} пока не заполнено.",
                "empty", 0,
            )

        total = total_lessons(items)
        lp = lessons_phrase(total)
        head = f"{when} — <b>{lp}</b>:"
        return f"{head}\n{format_day_quote(items)}", "school", total

    # ----------------------------- концовка
    def _closing(self, uid: int, focus: Focus, mode: str, total: int, name: str | None) -> str:
        """Нейтральная короткая концовка в том же тоне, что и сводка."""
        del total, name
        if focus.part is DayPart.MORNING:
            options = ["Хорошего дня.", "Удачного дня.", "Пусть день пройдёт спокойно."]
            if mode == "school":
                options.extend(["Удачных занятий.", "Хорошего дня и занятий."])
            elif mode == "weekend":
                options.extend(["Хорошего выходного.", "Приятного отдыха."])
        elif focus.part is DayPart.DAY:
            options = ["Хорошего продолжения дня.", "Удачного дня.", "Пусть остаток дня пройдёт спокойно."]
        elif focus.part is DayPart.EVENING:
            options = ["Спокойного вечера.", "До завтра.", "Хорошего вечера."]
        else:
            options = ["Спокойной ночи."]
        return self._pick(uid, f"close:{focus.part.value}:{mode}", options)
