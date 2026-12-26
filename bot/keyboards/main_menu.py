"""Главное меню (постоянная reply-клавиатура) и кнопка под сводкой."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, WebAppInfo

from bot.keyboards.nav import nav_row

BTN_SUMMARY = "🌤 Сводка"
BTN_LESSONS = "📅 Моё расписание"
BTN_EVENTS = "📅 Мои события"
BTN_SETTINGS = "⚙️ Настройки"
BTN_FEEDBACK = "💬 Сообщить об ошибке / предложить улучшение"
# Старая кнопка из прошлой версии: у существующих пользователей она может оставаться на клавиатуре.
BTN_LEGACY_SCHEDULE = "📅 Расписание"

MENU_TEXTS = frozenset({BTN_SUMMARY, BTN_LESSONS, BTN_EVENTS, BTN_SETTINGS, BTN_FEEDBACK, BTN_LEGACY_SCHEDULE})


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_SUMMARY)],
            [KeyboardButton(text=BTN_LESSONS), KeyboardButton(text=BTN_EVENTS)],
            [KeyboardButton(text=BTN_SETTINGS)],
            [KeyboardButton(text=BTN_FEEDBACK)],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Выбери действие",
    )


def summary_keyboard(app_url: str | None = None) -> InlineKeyboardMarkup:
    """Кнопка открытия расписания показывается только зарегистрированным ученикам."""
    rows: list[list[InlineKeyboardButton]] = []
    if app_url:
        rows.append([
            InlineKeyboardButton(
                text="📱 Посмотреть в приложении",
                web_app=WebAppInfo(url=app_url),
            )
        ])
    rows.append(nav_row())
    return InlineKeyboardMarkup(inline_keyboard=rows)
