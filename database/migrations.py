"""Версионные миграции SQLite (PRAGMA user_version).

Версия 1 — исходная схема (database/schema.py, CREATE TABLE IF NOT EXISTS).
Дальше каждая миграция применяется один раз, в транзакции, и только добавляет:
новые таблицы/колонки/индексы. Старые таблицы и данные не удаляются.
Перед миграцией существующей базы делается копия файла (<имя>.v<версия>.bak).
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
from pathlib import Path

import aiosqlite

logger = logging.getLogger(__name__)

LATEST_VERSION = 13
EVENING_TIME = "18:00"  # вечерняя сводка (на завтра) по умолчанию


async def _columns(conn: aiosqlite.Connection, table: str) -> set[str]:
    cursor = await conn.execute(f"PRAGMA table_info({table})")
    return {row[1] for row in await cursor.fetchall()}


async def _add_column(conn: aiosqlite.Connection, table: str, column: str, ddl: str) -> None:
    """ALTER TABLE ADD COLUMN, безопасный для повторного запуска."""
    if column not in await _columns(conn, table):
        await conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


async def _migrate_to_2(conn: aiosqlite.Connection) -> None:
    # --- users: имя и обращения, профиль Telegram, признак блокировки бота ---
    await _add_column(conn, "users", "username", "TEXT")
    await _add_column(conn, "users", "first_name", "TEXT")
    # users.name остаётся «основным именем» (preferred_name из ТЗ) — второе поле не заводим.
    await _add_column(conn, "users", "name_variants", "TEXT NOT NULL DEFAULT '[]'")  # JSON-список
    await _add_column(conn, "users", "last_used_name", "TEXT")
    # 0 = имя ещё не подтверждено пользователем (у старых пользователей оно взято из профиля Telegram)
    await _add_column(conn, "users", "name_confirmed", "INTEGER NOT NULL DEFAULT 0")
    await _add_column(conn, "users", "bot_blocked", "INTEGER NOT NULL DEFAULT 0")
    await conn.execute("UPDATE users SET first_name = name WHERE first_name IS NULL")

    # --- schedules: с какого момента запись действует (чтобы не слать «задним числом») ---
    await _add_column(conn, "schedules", "effective_from", "INTEGER NOT NULL DEFAULT 0")

    # --- расписание уроков по предметам ---
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS weekly_schedule (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id      INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
            weekday      INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
            position     INTEGER NOT NULL CHECK (position >= 1),
            subject_name TEXT    NOT NULL CHECK (length(trim(subject_name)) > 0),
            lesson_count INTEGER NOT NULL CHECK (lesson_count BETWEEN 1 AND 12),
            UNIQUE (user_id, weekday, position)
        )
        """
    )
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_weekly_schedule_user_day ON weekly_schedule(user_id, weekday)")

    # --- задел под будущие события (тренировки, репетитор, встречи…). Сейчас НЕ используется кодом. ---
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS calendar_events (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id    INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
            event_type TEXT    NOT NULL,                 -- 'tutoring' | 'training' | 'meeting' | ...
            title      TEXT    NOT NULL,
            weekday    INTEGER CHECK (weekday BETWEEN 0 AND 6),   -- для повторяющихся
            event_date TEXT,                                      -- для разовых «ГГГГ-ММ-ДД»
            start_time TEXT,
            end_time   TEXT,
            details    TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_calendar_events_user ON calendar_events(user_id, weekday)")

    # --- журнал уведомлений (дедупликация отправок) ---
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS notification_log (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id           INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
            notification_type TEXT    NOT NULL,           -- 'summary'
            slot              TEXT    NOT NULL DEFAULT '',-- время отправки «ЧЧ:ММ» из расписания
            notification_date TEXT    NOT NULL,           -- локальная дата пользователя «ГГГГ-ММ-ДД»
            status            TEXT    NOT NULL CHECK (status IN ('sending','sent','failed','blocked')),
            attempts          INTEGER NOT NULL DEFAULT 1,
            error             TEXT,
            created_ts        INTEGER NOT NULL,
            updated_ts        INTEGER NOT NULL,
            sent_at           TEXT,
            UNIQUE (user_id, notification_type, slot, notification_date)
        )
        """
    )
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_notification_log_user_date ON notification_log(user_id, notification_date)")

    # --- обратная связь ---
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS feedback (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id    INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
            message    TEXT    NOT NULL CHECK (length(trim(message)) > 0),
            status     TEXT    NOT NULL DEFAULT 'new' CHECK (status IN ('new','delivered','delivery_failed')),
            created_at TEXT    NOT NULL DEFAULT (datetime('now')),
            created_ts INTEGER NOT NULL
        )
        """
    )
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_user ON feedback(user_id, created_ts)")

    # --- рассылки ---
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS broadcasts (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id      INTEGER NOT NULL,
            message       TEXT    NOT NULL,
            status        TEXT    NOT NULL DEFAULT 'draft'
                          CHECK (status IN ('draft','running','done','cancelled','interrupted')),
            created_at    TEXT    NOT NULL DEFAULT (datetime('now')),
            total_count   INTEGER NOT NULL DEFAULT 0,
            success_count INTEGER NOT NULL DEFAULT 0,
            failed_count  INTEGER NOT NULL DEFAULT 0,
            blocked_count INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS broadcast_deliveries (
            broadcast_id INTEGER NOT NULL REFERENCES broadcasts(id) ON DELETE CASCADE,
            user_id      INTEGER NOT NULL,
            status       TEXT    NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','failed','blocked')),
            error        TEXT,
            sent_at      TEXT,
            PRIMARY KEY (broadcast_id, user_id)     -- один получатель — одна доставка за рассылку
        )
        """
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_broadcast_deliveries_status ON broadcast_deliveries(broadcast_id, status)"
    )
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_users_blocked ON users(bot_blocked)")


async def _migrate_to_3(conn: aiosqlite.Connection) -> None:
    # Журнал важных событий для администратора (без текстов сообщений пользователей).
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS event_log (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            ts       INTEGER NOT NULL,                      -- unix-время события
            level    TEXT    NOT NULL CHECK (level IN ('info','warning','error')),
            category TEXT    NOT NULL,                      -- user_new | user_blocked | error | delay | weather | delivery | broadcast | feedback | system
            message  TEXT    NOT NULL,
            user_id  INTEGER                                -- без внешнего ключа: события переживают удаление пользователя
        )
        """
    )
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_event_log_ts ON event_log(ts)")
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_event_log_category_ts ON event_log(category, ts)")


