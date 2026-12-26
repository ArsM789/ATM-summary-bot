"""Pydantic request and response schemas for the Deylo API."""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TelegramAuthRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    init_data: str = Field(min_length=1, max_length=16_384)


class PublicUser(BaseModel):
    telegram_id: int
    username: str | None
    first_name: str | None
    display_name: str
    city: str
    timezone: str
    notifications_enabled: bool


class TelegramAuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: PublicUser


class SessionResponse(BaseModel):
    authenticated: bool = True
    user: PublicUser


class LogoutResponse(BaseModel):
    success: bool = True


class TaskCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    due_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    due_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    priority: int = Field(default=2, ge=1, le=3)


class TaskPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    due_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    due_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    priority: int | None = Field(default=None, ge=1, le=3)
    status: str | None = Field(default=None, pattern=r"^(pending|completed|cancelled)$")


class TaskResponse(BaseModel):
    id: int
    title: str
    description: str | None
    due_date: str | None
    due_time: str | None
    priority: int
    status: str
    source: str
    created_at: str
    updated_at: str
    completed_at: str | None


class TaskListResponse(BaseModel):
    items: list[TaskResponse]
    limit: int
    offset: int



class SchoolResponse(BaseModel):
    id: int
    name: str
    city: str | None


class SchoolClassResponse(BaseModel):
    id: int
    school_id: int
    name: str
    grade: int
    letter: str
    academic_year_id: int
    academic_year_name: str


class RegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    school_id: int = Field(gt=0)
    class_id: int = Field(gt=0)
    academic_year_id: int = Field(gt=0)


class StudentProfileResponse(BaseModel):
    school_id: int
    school_name: str
    class_id: int
    class_name: str
    grade: int
    letter: str
    academic_year_id: int
    academic_year_name: str


class RegistrationStatusResponse(BaseModel):
    registered: bool
    profile: StudentProfileResponse | None = None


class ScheduleLessonResponse(BaseModel):
    id: int
    lesson_date: str
    weekday: int
    lesson_number: int
    subject: str
    starts_at: str | None
    ends_at: str | None
    room: str | None


class ScheduleDayResponse(BaseModel):
    date: str
    lessons: list[ScheduleLessonResponse]


class ScheduleWeekResponse(BaseModel):
    days: list[ScheduleDayResponse]


class HomeworkResponse(BaseModel):
    id: int
    subject: str
    assigned_date: str
    due_date: str | None
    description: str
    status: str
    updated_at: str | None


class HomeworkListResponse(BaseModel):
    items: list[HomeworkResponse]
    limit: int
    offset: int


class HomeworkStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = Field(pattern=r"^(pending|completed)$")


class GradeResponse(BaseModel):
    id: int
    subject: str
    value: str
    grade_date: str
    assessment_type: str | None
    comment: str | None


class GradeListResponse(BaseModel):
    items: list[GradeResponse]
    limit: int
    offset: int


class AssessmentResponse(BaseModel):
    id: int
    subject: str
    assessment_type: str
    title: str
    description: str | None
    scheduled_date: str


class SchoolUpdateResponse(BaseModel):
    id: int
    event_type: str
    subject: str | None
    title: str | None
    description: str | None
    event_date: str | None
    assessment_type: str | None
    created_at: str


class SchoolUpdateListResponse(BaseModel):
    items: list[SchoolUpdateResponse]
    next_after_id: int


class AssessmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_id: int = Field(gt=0)
    academic_year_id: int = Field(gt=0)
    subject_id: int = Field(gt=0)
    assessment_type: str = Field(min_length=1, max_length=60)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    scheduled_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")

    @field_validator("assessment_type", "title")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Поле не может быть пустым")
        return value

    @field_validator("scheduled_date")
    @classmethod
    def validate_calendar_date(cls, value: str) -> str:
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("Ожидается существующая дата в формате YYYY-MM-DD") from exc
        return value
