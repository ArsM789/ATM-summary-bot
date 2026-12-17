"""Application services for class schedules, homework and personal grades."""
from __future__ import annotations

from datetime import date, timedelta

from database.school_models import GradeItem, HomeworkItem, TimetableLesson
from database.school_repository import SchoolDataRepository


class StudentProfileRequired(RuntimeError):
    """Raised when a school endpoint is used before student registration."""


class ScheduleService:
    def __init__(self, repository: SchoolDataRepository) -> None:
        self._repository = repository

    async def get_day(self, telegram_id: int, target_date: date) -> list[TimetableLesson]:
        lessons = await self._repository.list_timetable_day(telegram_id, target_date)
        if lessons is None:
            raise StudentProfileRequired("Сначала выбери школу и класс в регистрации")
        return lessons

    async def get_week(self, telegram_id: int, start_date: date) -> list[tuple[date, list[TimetableLesson]]]:
        monday = start_date - timedelta(days=start_date.weekday())
        result = []
        for offset in range(7):
            current = monday + timedelta(days=offset)
            result.append((current, await self.get_day(telegram_id, current)))
        return result


class HomeworkService:
    def __init__(self, repository: SchoolDataRepository) -> None:
        self._repository = repository

    async def list_for_student(self, telegram_id: int, *, due_from: date | None = None,
                               due_to: date | None = None, subject_id: int | None = None,
                               limit: int = 50, offset: int = 0) -> list[HomeworkItem]:
        if due_from and due_to and due_from > due_to:
            raise ValueError("Начало периода не может быть позже его окончания")
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Некорректные параметры пагинации")
        items = await self._repository.list_homework(telegram_id, due_from=due_from, due_to=due_to,
                                                     subject_id=subject_id, limit=limit, offset=offset)
        if items is None:
            raise StudentProfileRequired("Сначала выбери школу и класс в регистрации")
        return items

    async def get_for_student(self, telegram_id: int, homework_id: int) -> HomeworkItem | None:
        if await self._repository.get_student_profile(telegram_id) is None:
            raise StudentProfileRequired("Сначала выбери школу и класс в регистрации")
        return await self._repository.get_homework(telegram_id, homework_id)

    async def set_status(self, telegram_id: int, homework_id: int, status: str) -> HomeworkItem | None:
        if status not in {"pending", "completed"}:
            raise ValueError("Недопустимый статус домашнего задания")
        if await self._repository.get_student_profile(telegram_id) is None:
            raise StudentProfileRequired("Сначала выбери школу и класс в регистрации")
        return await self._repository.set_homework_status(telegram_id, homework_id, status)


class GradeService:
    def __init__(self, repository: SchoolDataRepository) -> None:
        self._repository = repository

    async def list_for_student(self, telegram_id: int, *, limit: int = 50, offset: int = 0) -> list[GradeItem]:
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Некорректные параметры пагинации")
        return await self._repository.list_grades(telegram_id, limit=limit, offset=offset)

    async def get_for_student(self, telegram_id: int, grade_id: int) -> GradeItem | None:
        return await self._repository.get_grade(telegram_id, grade_id)