async def _migrate_to_4(conn: aiosqlite.Connection) -> None:
    """«Мои события»: расширяем существующую таблицу calendar_events (создана в v2 как задел и пуста),
    а не заводим вторую сущность. Старые строки (если появятся) получают безопасные значения по умолчанию."""
    for column, ddl in (
        ("recurrence", "TEXT NOT NULL DEFAULT 'none'"),        # none | daily | weekly | monthly
        ("weekdays_mask", "INTEGER NOT NULL DEFAULT 0"),       # для weekly: биты Пн..Вс
        ("month_day", "INTEGER"),                              # для monthly: 1..31 или -1 (последний день)
        ("duration_min", "INTEGER NOT NULL DEFAULT 60"),
        ("remind_before_min", "INTEGER NOT NULL DEFAULT 15"),
        ("timezone", "TEXT NOT NULL DEFAULT 'UTC'"),
        ("status", "TEXT NOT NULL DEFAULT 'active'"),          # active | disabled | done (разовое прошло)
        ("effective_from", "INTEGER NOT NULL DEFAULT 0"),      # unix: напоминания раньше этого момента не шлём
    ):
        await _add_column(conn, "calendar_events", column, ddl)
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_calendar_events_status ON calendar_events(event_type, status)")
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_calendar_events_user_status ON calendar_events(user_id, event_type, status)")
    # Настройки напоминаний пользователя.
    await _add_column(conn, "users", "event_reminders_enabled", "INTEGER NOT NULL DEFAULT 1")
    await _add_column(conn, "users", "default_remind_minutes", "INTEGER NOT NULL DEFAULT 15")


