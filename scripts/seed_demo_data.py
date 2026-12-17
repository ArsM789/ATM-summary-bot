"""Seed a local SQLite database with repeatable Deylo demo school data.

Example:
  python -m scripts.seed_demo_data --telegram-id 123456789 --database-path data/deylo-demo.db --confirm
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path

from database.database import Database
from config import BASE_DIR
from database.demo_seed import seed_demo_school
from dotenv import load_dotenv


async def _run(database_path: Path, telegram_id: int) -> dict:
    db = Database(database_path)
    await db.connect()
    try:
        return await seed_demo_school(db, telegram_id)
    finally:
        await db.close()


def main() -> int:
    load_dotenv(BASE_DIR / ".env")
    parser = argparse.ArgumentParser(description="Заполнение локальной БД демонстрационными данными Deylo")
    parser.add_argument("--telegram-id", type=int, required=True, help="Telegram ID тестового пользователя")
    parser.add_argument(
        "--database-path", type=Path, required=True,
        help="Явный путь к локальной тестовой БД; production-БД не используйте",
    )
    parser.add_argument(
        "--confirm", action="store_true",
        help="Подтверждение записи demo-профиля и demo-данных в указанную БД",
    )
    args = parser.parse_args()
    if not args.confirm:
        parser.error("Для записи укажите --confirm")
    if os.getenv("APP_ENV", "").strip().lower() != "development":
        parser.error("Демо-заполнитель разрешён только при APP_ENV=development")
    demo_enabled = os.getenv("DEYLO_ENABLE_DEMO_TOOLS", "").strip().lower()
    if demo_enabled not in {"1", "true", "yes", "on"}:
        parser.error("Для заполнения включите DEYLO_ENABLE_DEMO_TOOLS=true")
    if type(args.telegram_id) is not int or not 1 <= args.telegram_id < (1 << 52):
        parser.error("--telegram-id должен быть положительным Telegram ID")

    result = asyncio.run(_run(args.database_path.expanduser().resolve(), args.telegram_id))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
