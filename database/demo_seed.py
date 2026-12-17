"""Deterministic, isolated school fixtures for local backend and bot testing.

Every fixture is tagged with source='demo'. Refreshing the dataset is idempotent and
never deletes or rewrites records created by another provider.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from database.database import Database


DEMO_PROVIDER = "demo"
DEMO_SCHOOL_EXTERNAL_ID = "deylo-demo-school-12"
DEMO_CLASS_EXTERNAL_ID = "deylo-demo-class-9d"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


async def _write_sync_status(
    db: Database,
    telegram_id: int,
    entity_type: str,
    status: str,
    *,
    last_error: str | None = None,
    synced_at: str | None = None,
) -> None:
    await db.execute(
        """
        INSERT INTO data_sync_status
            (provider, entity_type, entity_key, status, last_synced_at, last_error, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(provider, entity_type, entity_key) DO UPDATE SET
            status = excluded.status,
            last_synced_at = COALESCE(excluded.last_synced_at, data_sync_status.last_synced_at),
            last_error = excluded.last_error,
            updated_at = datetime('now')
        """,
        (DEMO_PROVIDER, entity_type, f"user:{telegram_id}", status, synced_at, last_error),
    )


async def seed_demo_school(db: Database, telegram_id: int) -> dict[str, int | str]:
    """Create or refresh a complete demo profile, timetable, homework and grades."""
    if type(telegram_id) is not int or not 1 <= telegram_id < (1 << 52):
        raise ValueError("telegram_id должен быть положительным Telegram ID")

    entity_types = ("profile", "schedule", "homework", "grades")
    for entity_type in entity_types:
        await _write_sync_status(db, telegram_id, entity_type, "running")

    today = date.today()
    start_year = today.year if today.month >= 9 else today.year - 1
    year_name = f"{start_year}/{start_year + 1}"
    year_start = date(start_year, 9, 1)
    year_end = date(start_year + 1, 5, 31)

    subjects_by_day = (
        ("Математика", "Русский язык", "История", "Английский язык"),
        ("Физика", "Информатика", "Математика", "Биология"),
        ("Русский язык", "Математика", "География", "Физика"),
        ("Информатика", "Английский язык", "История", "Математика"),
        ("Биология", "Русский язык", "Физика", "Обществознание"),
    )
    lesson_times = (
        ("08:30", "09:15"),
        ("09:25", "10:10"),
        ("10:20", "11:05"),
        ("11:25", "12:10"),
    )
    homework_fixtures = (
        ("Математика", "Решить задачи 1–5 из учебника", 1, "math-exercises"),
        ("Русский язык", "Повторить правило и выполнить упражнение 42", 2, "russian-exercise"),
        ("Физика", "Подготовить краткий конспект по теме «Сила»", 2, "physics-notes"),
        ("История", "Прочитать параграф и ответить на вопросы", 3, "history-paragraph"),
        ("Информатика", "Составить алгоритм решения задачи", 4, "informatics-algorithm"),
    )
    grade_fixtures = (
        ("Математика", "5", "Самостоятельная работа", "demo-math-grade"),
        ("Русский язык", "4", "Домашняя работа", "demo-russian-grade"),
        ("Информатика", "5", "Практическая работа", "demo-informatics-grade"),
    )

    try:
        async with db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO users (telegram_id, name, city, latitude, longitude, timezone)
                VALUES (?, 'Демо-ученик', 'Казань', 55.79, 49.12, 'Europe/Moscow')
                ON CONFLICT(telegram_id) DO NOTHING
                """,
                (telegram_id,),
            )
            await conn.execute(
                """
                INSERT INTO schools (name, city, source, external_id, is_active)
                VALUES ('DEMO — Школа № 12', 'Казань', 'demo', ?, 1)
                ON CONFLICT(source, external_id) DO UPDATE SET
                    name = excluded.name, city = excluded.city, is_active = 1
                """,
                (DEMO_SCHOOL_EXTERNAL_ID,),
            )
            cursor = await conn.execute(
                "SELECT id FROM schools WHERE source = 'demo' AND external_id = ?",
                (DEMO_SCHOOL_EXTERNAL_ID,),
            )
            school_id = int((await cursor.fetchone())["id"])

            await conn.execute(
                "UPDATE academic_years SET is_current = 0 WHERE school_id = ?",
                (school_id,),
            )
            await conn.execute(
                """
                INSERT INTO academic_years
                    (school_id, name, starts_on, ends_on, is_current)
                VALUES (?, ?, ?, ?, 1)
                ON CONFLICT(school_id, name) DO UPDATE SET
                    starts_on = excluded.starts_on, ends_on = excluded.ends_on, is_current = 1
                """,
                (school_id, year_name, year_start.isoformat(), year_end.isoformat()),
            )
            cursor = await conn.execute(
                "SELECT id FROM academic_years WHERE school_id = ? AND name = ?",
                (school_id, year_name),
            )
            academic_year_id = int((await cursor.fetchone())["id"])

            await conn.execute(
                """
                INSERT INTO classes
                    (school_id, academic_year_id, name, grade, letter, external_id, is_active)
                VALUES (?, ?, '9Д', 9, 'Д', ?, 1)
                ON CONFLICT(school_id, academic_year_id, grade, letter) DO UPDATE SET
                    name = excluded.name, external_id = excluded.external_id, is_active = 1
                """,
                (school_id, academic_year_id, DEMO_CLASS_EXTERNAL_ID),
            )
            cursor = await conn.execute(
                """
                SELECT id FROM classes
                WHERE school_id = ? AND academic_year_id = ? AND grade = 9 AND letter = 'Д'
                """,
                (school_id, academic_year_id),
            )
            class_id = int((await cursor.fetchone())["id"])

            subject_ids: dict[str, int] = {}
            all_subjects = sorted({subject for day in subjects_by_day for subject in day} |
                                   {row[0] for row in homework_fixtures} |
                                   {row[0] for row in grade_fixtures})
            for subject in all_subjects:
                await conn.execute(
                    """
                    INSERT INTO subjects (school_id, name, source, external_id)
                    VALUES (?, ?, 'demo', ?)
                    ON CONFLICT(school_id, name) DO UPDATE SET
                        source = 'demo', external_id = excluded.external_id
                    """,
                    (school_id, subject, f"subject:{subject}"),
                )
                cursor = await conn.execute(
                    "SELECT id FROM subjects WHERE school_id = ? AND name = ?",
                    (school_id, subject),
                )
                subject_ids[subject] = int((await cursor.fetchone())["id"])

            await conn.execute(
                """
                INSERT INTO student_profiles (telegram_id, school_id, class_id, academic_year_id)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(telegram_id) DO UPDATE SET
                    school_id = excluded.school_id,
                    class_id = excluded.class_id,
                    academic_year_id = excluded.academic_year_id,
                    updated_at = datetime('now')
                """,
                (telegram_id, school_id, class_id, academic_year_id),
            )

            timetable_count = 0
            for weekday, day_subjects in enumerate(subjects_by_day):
                for lesson_number, subject in enumerate(day_subjects, start=1):
                    starts_at, ends_at = lesson_times[lesson_number - 1]
                    await conn.execute(
                        """
                        INSERT INTO class_timetable_lessons
                            (class_id, academic_year_id, weekday, lesson_number, subject_id,
                             starts_at, ends_at, room, valid_from, source)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'demo')
                        ON CONFLICT(class_id, academic_year_id, weekday, lesson_number, valid_from)
                        DO UPDATE SET subject_id = excluded.subject_id,
                            starts_at = excluded.starts_at, ends_at = excluded.ends_at,
                            room = excluded.room, source = 'demo', updated_at = datetime('now')
                        """,
                        (class_id, academic_year_id, weekday, lesson_number, subject_ids[subject],
                         starts_at, ends_at, str(10 + lesson_number), year_start.isoformat()),
                    )
                    timetable_count += 1

            homework_count = 0
            for subject, description, due_offset, external_id in homework_fixtures:
                await conn.execute(
                    """
                    INSERT INTO homework
                        (class_id, academic_year_id, subject_id, assigned_date, due_date,
                         description, source, external_id)
                    VALUES (?, ?, ?, ?, ?, ?, 'demo', ?)
                    ON CONFLICT(source, external_id) DO UPDATE SET
                        class_id = excluded.class_id,
                        academic_year_id = excluded.academic_year_id,
                        subject_id = excluded.subject_id,
                        assigned_date = excluded.assigned_date,
                        due_date = excluded.due_date,
                        description = excluded.description,
                        updated_at = datetime('now')
                    """,
                    (class_id, academic_year_id, subject_ids[subject], today.isoformat(),
                     (today + timedelta(days=due_offset)).isoformat(), description,
                     f"homework:{class_id}:{external_id}"),
                )
                homework_count += 1

            grade_count = 0
            for index, (subject, value, assessment_type, external_id) in enumerate(grade_fixtures):
                await conn.execute(
                    """
                    INSERT INTO grades
                        (telegram_id, subject_id, value, grade_date, assessment_type, comment,
                         source, external_id)
                    VALUES (?, ?, ?, ?, ?, ?, 'demo', ?)
                    ON CONFLICT(source, external_id) DO UPDATE SET
                        telegram_id = excluded.telegram_id,
                        subject_id = excluded.subject_id,
                        value = excluded.value,
                        grade_date = excluded.grade_date,
                        assessment_type = excluded.assessment_type,
                        comment = excluded.comment
                    """,
                    (telegram_id, subject_ids[subject], value,
                     (today - timedelta(days=index + 1)).isoformat(),
                     assessment_type, "Демонстрационная оценка", f"grade:{telegram_id}:{external_id}"),
                )
                grade_count += 1

    except Exception as exc:
        for entity_type in entity_types:
            await _write_sync_status(
                db, telegram_id, entity_type, "error",
                last_error=f"Не удалось обновить демо-данные ({type(exc).__name__})",
            )
        raise

    synced_at = _now_iso()
    for entity_type in entity_types:
        await _write_sync_status(db, telegram_id, entity_type, "success", synced_at=synced_at)

    return {
        "school_id": school_id,
        "class_id": class_id,
        "academic_year_id": academic_year_id,
        "timetable_lessons": timetable_count,
        "homework_items": homework_count,
        "grades": grade_count,
        "status": "success",
    }