async def _migrate_to_5(conn: aiosqlite.Connection) -> None:
    """Рассылки с форматированием и картинкой + вечерняя сводка в 18:00 для всех пользователей."""
    await _add_column(conn, "broadcasts", "photo_file_id", "TEXT")                      # необязательная картинка
    await _add_column(conn, "broadcasts", "photo_unique_id", "TEXT")                    # стабильный id картинки (для отпечатка)
    await _add_column(conn, "broadcasts", "kind", "TEXT NOT NULL DEFAULT 'custom'")      # custom | downtime
    await _add_column(conn, "broadcasts", "content_hash", "TEXT")                        # защита от повторной отправки
    await _add_column(conn, "broadcasts", "started_ts", "INTEGER")
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_broadcasts_hash ON broadcasts(content_hash, status)")
    # Вечерняя сводка — это обычная запись расписания автосводок (время по часам пользователя): тот же планировщик,
    # журнал и настройки «вкл/выкл». Добавляем 18:00, если такого времени ещё нет (UNIQUE(user_id, send_time)).
    await conn.execute(
        "INSERT OR IGNORE INTO schedules (user_id, send_time, enabled, weekdays_mask, effective_from) "
        "SELECT telegram_id, ?, 1, 127, CAST(strftime('%s', 'now') AS INTEGER) FROM users",
        (EVENING_TIME,),
    )

async def _migrate_to_6(conn: aiosqlite.Connection) -> None:
    """Административная блокировка пользователей."""
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS banned_users (
            telegram_id INTEGER PRIMARY KEY,
            reason TEXT,
            banned_by INTEGER NOT NULL,
            banned_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )

async def _migrate_to_7(conn: aiosqlite.Connection) -> None:
    """Добавляем недостающие поля рассылок."""
    await _add_column(conn, "broadcasts", "kind", "TEXT NOT NULL DEFAULT 'custom'")
    await _add_column(conn, "broadcasts", "content_hash", "TEXT")
    await _add_column(conn, "broadcasts", "started_ts", "INTEGER")
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_broadcasts_hash "
        "ON broadcasts(content_hash, status)"
    )

async def _migrate_to_8(conn) -> None:
    await _add_column(conn, "broadcasts", "photo_file_id", "TEXT")
    await _add_column(conn, "broadcasts", "photo_unique_id", "TEXT")


async def _migrate_to_9(conn: aiosqlite.Connection) -> None:
    """Состояние проактивных уточнений по конкретному вхождению разового события."""
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS task_checkins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
            event_id INTEGER NOT NULL REFERENCES calendar_events(id) ON DELETE CASCADE,
            occurrence_key TEXT NOT NULL,
            event_start_ts INTEGER NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('pending','sent','answered','expired')),
            response TEXT CHECK (response IS NULL OR response IN ('confirm','reschedule','cancel','done','unclear')),
            sent_at INTEGER,
            answered_at INTEGER,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            UNIQUE (user_id, event_id, occurrence_key)
        )
        """
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_task_checkins_user_status "
        "ON task_checkins(user_id, status, event_start_ts)"
    )




async def _migrate_to_10(conn: aiosqlite.Connection) -> None:
    """Server-side sessions for authenticated Mini App API requests.

    Bearer tokens are never stored in plaintext; only their SHA-256 digests are persisted.
    """
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS api_sessions (
            token_hash  TEXT PRIMARY KEY NOT NULL CHECK (length(token_hash) = 64),
            telegram_id INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
            created_at  INTEGER NOT NULL,
            expires_at  INTEGER NOT NULL,
            revoked_at  INTEGER,
            CHECK (expires_at > created_at)
        )
        """
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_api_sessions_user_expiry "
        "ON api_sessions(telegram_id, expires_at)"
    )




