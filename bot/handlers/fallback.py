"""Страховочные обработчики и естественный ввод. Подключаются последними.

- устаревшая кнопка: короткое уведомление и снятие кнопок с сообщения (чтобы больше не нажимались);
- обычный текст вне сценария: понимаем намерение («что надеть», «расписание», «добавь событие …»)."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.handlers.events import begin_quick_event, show_events_menu
from bot.handlers.feedback import begin_feedback
from bot.handlers.lessons import show_overview
from bot.handlers.settings import show_settings
from bot.handlers.start import hub_text
from bot.handlers.summary import show_summary
from bot.handlers.tasks import send_task_list, create_personal_task, complete_personal_task
from bot.helpers import reply
from bot.keyboards.nav import hub_keyboard, tour_keyboard
from bot.texts import TOUR_PAGES
from bot.ui import ui
from config import Settings
from database.models import User
from database.repositories import ScheduleRepository, UserEventRepository, WeeklyScheduleRepository
from services.intents import Intent, detect_intent, extract_task_id, extract_task_title, normalize
from services.task_service import TaskService
from services.summary_service import SummaryService
from utils.helpers import InFlightGuard
from services.seasonal import (
    get_new_year_countdown,
    format_countdown,
    winter_header,
)
from services.time_service import now_in

router = Router(name="fallback")


def _reaction_for_message(text: str, intent: Intent | None) -> str | None:
    """Небольшие реакции только на понятные социальные сигналы и распознанные запросы."""
    value = normalize(text)
    if any(word in value for word in ("спасибо", "благодарю", "выручил")):
        return "👍"
    if value in {"привет", "здравствуй", "здравствуйте", "доброе утро", "добрый день", "добрый вечер"}:
        return "👍"
    if value in {"да", "ага", "ок", "окей", "хорошо", "понял", "понятно"}:
        return "👍"
    if intent is not None:
        return "👍"
    return None


@router.callback_query()
async def stale_callback(callback: CallbackQuery) -> None:
    """Кнопка устарела (сценарий завершён, бот перезапускался) или недоступна этому пользователю."""
    await callback.answer("Эта кнопка уже неактуальна — открой нужный раздел заново.", show_alert=False)
    await ui.strip_keyboard(callback)


@router.message(F.chat.type == ChatType.PRIVATE, F.text, StateFilter(None))
async def natural_text(message: Message, user: User, state: FSMContext, settings: Settings,
                       summaries: SummaryService, guard: InFlightGuard, weekly: WeeklyScheduleRepository,
                       schedules: ScheduleRepository, user_events: UserEventRepository, tasks: TaskService) -> None:
    intent = detect_intent(message.text or "")
    reaction = _reaction_for_message(message.text or "", intent)
    if reaction:
        await ui.react(message, reaction)
    if intent is Intent.SUMMARY:
        await show_summary(message, user, summaries, guard, fresh=True)
    elif intent in (Intent.WEATHER, Intent.CLOTHING, Intent.WEATHER_AND_CLOTHING):
        mode = {
            Intent.WEATHER: "weather",
            Intent.CLOTHING: "clothing",
            Intent.WEATHER_AND_CLOTHING: "both",
        }[intent]
        result = await summaries.build_weather(user, mode)
        await reply(message, result.text, reply_markup=hub_keyboard(), fresh=True)
    elif intent is Intent.LESSONS:
        await show_overview(message, user, weekly, fresh=True)
    elif intent is Intent.TASK_LIST:
        await send_task_list(message, user.telegram_id, tasks)
    elif intent is Intent.TASK_CREATE:
        title = extract_task_title(message.text or "")
        if not title:
            await reply(message, "Как назвать задачу? Напиши, например: «добавь задачу подготовить доклад».", reply_markup=hub_keyboard(), fresh=True)
        else:
            await create_personal_task(message, user.telegram_id, tasks, title, source="ai")
    elif intent is Intent.TASK_COMPLETE:
        task_id = extract_task_id(message.text or "")
        if task_id is None:
            await reply(message, "Не нашёл номер задачи. Пример: «отметь задачу 12 выполненной».", reply_markup=hub_keyboard(), fresh=True)
        else:
            await complete_personal_task(message, user.telegram_id, tasks, task_id)
    elif intent is Intent.EVENTS:
        await show_events_menu(message, user, user_events, settings, fresh=True)
    elif intent is Intent.SETTINGS:
        await show_settings(message, user, schedules, fresh=True)
    elif intent is Intent.FEEDBACK:
        await begin_feedback(message, state, fresh=True)
    elif intent is Intent.HELP:
        await reply(message, TOUR_PAGES[0], reply_markup=tour_keyboard(0), fresh=True, dialog=True)
    elif intent in (Intent.HOME, Intent.CANCEL):
        await reply(message, hub_text(user), reply_markup=hub_keyboard(), fresh=True, dialog=True)
    elif intent is Intent.NEW_YEAR:
        today = now_in(user.timezone).date()
        countdown = get_new_year_countdown(today)

        text = (
            f"{winter_header()}\n\n"
            f"<b>{format_countdown(countdown)}</b>\n\n"
            "✨ Новый год уже близко!"
        )

        await reply(message, text, reply_markup=hub_keyboard(), fresh=True)
    elif intent is Intent.ADD_EVENT:
        await begin_quick_event(message, user, state, user_events, settings, message.text or "")
    else:
        await reply(message, "Не удалось определить запрос. Выбери раздел в меню или уточни, что нужно сделать. "
                             "Например: «что надеть», «покажи расписание» или «добавь событие».\n\n"
                             + hub_text(user), reply_markup=hub_keyboard(), fresh=True)
