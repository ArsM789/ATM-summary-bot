"""Provider boundary for approved school information systems.

Implementations must use documented, authorized access only. This module deliberately
contains no guessed endpoint, credentials, scraping or mock school data.
"""
from __future__ import annotations

from datetime import date
from typing import Protocol, Any


class SchoolProvider(Protocol):
    async def list_schools(self) -> list[dict[str, Any]]: ...

    async def list_classes(
        self, school_external_id: str, academic_year: str
    ) -> list[dict[str, Any]]: ...

    async def fetch_timetable(
        self, class_external_id: str, start_date: date, end_date: date
    ) -> list[dict[str, Any]]: ...

    async def fetch_homework(
        self, class_external_id: str, start_date: date, end_date: date
    ) -> list[dict[str, Any]]: ...

    async def fetch_grades(
        self, student_external_id: str, start_date: date, end_date: date
    ) -> list[dict[str, Any]]: ...
