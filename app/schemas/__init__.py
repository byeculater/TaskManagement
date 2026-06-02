from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ErrorResponse(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class PaginatedMeta(BaseModel):
    page: int
    page_size: int
    total: int


def bulid_paginated_meta(page: int, page_size: int, total: int) -> PaginatedMeta:
    return PaginatedMeta(page=page, page_size=page_size, total=total)


class GroupCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = None


class GroupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
    created_at: datetime


class GroupListResponse(BaseModel):
    items: list[GroupResponse]
    meta: PaginatedMeta


class CreateTaskRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    handler: str = Field(min_length=1, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    group_id: UUID | None = None
    max_retries: int = Field(default=3, ge=0, le=10)
    retry_base_seconds: int = Field(default=5, ge=1, le=300)


class TaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    group_id: UUID | None
    name: str
    handler: str
    params: dict[str, Any]
    max_retries: int
    retry_base_seconds: int
    status: str
    created_at: datetime
    updated_at: datetime


class TaskListResponse(BaseModel):
    items: list[TaskResponse]
    meta: PaginatedMeta


class ExecuteResponse(BaseModel):
    task_id: UUID
    run_id: UUID
    status: str
    trigger_type: str


class StopResponse(BaseModel):
    task_id: UUID
    run_id: UUID | None
    status: str


class CreateScheduleRequest(BaseModel):
    cron_expr: str = Field(min_length=1, max_length=128)
    timezone: str = Field(default="Asia/Shanghai", max_length=64)
    enabled: bool = True


class UpdateScheduleRequest(BaseModel):
    cron_expr: str | None = Field(default=None, min_length=1, max_length=128)
    timezone: str | None = Field(default=None, max_length=64)
    enabled: bool | None = None


class ScheduleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    cron_expr: str
    timezone: str
    enabled: bool
    next_run_at: datetime | None
    last_run_at: datetime | None


class RunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    task_id: UUID
    attempt: int
    status: str
    trigger_type: str
    worker_id: UUID | None
    result: dict[str, Any] | None
    error_code: str | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    retry_after: datetime | None


class RunListResponse(BaseModel):
    items: list[RunResponse]
    meta: PaginatedMeta


class CheckpointResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_id: UUID
    sequence: int
    state: dict[str, Any]
    created_at: datetime


class LogPageResponse(BaseModel):
    run_id: UUID
    cursor: int
    next_cursor: int
    has_more: bool
    content: str


class LogTailResponse(BaseModel):
    run_id: UUID
    lines: int
    content: str


class WorkerRegisterRequest(BaseModel):
    hostname: str = Field(min_length=1, max_length=256)


class WorkerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    hostname: str
    status: str
    last_heartbeat_at: datetime
    registered_at: datetime


class WorkerRegisterResponse(BaseModel):
    worker: WorkerResponse


class CheckpointReportRequest(BaseModel):
    sequence: int = Field(ge=0)
    state: dict[str, Any]


class CompleteRunRequest(BaseModel):
    result: dict[str, Any] = Field(default_factory=dict)


class FailRunRequest(BaseModel):
    error_code: str
    error_message: str
    retryable: bool = False


class HandlerInfoResponse(BaseModel):
    name: str
    description: str
    params_schema: dict[str, Any]


class HandlerListResponse(BaseModel):
    items: list[HandlerInfoResponse]


class HealthResponse(BaseModel):
    status: str
