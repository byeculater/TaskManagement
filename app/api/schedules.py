from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas import (
    ScheduleResponse,
    UpdateScheduleRequest,
)
from app.services import (
    ScheduleService,
)

router = APIRouter(prefix="/schedules", tags=["Schedules"])


@router.patch("/{schedule_id}", response_model=ScheduleResponse)
def update_schedule(
    schedule_id: UUID,
    body: UpdateScheduleRequest,
    db: Session = Depends(get_db),
) -> ScheduleResponse:
    schedule = ScheduleService.update(db, schedule_id, body.cron_expr, body.timezone, body.enabled)
    return ScheduleResponse.model_validate(schedule)


@router.delete("/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: UUID, db: Session = Depends(get_db)) -> None:
    ScheduleService.delete(db, schedule_id)