async def _migrate_to_11(conn: aiosqlite.Connection) -> None:
    """Create the personal-task entity, separate from calendar events and class homework."""
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id      INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
            title        TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 200),
            description  TEXT,
            due_date     TEXT,
            due_time     TEXT,
            priority     INTEGER NOT NULL DEFAULT 2 CHECK (priority BETWEEN 1 AND 3),
            status       TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','completed','cancelled')),
            source       TEXT NOT NULL DEFAULT 'bot' CHECK (source IN ('bot','miniapp','ai','homework')),
            created_at   TEXT NOT NULL,
            updated_at   TEXT NOT NULL,
            completed_at TEXT
        )
        """
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tasks_user_status_due "
        "ON tasks(user_id, status, due_date, due_time)"
    )





async def _migrate_to_12(conn: aiosqlite.Connection) -> None:
    """School/class data, shared timetable and homework, personal grades/status."""
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schools (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 200),
            city        TEXT,
            source      TEXT NOT NULL DEFAULT 'manual',
            external_id TEXT,
            is_active   INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at  TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (source, external_id)
        )
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS academic_years (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            school_id  INTEGER NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
            name       TEXT NOT NULL,
            starts_on  TEXT NOT NULL,
            ends_on    TEXT NOT NULL,
            is_current INTEGER NOT NULL DEFAULT 0 CHECK (is_current IN (0, 1)),
            UNIQUE (school_id, name),
            CHECK (starts_on <= ends_on)
        )
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS classes (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            school_id        INTEGER NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
            academic_year_id INTEGER NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            name             TEXT NOT NULL,
            grade            INTEGER NOT NULL CHECK (grade BETWEEN 1 AND 11),
            letter           TEXT NOT NULL,
            external_id      TEXT,
            is_active        INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            UNIQUE (school_id, academic_year_id, grade, letter)
        )
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS student_profiles (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id      INTEGER NOT NULL UNIQUE REFERENCES users(telegram_id) ON DELETE CASCADE,
            school_id        INTEGER NOT NULL REFERENCES schools(id),
            class_id         INTEGER NOT NULL REFERENCES classes(id),
            academic_year_id INTEGER NOT NULL REFERENCES academic_years(id),
            created_at       TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at       TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS subjects (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            school_id   INTEGER NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
            name        TEXT NOT NULL,
            source      TEXT NOT NULL DEFAULT 'manual',
            external_id TEXT,
            UNIQUE (school_id, name),
            UNIQUE (source, external_id)
        )
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS class_timetable_lessons (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id         INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            academic_year_id INTEGER NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            weekday          INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
            lesson_number    INTEGER NOT NULL CHECK (lesson_number BETWEEN 1 AND 20),
            subject_id       INTEGER NOT NULL REFERENCES subjects(id),
            starts_at        TEXT,
            ends_at          TEXT,
            room             TEXT,
            valid_from       TEXT,
            valid_to         TEXT,
            source           TEXT NOT NULL DEFAULT 'manual',
            updated_at       TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (class_id, academic_year_id, weekday, lesson_number, valid_from)
        )
        """
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_class_timetable_lookup "
        "ON class_timetable_lessons(class_id, academic_year_id, weekday, valid_from, valid_to)"
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS homework (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id         INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            academic_year_id INTEGER NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            subject_id       INTEGER NOT NULL REFERENCES subjects(id),
            assigned_date    TEXT NOT NULL,
            due_date         TEXT,
            description      TEXT NOT NULL,
            source           TEXT NOT NULL DEFAULT 'manual',
            external_id      TEXT,
            created_at       TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at       TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (source, external_id)
        )
        """
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_homework_class_due "
        "ON homework(class_id, academic_year_id, due_date, assigned_date)"
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS user_homework_status (
            homework_id INTEGER NOT NULL REFERENCES homework(id) ON DELETE CASCADE,
            telegram_id INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
            status      TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'completed')),
            updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
            PRIMARY KEY (homework_id, telegram_id)
        )
        """
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS grades (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id     INTEGER NOT NULL REFERENCES users(telegram_id) ON DELETE CASCADE,
            subject_id      INTEGER NOT NULL REFERENCES subjects(id),
            value           TEXT NOT NULL CHECK (length(trim(value)) BETWEEN 1 AND 20),
            grade_date      TEXT NOT NULL,
            assessment_type TEXT,
            comment         TEXT,
            source          TEXT NOT NULL DEFAULT 'manual',
            external_id     TEXT,
            created_at      TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (source, external_id)
        )
        """
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_grades_user_date "
        "ON grades(telegram_id, grade_date DESC, id DESC)"
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS data_sync_status (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            provider       TEXT NOT NULL,
            entity_type    TEXT NOT NULL,
            entity_key     TEXT NOT NULL,
            status         TEXT NOT NULL CHECK (status IN ('idle','running','success','error','unavailable')),
            last_synced_at TEXT,
            next_sync_at   TEXT,
            last_error     TEXT,
            updated_at     TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (provider, entity_type, entity_key)
        )
        """
    )


