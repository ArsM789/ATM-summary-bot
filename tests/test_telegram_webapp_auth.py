from __future__ import annotations

import hashlib
import hmac
import json
import unittest
from urllib.parse import urlencode

from services.telegram_webapp_auth import TelegramInitDataError, validate_telegram_init_data


BOT_TOKEN = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi"


def make_init_data(*, auth_date: int = 1_700_000_000, user: dict | None = None) -> str:
    fields = {
        "auth_date": str(auth_date),
        "query_id": "test-query",
        "user": json.dumps(
            user or {"id": 12345, "first_name": "Test", "username": "tester", "language_code": "ru"},
            separators=(",", ":"),
        ),
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret_key = hmac.new(BOT_TOKEN.encode(), b"WebAppData", hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class TelegramInitDataTests(unittest.TestCase):
    def test_signature_matches_independent_reference_vector(self):
        # Fixed digest computed from Telegram's documented HMAC key derivation.
        data = make_init_data(auth_date=1_700_000_000)
        parsed_hash = dict(part.split("=", 1) for part in data.split("&"))["hash"]
        self.assertEqual(
            parsed_hash,
            "cf4cb6b19d0aad178eb7937e7ba9a5d578dc7ea21cb817398d4f219652c1a079",
        )

    NOW = 1_700_000_100

    def test_valid_init_data_returns_trusted_identity(self):
        identity = validate_telegram_init_data(
            make_init_data(auth_date=self.NOW),
            BOT_TOKEN,
            now_ts=self.NOW,
        )
        self.assertEqual(identity.id, 12345)
        self.assertEqual(identity.first_name, "Test")
        self.assertEqual(identity.username, "tester")
        self.assertEqual(identity.language_code, "ru")

    def test_tampered_data_is_rejected(self):
        data = make_init_data(auth_date=self.NOW).replace("tester", "attacker")
        with self.assertRaises(TelegramInitDataError):
            validate_telegram_init_data(data, BOT_TOKEN, now_ts=self.NOW)

    def test_expired_data_is_rejected(self):
        with self.assertRaises(TelegramInitDataError):
            validate_telegram_init_data(
                make_init_data(auth_date=self.NOW - 3601),
                BOT_TOKEN,
                now_ts=self.NOW,
            )

    def test_future_auth_date_is_rejected(self):
        with self.assertRaises(TelegramInitDataError):
            validate_telegram_init_data(
                make_init_data(auth_date=self.NOW + 31),
                BOT_TOKEN,
                now_ts=self.NOW,
            )

    def test_duplicate_fields_are_rejected(self):
        data = make_init_data(auth_date=self.NOW) + "&auth_date=" + str(self.NOW)
        with self.assertRaises(TelegramInitDataError):
            validate_telegram_init_data(data, BOT_TOKEN, now_ts=self.NOW)

    def test_invalid_telegram_user_id_is_rejected(self):
        invalid_users = [
            {"id": "12345", "first_name": "Test"},
            {"id": 1 << 52, "first_name": "Test"},
        ]
        for user in invalid_users:
            with self.subTest(user=user):
                data = make_init_data(auth_date=self.NOW, user=user)
                with self.assertRaises(TelegramInitDataError):
                    validate_telegram_init_data(data, BOT_TOKEN, now_ts=self.NOW)

    def test_missing_signature_is_rejected(self):
        data = make_init_data(auth_date=self.NOW).split("&hash=", 1)[0]
        with self.assertRaises(TelegramInitDataError):
            validate_telegram_init_data(data, BOT_TOKEN, now_ts=self.NOW)

    def test_oversized_init_data_is_rejected(self):
        with self.assertRaises(TelegramInitDataError):
            validate_telegram_init_data("x" * 16_385, BOT_TOKEN, now_ts=self.NOW)


if __name__ == "__main__":
    unittest.main()
