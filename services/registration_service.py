"""Student school-profile registration service."""
from __future__ import annotations

from database.school_models import School, SchoolClass, StudentProfile
from database.school_repository import SchoolDataRepository


class SchoolDataService:
    def __init__(self, repository: SchoolDataRepository) -> None:
        self._repository = repository

    async def list_schools(self) -> list[School]:
        return await self._repository.list_schools()

    async def list_classes(
        self, school_id: int, academic_year_id: int | None = None
    ) -> list[SchoolClass]:
        return await self._repository.list_classes(school_id, academic_year_id)


class RegistrationService:
    def __init__(self, repository: SchoolDataRepository) -> None:
        self._repository = repository

    async def get_profile(self, telegram_id: int) -> StudentProfile | None:
        return await self._repository.get_student_profile(telegram_id)

    async def register(
        self, telegram_id: int, *, school_id: int, class_id: int, academic_year_id: int
    ) -> StudentProfile:
        return await self._repository.register_student(
            telegram_id, school_id=school_id, class_id=class_id, academic_year_id=academic_year_id
        )