async def _migrate_to_13(conn: aiosqlite.Connection) -> None:
    """Class assessments and durable change events for timetable/homework/assessment notifications."""
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS class_assessments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            academic_year_id INTEGER NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            subject_id INTEGER NOT NULL REFERENCES subjects(id),
            assessment_type TEXT NOT NULL CHECK (length(trim(assessment_type)) BETWEEN 1 AND 60),
            title TEXT NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 200),
            description TEXT,
            scheduled_date TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'manual',
            external_id TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (source, external_id)
        )
        """
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_class_assessments_class_date "
        "ON class_assessments(class_id, academic_year_id, scheduled_date, id)"
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS school_change_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
            academic_year_id INTEGER NOT NULL REFERENCES academic_years(id) ON DELETE CASCADE,
            event_type TEXT NOT NULL CHECK (event_type IN (
                'schedule_changed','homework_added','homework_changed',
                'assessment_added','assessment_changed','assessment_deleted'
            )),
            entity_id INTEGER NOT NULL,
            subject TEXT,
            title TEXT,
            description TEXT,
            event_date TEXT,
            weekday INTEGER,
            lesson_number INTEGER,
            starts_at TEXT,
            ends_at TEXT,
            assessment_type TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
        """
    )
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_school_change_events_class_id "
        "ON school_change_events(class_id, academic_year_id, id)"
    )
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS school_notification_cursor (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            last_event_id INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    await conn.execute(
        "INSERT OR IGNORE INTO school_notification_cursor(id, last_event_id) "
        "VALUES (1, COALESCE((SELECT MAX(id) FROM school_change_events), 0))"
    )

    # Bulk timetable imports can touch many lesson rows. Debounce them into one class alert.
    await conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_school_timetable_insert
        AFTER INSERT ON class_timetable_lessons
        WHEN NEW.source <> 'demo'
          AND NOT EXISTS (
              SELECT 1 FROM school_change_events
              WHERE class_id = NEW.class_id AND event_type = 'schedule_changed'
                AND created_at >= datetime('now', '-5 minutes')
          )
        BEGIN
            INSERT INTO school_change_events
                (class_id, academic_year_id, event_type, entity_id, subject, event_date,
                 weekday, lesson_number, starts_at, ends_at)
            SELECT NEW.class_id, NEW.academic_year_id, 'schedule_changed', NEW.id,
                   s.name, NEW.valid_from, NEW.weekday, NEW.lesson_number, NEW.starts_at, NEW.ends_at
            FROM subjects s WHERE s.id = NEW.subject_id;
        END
        """
    )
    await conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_school_timetable_update
        AFTER UPDATE ON class_timetable_lessons
        WHEN NEW.source <> 'demo'
          AND (
              OLD.subject_id <> NEW.subject_id OR OLD.weekday <> NEW.weekday
              OR OLD.lesson_number <> NEW.lesson_number OR OLD.starts_at IS NOT NEW.starts_at
              OR OLD.ends_at IS NOT NEW.ends_at OR OLD.room IS NOT NEW.room
              OR OLD.valid_from IS NOT NEW.valid_from OR OLD.valid_to IS NOT NEW.valid_to
          )
          AND NOT EXISTS (
              SELECT 1 FROM school_change_events
              WHERE class_id = NEW.class_id AND event_type = 'schedule_changed'
                AND created_at >= datetime('now', '-5 minutes')
          )
        BEGIN
            INSERT INTO school_change_events
                (class_id, academic_year_id, event_type, entity_id, subject, event_date,
                 weekday, lesson_number, starts_at, ends_at)
            SELECT NEW.class_id, NEW.academic_year_id, 'schedule_changed', NEW.id,
                   s.name, NEW.valid_from, NEW.weekday, NEW.lesson_number, NEW.starts_at, NEW.ends_at
            FROM subjects s WHERE s.id = NEW.subject_id;
        END
        """
    )
    await conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_school_timetable_delete
        AFTER DELETE ON class_timetable_lessons
        WHEN OLD.source <> 'demo'
          AND NOT EXISTS (
              SELECT 1 FROM school_change_events
              WHERE class_id = OLD.class_id AND event_type = 'schedule_changed'
                AND created_at >= datetime('now', '-5 minutes')
          )
        BEGIN
            INSERT INTO school_change_events
                (class_id, academic_year_id, event_type, entity_id, subject, event_date,
                 weekday, lesson_number, starts_at, ends_at)
            SELECT OLD.class_id, OLD.academic_year_id, 'schedule_changed', OLD.id,
                   s.name, OLD.valid_from, OLD.weekday, OLD.lesson_number, OLD.starts_at, OLD.ends_at
            FROM subjects s WHERE s.id = OLD.subject_id;
        END
        """
    )
    await conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_school_homework_insert
        AFTER INSERT ON homework
        WHEN NEW.source <> 'demo'
        BEGIN
            INSERT INTO school_change_events
                (class_id, academic_year_id, event_type, entity_id, subject, description, event_date)
            SELECT NEW.class_id, NEW.academic_year_id, 'homework_added', NEW.id,
                   s.name, NEW.description, NEW.due_date
            FROM subjects s WHERE s.id = NEW.subject_id;
        END
        """
    )
    await conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_school_homework_update
        AFTER UPDATE ON homework
        WHEN NEW.source <> 'demo'
          AND (OLD.description IS NOT NEW.description OR OLD.due_date IS NOT NEW.due_date
               OR OLD.subject_id <> NEW.subject_id)
        BEGIN
            INSERT INTO school_change_events
                (class_id, academic_year_id, event_type, entity_id, subject, description, event_date)
            SELECT NEW.class_id, NEW.academic_year_id, 'homework_changed', NEW.id,
                   s.name, NEW.description, NEW.due_date
            FROM subjects s WHERE s.id = NEW.subject_id;
        END
        """
    )
    await conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_school_assessment_insert
        AFTER INSERT ON class_assessments
        BEGIN
            INSERT INTO school_change_events
                (class_id, academic_year_id, event_type, entity_id, subject, title,
                 description, event_date, assessment_type)
            SELECT NEW.class_id, NEW.academic_year_id, 'assessment_added', NEW.id,
                   s.name, NEW.title, NEW.description, NEW.scheduled_date, NEW.assessment_type
            FROM subjects s WHERE s.id = NEW.subject_id;
        END
        """
    )
    await conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_school_assessment_update
        AFTER UPDATE ON class_assessments
        WHEN OLD.title IS NOT NEW.title OR OLD.description IS NOT NEW.description
          OR OLD.scheduled_date IS NOT NEW.scheduled_date OR OLD.assessment_type IS NOT NEW.assessment_type
          OR OLD.subject_id <> NEW.subject_id
        BEGIN
            INSERT INTO school_change_events
                (class_id, academic_year_id, event_type, entity_id, subject, title,
                 description, event_date, assessment_type)
            SELECT NEW.class_id, NEW.academic_year_id, 'assessment_changed', NEW.id,
                   s.name, NEW.title, NEW.description, NEW.scheduled_date, NEW.assessment_type
            FROM subjects s WHERE s.id = NEW.subject_id;
        END
        """
    )
    await conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_school_assessment_delete
        AFTER DELETE ON class_assessments
        BEGIN
            INSERT INTO school_change_events
                (class_id, academic_year_id, event_type, entity_id, subject, title,
                 description, event_date, assessment_type)
            SELECT OLD.class_id, OLD.academic_year_id, 'assessment_deleted', OLD.id,
                   s.name, OLD.title, OLD.description, OLD.scheduled_date, OLD.assessment_type
            FROM subjects s WHERE s.id = OLD.subject_id;
        END
        """
    )


