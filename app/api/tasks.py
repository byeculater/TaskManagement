from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.enums import TaskStatus
from app.schemas import (
    CreateScheduleRequest,
    CreateTaskRequest,
    ExecuteResponse,
    RunListResponse,
    RunResponse,
    ScheduleResponse,
    StopResponse,
    TaskListResponse,
    TaskResponse,
    bulid_paginated_meta,
)
from app.services import (
    ExecutionService,
    RunService,
    ScheduleService,
    TaskService,
)

router = APIRouter(prefix="/tasks", tags=["Tasks"])


@router.post("", response_model=TaskResponse, status_code=201)
def create_task(body: CreateTaskRequest, db: Session = Depends(get_db)) -> TaskResponse:
    task = TaskService.create(
        db,
        body.name,
        body.handler,
        body.params,
        body.group_id,
        body.max_retries,
        body.retry_base_seconds,
    )
    return TaskResponse.model_validate(task)


@router.get("", response_model=TaskListResponse)
def list_tasks(
    group_id: UUID | None = None,
    status: TaskStatus | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> TaskListResponse:
    items, total = TaskService.list_tasks(db, page, page_size, group_id, status)
    return TaskListResponse(
        items=[TaskResponse.model_validate(t) for t in items],
        meta=bulid_paginated_meta(page, page_size, total),
    )


@router.get("/{task_id}", response_model=TaskResponse)
def get_task(task_id: UUID, db: Session = Depends(get_db)) -> TaskResponse:
    return TaskResponse.model_validate(TaskService.get(db, task_id))


@router.post("/{task_id}/execute", response_model=ExecuteResponse, status_code=202)
def execute_task(task_id: UUID, db: Session = Depends(get_db)) -> ExecuteResponse:
    from app.enums import TriggerType

    run = ExecutionService.trigger(db, task_id, TriggerType.MANUAL)
    return ExecuteResponse(
        task_id=task_id,
        run_id=run.id,
        status=run.status.value,
        trigger_type=run.trigger_type.value,
    )


@router.post("/{task_id}/stop", response_model=StopResponse)
def stop_task(task_id: UUID, db: Session = Depends(get_db)) -> StopResponse:
    task, run = ExecutionService.stop(db, task_id)
    return StopResponse(
        task_id=task.id,
        run_id=run.id if run else None,
        status=task.status.value,
    )


@router.post("/{task_id}/schedules", response_model=ScheduleResponse, status_code=201)
def create_schedule(
    task_id: UUID,
    body: CreateScheduleRequest,
    db: Session = Depends(get_db),
) -> ScheduleResponse:
    schedule = ScheduleService.create(db, task_id, body.cron_expr, body.timezone, body.enabled)
    return ScheduleResponse.model_validate(schedule)


@router.get("/{task_id}/schedules", response_model=list[ScheduleResponse])
def list_schedules(task_id: UUID, db: Session = Depends(get_db)) -> list[ScheduleResponse]:
    schedules = ScheduleService.list_for_task(db, task_id)
    return [ScheduleResponse.model_validate(s) for s in schedules]


@router.get("/{task_id}/runs", response_model=RunListResponse)
def list_runs(
    task_id: UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> RunListResponse:
    items, total = RunService.list_for_task(db, task_id, page, page_size)
    return RunListResponse(
        items=[RunResponse.model_validate(r) for r in items],
        meta=bulid_paginated_meta(page, page_size, total),
    )
