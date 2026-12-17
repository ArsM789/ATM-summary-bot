# Deylo — Telegram Morning Assistant

Персональный Telegram-бот с утренними и вечерними сводками, погодой, расписанием, событиями и напоминаниями.

## Возможности

- Персональные утренние и вечерние сводки с учётом часового пояса пользователя.
- Прогноз Open-Meteo и рекомендации по одежде; при недоступности API бот не выдумывает погодные данные.
- Настройка города, часового пояса, расписания уведомлений и учебного расписания.
- Разовые и повторяющиеся события с напоминаниями.
- Проактивное уточнение разового события перед началом: подтверждение, перенос, отключение или отметка о выполнении.
- Обратная связь и административные инструменты.
- SQLite с версионными миграциями, репозиториями и журналом уведомлений.
- Автоматические тесты бизнес-логики, репозиториев и связей между модулями.

## Технологии

- Python 3.12
- aiogram 3.x
- aiosqlite / SQLite
- APScheduler 3.x
- aiohttp
- Open-Meteo API

Версии библиотек ограничены в `requirements.txt`. Для планировщика используется APScheduler 3.x API.

## Установка на macOS

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt

cp .env.example .env
```

Заполните `BOT_TOKEN` в `.env`. При необходимости настройте `ADMIN_ID`, город, координаты, часовой пояс и параметры уведомлений.

## Запуск

```bash
python main.py
```

Остановка — `Ctrl+C`. Бот и планировщик работают только пока запущен процесс; для постоянной работы нужен постоянно работающий сервер или компьютер.

## Проверка

```bash
python -m unittest discover -s tests -v
```

Тесты используют временные SQLite-базы и не требуют реального Telegram-токена. Для ручной проверки бота нужен собственный токен от BotFather.

## Конфигурация

Основные параметры:

| Переменная | Назначение | По умолчанию |
|---|---|---|
| `BOT_TOKEN` | Токен Telegram-бота | обязательно |
| `BOT_NAME` | Отображаемое название | `Deylo` |
| `DEFAULT_CITY` | Город нового пользователя | `Казань` |
| `DEFAULT_TIMEZONE` | Часовой пояс нового пользователя | `Europe/Moscow` |
| `DEFAULT_SEND_TIME` | Утренняя сводка | `07:00` |
| `DEFAULT_EVENING_SEND_TIME` | Вечерняя сводка | `18:00` |
| `ADMIN_ID` | Telegram ID администратора | не задан |
| `MAX_USER_EVENTS` | Лимит активных событий на пользователя | `10` |
| `DATABASE_PATH` | Путь к SQLite-файлу | `data/atm_morning.db` |
| `WEATHER_CACHE_TTL` | Время кэширования погоды, секунд | `600` |
| `WEATHER_TIMEOUT` | Тайм-аут погодного API, секунд | `10` |
| `WEATHER_RETRIES` | Число повторов погодного API | `2` |
| `LOG_LEVEL` | Уровень логирования | `INFO` |

## Важное ограничение task check-in

Telegram Bot API не предоставляет idempotency key для `sendMessage`. Поэтому отправка сообщения и фиксация статуса в SQLite не могут быть одной атомарной операцией. Зависшая резервация `pending` закрывается после lease, а повторная отправка для того же вхождения не выполняется автоматически: это снижает риск дубликатов, но в редком случае аварии между отправкой Telegram-сообщения и записью статуса может потребоваться ручная проверка логов.

Проактивное уточнение сейчас поддерживает только разовые события. Перенос задаётся точным форматом `ДД.ММ.ГГГГ ЧЧ:ММ`; неоднозначное или несуществующее локальное время при переходе DST отклоняется.


## Mini App API (development)

The FastAPI application runs as a separate process and shares the same SQLite database as the Telegram bot.

```bash
uvicorn api.app:app --host 127.0.0.1 --port 8000
```

For production, run behind HTTPS and a reverse proxy. Configure `DATABASE_PATH` to the same persistent SQLite file used by the bot, and set `MINIAPP_ALLOWED_ORIGINS` to the exact comma-separated frontend origins.

Implemented endpoints:
- `POST /api/v1/auth/telegram` — verify Telegram Mini App `initData` and create an API session.
- `GET /api/v1/auth/session`, `POST /api/v1/auth/logout`.
- `GET /api/v1/me`.
- `GET|POST /api/v1/tasks`, `GET|PATCH|DELETE /api/v1/tasks/{task_id}`.

The bot and Mini App use the same personal-task service. In Telegram, use `/task <title>`, `/tasks`, and `/task_done <id>`. Personal tasks are separate from recurring calendar events and class homework.

Interactive API documentation is available at `/docs`. Do not expose the development server directly to the internet; use HTTPS in production.

For local school-data testing, use a separate database and the explicit demo seeder:

```bash
export APP_ENV=development
export DEYLO_ENABLE_DEMO_TOOLS=true
export ADMIN_ID=<your Telegram ID>
export DATABASE_PATH=data/deylo-demo.db
python -m scripts.seed_demo_data --telegram-id <your Telegram ID> --database-path data/deylo-demo.db --confirm
```

The fake dataset is labeled `DEMO — Школа № 12` / `9Д`, contains timetable, homework and private grades, and can be safely refreshed. The bot commands `/school`, `/school_schedule`, `/school_week`, `/homework`, `/homework_done <id>` and `/grades` read the same backend records. Never run the demo seeder against a production database.


See [docs/miniapp-api.md](docs/miniapp-api.md) for the Mini App API contract, auth flow and deployment notes.
