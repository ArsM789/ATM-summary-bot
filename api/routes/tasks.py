"""Personal task endpoints. Every operation is scoped to the authenticated user."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from api.dependencies import AuthenticatedSession, get_authenticated_session
from api.schemas import TaskCreateRequest, TaskListResponse, TaskPatchRequest, TaskResponse
from database.task_models import Task
from services.task_service import TaskValidationError


router = APIRouter(prefix="/tasks", tags=["tasks"])


def task_response(task: Task) -> TaskResponse:
    return TaskResponse(
        id=task.id,
        title=task.title,
        description=task.description,
        due_date=task.due_date,
        due_time=task.due_time,
        priority=task.priority,
        status=task.status,
        source=task.source,
        created_at=task.created_at,
        updated_at=task.updated_at,
        completed_at=task.completed_at,
    )


def _validation_error(exc: TaskValidationError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


@router.get("", response_model=TaskListResponse)
async def list_tasks(
    request: Request,
    task_status: str | None = Query(default=None, alias="status"),
    due_from: str | None = None,
    due_to: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> TaskListResponse:
    try:
        tasks = await request.app.state.tasks.list_for_user(
            session.user.telegram_id,
            status=task_status,
            due_from=due_from,
            due_to=due_to,
            limit=limit,
            offset=offset,
        )
    except TaskValidationError as exc:
        raise _validation_error(exc) from exc
    return TaskListResponse(items=[task_response(task) for task in tasks], limit=limit, offset=offset)


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: TaskCreateRequest,
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> TaskResponse:
    try:
        task = await request.app.state.tasks.create(
            session.user.telegram_id,
            title=payload.title,
            description=payload.description,
            due_date=payload.due_date,
            due_time=payload.due_time,
            priority=payload.priority,
            source="miniapp",
        )
    except TaskValidationError as exc:
        raise _validation_error(exc) from exc
    return task_response(task)


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: int,
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> TaskResponse:
    task = await request.app.state.tasks.get(session.user.telegram_id, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Задача не найдена")
    return task_response(task)


@router.patch("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: int,
    payload: TaskPatchRequest,
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> TaskResponse:
    try:
        task = await request.app.state.tasks.update(
            session.user.telegram_id,
            task_id,
            payload.model_dump(exclude_unset=True),
        )
    except TaskValidationError as exc:
        raise _validation_error(exc) from exc
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Задача не найдена")
    return task_response(task)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: int,
    request: Request,
    session: AuthenticatedSession = Depends(get_authenticated_session),
) -> Response:
    deleted = await request.app.state.tasks.delete(session.user.telegram_id, task_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Задача не найдена")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
