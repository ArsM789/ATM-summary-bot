"""SQLite repository for class-wide school data and per-student records."""
from __future__ import annotations

from datetime import date
from typing import Any

from database.database import Database
from database.school_models import (
    GradeItem,
    HomeworkItem,
    School,
    SchoolClass,
    StudentProfile,
    TimetableLesson,
)


class SchoolSelectionError(ValueError):
    """The selected school, class and academic year do not form a valid active profile."""


class SchoolDataRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def list_schools(self) -> list[School]:
        rows = await self._db.fetchall(
            "SELECT id, name, city FROM schools WHERE is_active = 1 ORDER BY city, name, id"
        )
        return [School(int(r["id"]), r["name"], r["city"]) for r in rows]

    async def list_classes(
        self, school_id: int, academic_year_id: int | None = None
    ) -> list[SchoolClass]:
        rows = await self._db.fetchall(
            """SELECT c.id, c.school_id, c.name, c.grade, c.letter,
                      c.academic_year_id, y.name AS academic_year_name
               FROM classes c
               JOIN schools s ON s.id = c.school_id
               JOIN academic_years y ON y.id = c.academic_year_id
               WHERE c.school_id = ? AND c.is_active = 1 AND s.is_active = 1
                 AND (? IS NULL OR c.academic_year_id = ?)
               ORDER BY c.grade, c.letter, c.id""",
            (school_id, academic_year_id, academic_year_id),
        )
        return [
            SchoolClass(
                id=int(r["id"]), school_id=int(r["school_id"]), name=r["name"],
                grade=int(r["grade"]), letter=r["letter"],
                academic_year_id=int(r["academic_year_id"]),
                academic_year_name=r["academic_year_name"],
            )
            for r in rows
        ]

    @staticmethod
    def _profile(row) -> StudentProfile:
        return StudentProfile(
            telegram_id=int(row["telegram_id"]),
            school_id=int(row["school_id"]),
            school_name=row["school_name"],
            class_id=int(row["class_id"]),
            class_name=row["class_name"],
            grade=int(row["grade"]),
            letter=row["letter"],
            academic_year_id=int(row["academic_year_id"]),
            academic_year_name=row["academic_year_name"],
        )

    async def get_student_profile(self, telegram_id: int) -> StudentProfile | None:
        row = await self._db.fetchone(
            """SELECT p.telegram_id, p.school_id, s.name AS school_name,
                      p.class_id, c.name AS class_name, c.grade, c.letter,
                      p.academic_year_id, y.name AS academic_year_name
               FROM student_profiles p
               JOIN schools s ON s.id = p.school_id
               JOIN classes c ON c.id = p.class_id
               JOIN academic_years y ON y.id = p.academic_year_id
               WHERE p.telegram_id = ? AND s.is_active = 1 AND c.is_active = 1""",
            (telegram_id,),
        )
        return self._profile(row) if row else None

    async def register_student(
        self,
        telegram_id: int,
        *,
        school_id: int,
        class_id: int,
        academic_year_id: int,
    ) -> StudentProfile:
        valid = await self._db.fetchone(
            """SELECT 1
               FROM classes c
               JOIN schools s ON s.id = c.school_id
               JOIN academic_years y ON y.id = c.academic_year_id
               WHERE c.id = ? AND s.id = ? AND y.id = ?
                 AND c.school_id = s.id
                 AND c.academic_year_id = y.id
                 AND s.is_active = 1 AND c.is_active = 1""",
            (class_id, school_id, academic_year_id),
        )
        if valid is None:
            raise SchoolSelectionError("Школа, класс или учебный год не найдены либо не связаны между собой")
        await self._db.execute(
            """INSERT INTO student_profiles
               (telegram_id, school_id, class_id, academic_year_id, created_at, updated_at)
               VALUES (?, ?, ?, ?, datetime('now'), datetime('now'))
               ON CONFLICT(telegram_id) DO UPDATE SET
                 school_id = excluded.school_id,
                 class_id = excluded.class_id,
                 academic_year_id = excluded.academic_year_id,
                 updated_at = datetime('now')""",
            (telegram_id, school_id, class_id, academic_year_id),
        )
        profile = await self.get_student_profile(telegram_id)
        if profile is None:
            raise RuntimeError("Профиль ученика не удалось прочитать после сохранения")
        return profile

    async def list_timetable_day(
        self, telegram_id: int, lesson_date: date
    ) -> list[TimetableLesson] | None:
        profile = await self.get_student_profile(telegram_id)
        if profile is None:
            return None
        rows = await self._db.fetchall(
            """SELECT t.id, t.weekday, t.lesson_number, s.name AS subject,
                      t.starts_at, t.ends_at, t.room
               FROM class_timetable_lessons t
               JOIN subjects s ON s.id = t.subject_id
               WHERE t.class_id = ? AND t.academic_year_id = ? AND t.weekday = ?
                 AND (t.valid_from IS NULL OR t.valid_from <= ?)
                 AND (t.valid_to IS NULL OR t.valid_to >= ?)
               ORDER BY t.lesson_number, t.id""",
            (
                profile.class_id, profile.academic_year_id, lesson_date.weekday(),
                lesson_date.isoformat(), lesson_date.isoformat(),
            ),
        )
        return [
            TimetableLesson(
                id=int(r["id"]), lesson_date=lesson_date.isoformat(),
                weekday=int(r["weekday"]), lesson_number=int(r["lesson_number"]),
                subject=r["subject"], starts_at=r["starts_at"],
                ends_at=r["ends_at"], room=r["room"],
            )
            for r in rows
        ]

    @staticmethod
    def _homework(row) -> HomeworkItem:
        return HomeworkItem(
            id=int(row["id"]), subject=row["subject"],
            assigned_date=row["assigned_date"], due_date=row["due_date"],
            description=row["description"], status=row["status"],
            updated_at=row["status_updated_at"],
        )

    async def list_homework(
        self,
        telegram_id: int,
        *,
        due_from: date | None = None,
        due_to: date | None = None,
        subject_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[HomeworkItem] | None:
        profile = await self.get_student_profile(telegram_id)
        if profile is None:
            return None
        clauses = ["h.class_id = ?", "h.academic_year_id = ?"]
        params: list[Any] = [profile.class_id, profile.academic_year_id]
        if due_from is not None:
            clauses.append("COALESCE(h.due_date, h.assigned_date) >= ?")
            params.append(due_from.isoformat())
        if due_to is not None:
            clauses.append("COALESCE(h.due_date, h.assigned_date) <= ?")
            params.append(due_to.isoformat())
        if subject_id is not None:
            clauses.append("h.subject_id = ?")
            params.append(subject_id)
        params.extend((telegram_id, limit, offset))
        rows = await self._db.fetchall(
            f"""SELECT h.id, s.name AS subject, h.assigned_date, h.due_date,
                       h.description, COALESCE(st.status, 'pending') AS status,
                       st.updated_at AS status_updated_at
                FROM homework h
                JOIN subjects s ON s.id = h.subject_id
                LEFT JOIN user_homework_status st
                  ON st.homework_id = h.id AND st.telegram_id = ?
                WHERE {' AND '.join(clauses)}
                ORDER BY COALESCE(h.due_date, h.assigned_date), h.assigned_date DESC, h.id DESC
                LIMIT ? OFFSET ?""",
            [telegram_id, *params[:-3], *params[-2:]],
        )
        return [self._homework(r) for r in rows]

    async def get_homework(self, telegram_id: int, homework_id: int) -> HomeworkItem | None:
        profile = await self.get_student_profile(telegram_id)
        if profile is None:
            return None
        row = await self._db.fetchone(
            """SELECT h.id, s.name AS subject, h.assigned_date, h.due_date,
                      h.description, COALESCE(st.status, 'pending') AS status,
                      st.updated_at AS status_updated_at
               FROM homework h
               JOIN subjects s ON s.id = h.subject_id
               LEFT JOIN user_homework_status st
                 ON st.homework_id = h.id AND st.telegram_id = ?
               WHERE h.id = ? AND h.class_id = ? AND h.academic_year_id = ?""",
            (telegram_id, homework_id, profile.class_id, profile.academic_year_id),
        )
        return self._homework(row) if row else None

    async def set_homework_status(
        self, telegram_id: int, homework_id: int, task_status: str
    ) -> HomeworkItem | None:
        if task_status not in {"pending", "completed"}:
            raise ValueError("Недопустимый статус домашнего задания")
        profile = await self.get_student_profile(telegram_id)
        if profile is None:
            return None
        allowed = await self._db.fetchone(
            """SELECT 1 FROM homework
               WHERE id = ? AND class_id = ? AND academic_year_id = ?""",
            (homework_id, profile.class_id, profile.academic_year_id),
        )
        if allowed is None:
            return None
        await self._db.execute(
            """INSERT INTO user_homework_status
               (homework_id, telegram_id, status, updated_at)
               VALUES (?, ?, ?, datetime('now'))
               ON CONFLICT(homework_id, telegram_id) DO UPDATE SET
                 status = excluded.status, updated_at = datetime('now')""",
            (homework_id, telegram_id, task_status),
        )
        return await self.get_homework(telegram_id, homework_id)

    @staticmethod
    def _grade(row) -> GradeItem:
        return GradeItem(
            id=int(row["id"]), subject=row["subject"], value=row["value"],
            grade_date=row["grade_date"], assessment_type=row["assessment_type"],
            comment=row["comment"],
        )

    async def list_grades(
        self, telegram_id: int, *, limit: int = 50, offset: int = 0
    ) -> list[GradeItem]:
        rows = await self._db.fetchall(
            """SELECT g.id, s.name AS subject, g.value, g.grade_date,
                      g.assessment_type, g.comment
               FROM grades g JOIN subjects s ON s.id = g.subject_id
               WHERE g.telegram_id = ?
               ORDER BY g.grade_date DESC, g.id DESC
               LIMIT ? OFFSET ?""",
            (telegram_id, limit, offset),
        )
        return [self._grade(r) for r in rows]

    async def get_grade(self, telegram_id: int, grade_id: int) -> GradeItem | None:
        row = await self._db.fetchone(
            """SELECT g.id, s.name AS subject, g.value, g.grade_date,
                      g.assessment_type, g.comment
               FROM grades g JOIN subjects s ON s.id = g.subject_id
               WHERE g.telegram_id = ? AND g.id = ?""",
            (telegram_id, grade_id),
        )
        return self._grade(row) if row else None
