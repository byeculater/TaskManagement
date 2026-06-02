from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas import (
    GroupCreateRequest,
    GroupListResponse,
    GroupResponse,
    TaskListResponse,
    TaskResponse,
    bulid_paginated_meta,
)
from app.services import (
    GroupService,
    TaskService,
)

router = APIRouter(prefix="/groups", tags=["Groups"])


@router.post("", response_model=GroupResponse, status_code=201)
def create_group(body: GroupCreateRequest, db: Session = Depends(get_db)) -> GroupResponse:
    group = GroupService.create(db, body.name, body.description)
    return GroupResponse.model_validate(group)


@router.get("", response_model=GroupListResponse)
def list_groups(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> GroupListResponse:
    items, total = GroupService.list_groups(db, page, page_size)
    return GroupListResponse(
        items=[GroupResponse.model_validate(g) for g in items],
        meta=bulid_paginated_meta(page, page_size, total),
    )


@router.get("/{group_id}", response_model=GroupResponse)
def get_group(group_id: UUID, db: Session = Depends(get_db)) -> GroupResponse:
    return GroupResponse.model_validate(GroupService.get(db, group_id))


@router.get("/{group_id}/tasks", response_model=TaskListResponse)
def list_group_tasks(
    group_id: UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> TaskListResponse:
    items, total = TaskService.list_tasks(db, page, page_size, group_id=group_id)
    return TaskListResponse(
        items=[TaskResponse.model_validate(t) for t in items],
        meta=bulid_paginated_meta(page, page_size, total),
    )
