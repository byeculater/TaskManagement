from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.config import settings
from app.db.session import get_db
from app.schemas import (
    CheckpointResponse,
    LogPageResponse,
    LogTailResponse,
    RunResponse,
)
from app.services import (
    RunService,
)
from app.services.logs import LogService

router = APIRouter(prefix="/runs", tags=["Runs"])


@router.get("/{run_id}", response_model=RunResponse)
def get_run(run_id: UUID, db: Session = Depends(get_db)) -> RunResponse:
    return RunResponse.model_validate(RunService.get(db, run_id))


@router.get("/{run_id}/checkpoints", response_model=list[CheckpointResponse])
def list_checkpoints(run_id: UUID, db: Session = Depends(get_db)) -> list[CheckpointResponse]:
    checkpoints = RunService.list_checkpoints(db, run_id)
    return [CheckpointResponse.model_validate(c) for c in checkpoints]


@router.get("/{run_id}/logs", response_model=LogPageResponse)
def get_logs(
    run_id: UUID,
    cursor: int = Query(0, ge=0),
    limit: int = Query(settings.log_page_default_bytes, ge=1),
    db: Session = Depends(get_db),
) -> LogPageResponse:
    content, next_cursor, has_more = LogService.read_page(db, run_id, cursor, limit)
    return LogPageResponse(
        run_id=run_id,
        cursor=cursor,
        next_cursor=next_cursor,
        has_more=has_more,
        content=content,
    )


@router.get("/{run_id}/logs/tail", response_model=LogTailResponse)
def tail_logs(
    run_id: UUID,
    lines: int = Query(settings.log_tail_default_lines, ge=1),
    db: Session = Depends(get_db),
) -> LogTailResponse:
    content = LogService.read_tail(db, run_id, lines)
    return LogTailResponse(run_id=run_id, lines=lines, content=content)