_MIGRATIONS = {2: _migrate_to_2, 3: _migrate_to_3, 4: _migrate_to_4, 5: _migrate_to_5, 6: _migrate_to_6, 7: _migrate_to_7, 8: _migrate_to_8, 9: _migrate_to_9, 10: _migrate_to_10, 11: _migrate_to_11, 12: _migrate_to_12, 13: _migrate_to_13}


def _backup_sync(path: Path, version: int) -> Path:
    target = path.with_name(f"{path.name}.v{version}.bak")
    src = sqlite3.connect(path)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return target


async def run_migrations(conn: aiosqlite.Connection, path: Path, had_data: bool) -> None:
    """Apply pending migrations under one SQLite write lock.

    The bot and FastAPI process share one database file. BEGIN IMMEDIATE serializes
    startup migrations across processes; the version is read only after acquiring
    the lock, so the second process observes the version committed by the first.
    All pending DDL is atomic as one upgrade.
    """
    try:
        await conn.execute("BEGIN IMMEDIATE")
        cursor = await conn.execute("PRAGMA user_version")
        current = (await cursor.fetchone())[0]
        if current >= LATEST_VERSION:
            await conn.commit()
            return

        if had_data and current >= 1:
            backup = await asyncio.to_thread(_backup_sync, path, current)
            logger.info("Копия БД перед миграцией: %s", backup)

        for version in range(max(current, 1) + 1, LATEST_VERSION + 1):
            logger.info("Применяю миграцию БД до версии %d", version)
            await _MIGRATIONS[version](conn)
            await conn.execute(f"PRAGMA user_version={version}")

        await conn.commit()
    except BaseException:
        await conn.rollback()
        raise
