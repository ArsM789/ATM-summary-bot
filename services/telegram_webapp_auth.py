"""Server-side validation of Telegram Mini App initData.

The validator intentionally accepts the raw query string from Telegram.WebApp.initData.
Parsed client-side fields must never be used as proof of identity.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl


MAX_INIT_DATA_LENGTH = 16_384
MAX_INIT_DATA_AGE_SECONDS = 60 * 60
MAX_FUTURE_SKEW_SECONDS = 30
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")


class TelegramInitDataError(ValueError):
    """Raised when Telegram Mini App initData is malformed, expired or invalid."""


@dataclass(frozen=True, slots=True)
class TelegramWebAppUser:
    id: int
    first_name: str
    last_name: str | None = None
    username: str | None = None
    language_code: str | None = None


def validate_telegram_init_data(
    init_data: str,
    bot_token: str,
    *,
    now_ts: int | None = None,
    max_age_seconds: int = MAX_INIT_DATA_AGE_SECONDS,
    future_skew_seconds: int = MAX_FUTURE_SKEW_SECONDS,
) -> TelegramWebAppUser:
    """Verify Telegram's HMAC-SHA-256 signature and return the trusted user.

    Uses only the Python standard library. The HMAC key derivation follows Telegram's
    Mini Apps documentation: HMAC_SHA256(key=bot_token, message="WebAppData").
    """
    if not isinstance(init_data, str) or not init_data or len(init_data) > MAX_INIT_DATA_LENGTH:
        raise TelegramInitDataError("Некорректный размер initData")
    if not bot_token:
        raise TelegramInitDataError("На сервере не настроен токен Telegram-бота")
    if max_age_seconds <= 0 or future_skew_seconds < 0:
        raise ValueError("Некорректные параметры проверки времени")

    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True, max_num_fields=64)
    except ValueError as exc:
        raise TelegramInitDataError("Некорректный формат initData") from exc

    values: dict[str, str] = {}
    for key, value in pairs:
        if not key or key in values:
            raise TelegramInitDataError("Повторяющиеся или пустые поля initData")
        values[key] = value

    received_hash = values.get("hash", "")
    if not _HASH_RE.fullmatch(received_hash):
        raise TelegramInitDataError("Отсутствует корректная подпись Telegram")

    data_check_string = "\n".join(
        f"{key}={value}" for key, value in sorted(values.items()) if key != "hash"
    )
    secret_key = hmac.new(
        key=bot_token.encode("utf-8"),
        msg=b"WebAppData",
        digestmod=hashlib.sha256,
    ).digest()
    expected_hash = hmac.new(
        key=secret_key,
        msg=data_check_string.encode("utf-8"),
        digestmod=hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_hash, received_hash):
        raise TelegramInitDataError("Подпись Telegram не прошла проверку")

    raw_auth_date = values.get("auth_date", "")
    if not raw_auth_date.isascii() or not raw_auth_date.isdigit():
        raise TelegramInitDataError("Некорректное время авторизации")
    auth_date = int(raw_auth_date)
    now = int(time.time()) if now_ts is None else int(now_ts)
    if auth_date > now + future_skew_seconds:
        raise TelegramInitDataError("Время авторизации находится в будущем")
    if now - auth_date > max_age_seconds:
        raise TelegramInitDataError("Данные авторизации устарели")

    try:
        user_data = json.loads(values["user"])
    except (KeyError, json.JSONDecodeError, TypeError) as exc:
        raise TelegramInitDataError("В initData отсутствует корректный профиль Telegram") from exc
    if not isinstance(user_data, dict):
        raise TelegramInitDataError("Некорректный профиль Telegram")

    telegram_id = user_data.get("id")
    first_name = user_data.get("first_name")
    if type(telegram_id) is not int or not 1 <= telegram_id < (1 << 52):
        raise TelegramInitDataError("Некорректный Telegram ID")
    if not isinstance(first_name, str) or not first_name.strip() or len(first_name) > 256:
        raise TelegramInitDataError("Некорректное имя пользователя Telegram")

    def optional_text(key: str, limit: int = 256) -> str | None:
        value = user_data.get(key)
        if value is None:
            return None
        if not isinstance(value, str) or len(value) > limit:
            raise TelegramInitDataError(f"Некорректное поле профиля Telegram: {key}")
        value = value.strip()
        return value or None

    return TelegramWebAppUser(
        id=telegram_id,
        first_name=first_name.strip(),
        last_name=optional_text("last_name"),
        username=optional_text("username"),
        language_code=optional_text("language_code", 35),
    )
