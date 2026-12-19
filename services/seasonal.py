
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

def winter_header() -> str:
    return (
        "❄️ <b>Новогодний отсчет!</b> 🎄\n"
        "✨ Пора доставать елку и украшения!"
    )

@dataclass(frozen=True, slots=True)
class NewYearCountdown:
    target: date
    days: int


def is_new_year_season(day: date) -> bool:
    """Новогодний режим: с 1 декабря по 14 января."""
    return (
        (day.month == 12 and day.day >= 1)
        or (day.month == 1 and day.day <= 14)
    )


def next_new_year(day: date) -> date:
    """Ближайшее 1 января, включая текущий день, если сегодня 1 января."""
    if day.month == 1 and day.day == 1:
        return day
    return date(day.year + 1, 1, 1)


def get_new_year_countdown(day: date) -> NewYearCountdown:
    target = next_new_year(day)
    return NewYearCountdown(
        target=target,
        days=(target - day).days,
    )

def format_countdown(countdown: NewYearCountdown) -> str:
    days = countdown.days

    if days < 0:
        raise ValueError("Количество дней не может быть отрицательным")

    if days == 0:
        return "🎆 С Новым годом!"

    last_two = days % 100
    last_digit = days % 10

    if last_digit == 1 and last_two != 11:
        verb = "остался"
        word = "день"

    elif 2 <= last_digit <= 4 and not 12 <= last_two <= 14:
        verb = "осталось"
        word = "дня"

    else:
        verb = "осталось"
        word = "дней"

    return f"{verb} {days} {word}!"