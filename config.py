"""Конфигурация приложения: читается из переменных окружения (.env)."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

_TOKEN_RE = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class ConfigError(RuntimeError):
    """Ошибка конфигурации — выводится пользователю при запуске."""


@dataclass(frozen=True)
class Settings:
    bot_token: str
    bot_name: str
    default_city: str
    default_latitude: float
    default_longitude: float
    default_timezone: str
    default_send_time: str
    default_evening_time: str
    admin_id: int | None
    broadcast_rate: float
    max_user_events: int
    database_path: Path
    weather_cache_ttl: int
    weather_timeout: float
    weather_retries: int
    log_level: str
    custom_emoji: dict[str, str]
    app_environment: str = "development"
    enable_demo_tools: bool = False
    miniapp_url: str = "https://arsm789.github.io/deylo-frontend-/"


def is_admin(user_id: int | None, admin_id: int | None) -> bool:
    """Единая серверная проверка прав администратора. Без ADMIN_ID администратора нет ни у кого."""
    return admin_id is not None and user_id is not None and user_id == admin_id


def _get_float(name: str, default: float, lo: float, hi: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw.replace(",", "."))
    except ValueError as exc:
        raise ConfigError(f"{name} должно быть числом, получено: {raw!r}") from exc
    if not lo <= value <= hi:
        raise ConfigError(f"{name} должно быть в диапазоне {lo}..{hi}, получено: {value}")
    return value


def _get_int(name: str, default: int, lo: int, hi: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} должно быть целым числом, получено: {raw!r}") from exc
    if not lo <= value <= hi:
        raise ConfigError(f"{name} должно быть в диапазоне {lo}..{hi}, получено: {value}")
    return value


def _parse_admin_id(raw: str) -> int | None:
    raw = raw.strip()
    if not raw:
        return None
    if not raw.lstrip("-").isdigit() or int(raw) <= 0:
        raise ConfigError("ADMIN_ID должен быть положительным числом — ваш Telegram ID (узнать: @userinfobot)")
    return int(raw)


DEFAULT_MAX_USER_EVENTS = 10


def _parse_max_events(raw: str) -> int:
    """MAX_USER_EVENTS: максимум АКТИВНЫХ событий на пользователя. Пусто/нет переменной -> 10."""
    raw = raw.strip()
    if not raw:
        return DEFAULT_MAX_USER_EVENTS
    if not raw.isascii() or not raw.isdigit() or int(raw) < 1:
        raise ConfigError(f"MAX_USER_EVENTS должен быть положительным целым числом, получено: {raw!r}")
    return int(raw)


def _parse_custom_emoji(raw: str) -> dict[str, str]:
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"CUSTOM_EMOJI_IDS должно быть корректным JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError("CUSTOM_EMOJI_IDS должно быть JSON-объектом {\"ключ\": \"id\"}")
    result: dict[str, str] = {}
    for key, value in data.items():
        value = str(value)
        if not value.isdigit():
            raise ConfigError(f"CUSTOM_EMOJI_IDS[{key!r}]: id должен состоять из цифр")
        result[str(key)] = value
    return result


def load_settings() -> Settings:
    load_dotenv(BASE_DIR / ".env")

    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise ConfigError(
            "Не задан BOT_TOKEN. Создайте файл .env (cp .env.example .env) и впишите токен от @BotFather."
        )
    if not _TOKEN_RE.match(token):
        raise ConfigError("BOT_TOKEN выглядит некорректно. Проверьте, что скопировали токен целиком.")

    timezone = os.getenv("DEFAULT_TIMEZONE", "Europe/Moscow").strip()
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError(f"DEFAULT_TIMEZONE: неизвестный часовой пояс {timezone!r}") from exc

    send_time = os.getenv("DEFAULT_SEND_TIME", "07:00").strip()
    if not _TIME_RE.match(send_time):
        raise ConfigError("DEFAULT_SEND_TIME должно быть в формате ЧЧ:ММ, например 07:00")
    evening_time = os.getenv("DEFAULT_EVENING_SEND_TIME", "18:00").strip()
    if not _TIME_RE.match(evening_time):
        raise ConfigError("DEFAULT_EVENING_SEND_TIME должно быть в формате ЧЧ:ММ, например 18:00")

    db_path = Path(os.getenv("DATABASE_PATH", "data/atm_morning.db").strip())
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path

    app_environment = os.getenv("APP_ENV", "development").strip().lower()
    if app_environment not in {"development", "test", "production"}:
        raise ConfigError("APP_ENV должен быть development, test или production")
    demo_raw = os.getenv("DEYLO_ENABLE_DEMO_TOOLS", "false").strip().lower()
    if demo_raw not in {"1", "true", "yes", "on", "0", "false", "no", "off", ""}:
        raise ConfigError("DEYLO_ENABLE_DEMO_TOOLS должен быть true или false")
    enable_demo_tools = demo_raw in {"1", "true", "yes", "on"}
    if enable_demo_tools and app_environment != "development":
        raise ConfigError("Демо-инструменты разрешены только при APP_ENV=development")

    return Settings(
        bot_token=token,
        bot_name=os.getenv("BOT_NAME", "Deylo").strip() or "Deylo",
        default_city=os.getenv("DEFAULT_CITY", "Казань").strip() or "Казань",
        default_latitude=_get_float("DEFAULT_LATITUDE", 55.7887, -90, 90),
        default_longitude=_get_float("DEFAULT_LONGITUDE", 49.1221, -180, 180),
        default_timezone=timezone,
        default_send_time=send_time,
        default_evening_time=evening_time,
        admin_id=_parse_admin_id(os.getenv("ADMIN_ID", "")),
        broadcast_rate=_get_float("BROADCAST_RATE", 15, 1, 28),
        max_user_events=_parse_max_events(os.getenv("MAX_USER_EVENTS", "")),
        database_path=db_path,
        weather_cache_ttl=_get_int("WEATHER_CACHE_TTL", 600, 0, 3600),
        weather_timeout=_get_float("WEATHER_TIMEOUT", 10, 2, 60),
        weather_retries=_get_int("WEATHER_RETRIES", 2, 0, 5),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper(),
        custom_emoji=_parse_custom_emoji(os.getenv("CUSTOM_EMOJI_IDS", "")),
        app_environment=app_environment,
        enable_demo_tools=enable_demo_tools,
        miniapp_url=os.getenv("MINIAPP_URL", "https://arsm789.github.io/deylo-frontend-/").strip(),
    )
