"""Typed read models for school data shared by Deylo clients."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class School:
    id: int
    name: str
    city: str | None


@dataclass(frozen=True, slots=True)
class SchoolClass:
    id: int
    school_id: int
    name: str
    grade: int
    letter: str
    academic_year_id: int
    academic_year_name: str


@dataclass(frozen=True, slots=True)
class StudentProfile:
    telegram_id: int
    school_id: int
    school_name: str
    class_id: int
    class_name: str
    grade: int
    letter: str
    academic_year_id: int
    academic_year_name: str


@dataclass(frozen=True, slots=True)
class TimetableLesson:
    id: int
    lesson_date: str
    weekday: int
    lesson_number: int
    subject: str
    starts_at: str | None
    ends_at: str | None
    room: str | None


@dataclass(frozen=True, slots=True)
class HomeworkItem:
    id: int
    subject: str
    assigned_date: str
    due_date: str | None
    description: str
    status: str
    updated_at: str | None


@dataclass(frozen=True, slots=True)
class GradeItem:
    id: int
    subject: str
    value: str
    grade_date: str
    assessment_type: str | None
    comment: str | None
