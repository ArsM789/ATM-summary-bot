"""School profile, class schedule, homework and personal-grade API."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from api.dependencies import AuthenticatedSession, get_authenticated_session
from config import is_admin
from api.schemas import (
    GradeListResponse,
    GradeResponse,
    AssessmentResponse,
    AssessmentCreateRequest,
    SchoolUpdateResponse,
    SchoolUpdateListResponse,
    HomeworkListResponse,
    HomeworkResponse,
    HomeworkStatusRequest,
    RegistrationRequest,
    RegistrationStatusResponse,
    ScheduleDayResponse,
    ScheduleLessonResponse,
    ScheduleWeekResponse,
    SchoolClassResponse,
    SchoolResponse,
    StudentProfileResponse,
)
from database.school_models import GradeItem, HomeworkItem, StudentProfile, TimetableLesson
from database.school_repository import SchoolSelectionError
from services.school_services import StudentProfileRequired


router = APIRouter(tags=["school"])


def profile_response(profile: StudentProfile) -> StudentProfileResponse:
    return StudentProfileResponse(
        school_id=profile.school_id,
        school_name=profile.school_name,
        class_id=profile.class_id,
        class_name=profile.class_name,
        grade=profile.grade,
        letter=profile.letter,
        academic_year_id=profile.academic_year_id,
        academic_year_name=profile.academic_year_name,
    )


def lesson_response(lesson: TimetableLesson) -> ScheduleLessonResponse:
    return ScheduleLessonResponse(
        id=lesson.id, lesson_date=lesson.lesson_date, weekday=lesson.weekday,
        lesson_number=lesson.lesson_number, subject=lesson.subject,
        starts_at=lesson.starts_at, ends_at=lesson.ends_at, room=lesson.room,
    )


def homework_response(item: HomeworkItem) -> HomeworkResponse:
    return HomeworkResponse(
        id=item.id, subject=item.subject, assigned_date=item.assigned_date,
        due_date=item.due_date, description=item.description, status=item.status,
        updated_at=item.updated_at,
    )


def grade_response(item: GradeItem) -> GradeResponse:
    return GradeResponse(
        id=item.id, subject=item.subject, value=item.value, grade_date=item.grade_date,
        assessment_type=item.assessment_type, comment=item.comment,
    )


@router.get("/schools", response_model=list[SchoolResponse])
async def list_schools(
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> list[SchoolResponse]:
    schools = await request.app.state.school_data.list_schools()
    return [SchoolResponse(id=s.id, name=s.name, city=s.city) for s in schools]


@router.get("/schools/{school_id}/classes", response_model=list[SchoolClassResponse])
async def list_school_classes(
    school_id: int,
    request: Request,
    academic_year_id: int | None = None,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> list[SchoolClassResponse]:
    classes = await request.app.state.school_data.list_classes(school_id, academic_year_id)
    return [
        SchoolClassResponse(
            id=c.id, school_id=c.school_id, name=c.name, grade=c.grade,
            letter=c.letter, academic_year_id=c.academic_year_id,
            academic_year_name=c.academic_year_name,
        )
        for c in classes
    ]


@router.get("/registration/status", response_model=RegistrationStatusResponse)
async def registration_status(
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> RegistrationStatusResponse:
    profile = await request.app.state.registration.get_profile(session.user.telegram_id)
    return RegistrationStatusResponse(
        registered=profile is not None,
        profile=profile_response(profile) if profile else None,
    )


@router.post("/registration", response_model=RegistrationStatusResponse)
@router.patch("/registration", response_model=RegistrationStatusResponse)
async def save_registration(
    payload: RegistrationRequest,
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> RegistrationStatusResponse:
    try:
        profile = await request.app.state.registration.register(
            session.user.telegram_id,
            school_id=payload.school_id,
            class_id=payload.class_id,
            academic_year_id=payload.academic_year_id,
        )
    except SchoolSelectionError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return RegistrationStatusResponse(registered=True, profile=profile_response(profile))


async def _profile_required(exc: StudentProfileRequired) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.get("/schedule", response_model=ScheduleDayResponse)
async def get_schedule(
    request: Request,
    target_date: date = Query(alias="date"),
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> ScheduleDayResponse:
    try:
        lessons = await request.app.state.schedule.get_day(session.user.telegram_id, target_date)
    except StudentProfileRequired as exc:
        raise await _profile_required(exc)
    return ScheduleDayResponse(
        date=target_date.isoformat(),
        lessons=[lesson_response(item) for item in lessons],
    )


@router.get("/schedule/today", response_model=ScheduleDayResponse)
async def get_today_schedule(
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> ScheduleDayResponse:
    from services.time_service import now_in

    target_date = now_in(session.user.timezone).date()
    try:
        lessons = await request.app.state.schedule.get_day(session.user.telegram_id, target_date)
    except StudentProfileRequired as exc:
        raise await _profile_required(exc)
    return ScheduleDayResponse(
        date=target_date.isoformat(),
        lessons=[lesson_response(item) for item in lessons],
    )


@router.get("/schedule/week", response_model=ScheduleWeekResponse)
async def get_week_schedule(
    request: Request,
    start_date: date | None = None,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> ScheduleWeekResponse:
    from services.time_service import now_in

    anchor = start_date or now_in(session.user.timezone).date()
    try:
        days = await request.app.state.schedule.get_week(session.user.telegram_id, anchor)
    except StudentProfileRequired as exc:
        raise await _profile_required(exc)
    return ScheduleWeekResponse(
        days=[
            ScheduleDayResponse(date=day.isoformat(), lessons=[lesson_response(item) for item in items])
            for day, items in days
        ]
    )


@router.get("/homework", response_model=HomeworkListResponse)
async def list_homework(
    request: Request,
    due_from: date | None = None,
    due_to: date | None = None,
    subject_id: int | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> HomeworkListResponse:
    try:
        items = await request.app.state.homework.list_for_student(
            session.user.telegram_id, due_from=due_from, due_to=due_to,
            subject_id=subject_id, limit=limit, offset=offset,
        )
    except StudentProfileRequired as exc:
        raise await _profile_required(exc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return HomeworkListResponse(
        items=[homework_response(item) for item in items], limit=limit, offset=offset
    )


@router.get("/homework/{homework_id}", response_model=HomeworkResponse)
async def get_homework(
    homework_id: int,
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> HomeworkResponse:
    try:
        item = await request.app.state.homework.get_for_student(session.user.telegram_id, homework_id)
    except StudentProfileRequired as exc:
        raise await _profile_required(exc)
    if item is None:
        raise HTTPException(status_code=404, detail="Домашнее задание не найдено")
    return homework_response(item)


@router.patch("/homework/{homework_id}/status", response_model=HomeworkResponse)
async def update_homework_status(
    homework_id: int,
    payload: HomeworkStatusRequest,
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> HomeworkResponse:
    try:
        item = await request.app.state.homework.set_status(
            session.user.telegram_id, homework_id, payload.status
        )
    except StudentProfileRequired as exc:
        raise await _profile_required(exc)
    if item is None:
        raise HTTPException(status_code=404, detail="Домашнее задание не найдено")
    return homework_response(item)


@router.get("/grades", response_model=GradeListResponse)
async def list_grades(
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> GradeListResponse:
    items = await request.app.state.grades.list_for_student(
        session.user.telegram_id, limit=limit, offset=offset
    )
    return GradeListResponse(
        items=[grade_response(item) for item in items], limit=limit, offset=offset
    )


@router.get("/grades/{grade_id}", response_model=GradeResponse)
async def get_grade(
    grade_id: int,
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> GradeResponse:
    item = await request.app.state.grades.get_for_student(session.user.telegram_id, grade_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Оценка не найдена")
    return grade_response(item)


@router.get("/assessments", response_model=list[AssessmentResponse])
async def list_assessments(
    request: Request,
    date_from: date | None = None,
    date_to: date | None = None,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> list[AssessmentResponse]:
    profile = await request.app.state.registration.get_profile(session.user.telegram_id)
    if profile is None:
        raise HTTPException(status_code=409, detail="Сначала выбери школу и класс в регистрации")
    clauses = ["a.class_id = ?", "a.academic_year_id = ?"]
    params: list[object] = [profile.class_id, profile.academic_year_id]
    if date_from is not None:
        clauses.append("a.scheduled_date >= ?")
        params.append(date_from.isoformat())
    if date_to is not None:
        clauses.append("a.scheduled_date <= ?")
        params.append(date_to.isoformat())
    rows = await request.app.state.database.fetchall(
        f"""SELECT a.id, s.name AS subject, a.assessment_type, a.title,
                   a.description, a.scheduled_date
            FROM class_assessments a
            JOIN subjects s ON s.id = a.subject_id
            WHERE {' AND '.join(clauses)}
            ORDER BY a.scheduled_date, a.id
            LIMIT 100""",
        params,
    )
    return [
        AssessmentResponse(
            id=int(row["id"]), subject=row["subject"],
            assessment_type=row["assessment_type"], title=row["title"],
            description=row["description"], scheduled_date=row["scheduled_date"],
        )
        for row in rows
    ]



@router.post("/assessments", response_model=AssessmentResponse, status_code=201)
async def create_assessment(
    payload: AssessmentCreateRequest,
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> AssessmentResponse:
    settings = request.app.state.settings
    if not is_admin(session.user.telegram_id, settings.admin_id):
        raise HTTPException(status_code=403, detail="Недостаточно прав")
    valid = await request.app.state.database.fetchone(
        """SELECT s.name AS subject
           FROM classes c JOIN subjects s ON s.id = ?
           WHERE c.id = ? AND c.academic_year_id = ?
             AND c.school_id = s.school_id AND c.is_active = 1""",
        (payload.subject_id, payload.class_id, payload.academic_year_id),
    )
    if valid is None:
        raise HTTPException(status_code=422, detail="Класс, учебный год или предмет не связаны")
    async with request.app.state.database.transaction() as conn:
        cursor = await conn.execute(
            """INSERT INTO class_assessments
               (class_id, academic_year_id, subject_id, assessment_type, title,
                description, scheduled_date, source)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'manual')""",
            (payload.class_id, payload.academic_year_id, payload.subject_id,
             payload.assessment_type.strip(), payload.title.strip(),
             payload.description, payload.scheduled_date),
        )
        assessment_id = int(cursor.lastrowid)
    return AssessmentResponse(
        id=assessment_id, subject=valid["subject"], assessment_type=payload.assessment_type.strip(),
        title=payload.title.strip(), description=payload.description,
        scheduled_date=payload.scheduled_date,
    )


@router.get("/school/updates", response_model=SchoolUpdateListResponse)
async def list_school_updates(
    request: Request,
    after_id: int = Query(default=0, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> SchoolUpdateListResponse:
    profile = await request.app.state.registration.get_profile(session.user.telegram_id)
    if profile is None:
        raise HTTPException(status_code=409, detail="Сначала выбери школу и класс в регистрации")
    rows = await request.app.state.database.fetchall(
        """SELECT id, event_type, subject, title, description, event_date,
                  assessment_type, created_at
           FROM school_change_events
           WHERE class_id = ? AND academic_year_id = ? AND id > ?
           ORDER BY id LIMIT ?""",
        (profile.class_id, profile.academic_year_id, after_id, limit),
    )
    items = [
        SchoolUpdateResponse(
            id=int(row["id"]), event_type=row["event_type"], subject=row["subject"],
            title=row["title"], description=row["description"], event_date=row["event_date"],
            assessment_type=row["assessment_type"], created_at=row["created_at"],
        )
        for row in rows
    ]
    return SchoolUpdateListResponse(
        items=items, next_after_id=items[-1].id if items else after_id
    )
