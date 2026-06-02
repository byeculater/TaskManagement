from fastapi import APIRouter

from app.api.groups import router as groups_router
from app.api.runs import router as runs_router
from app.api.schedules import router as schedules_router
from app.api.tasks import router as tasks_router
from app.api.workers import router as workers_router
from app.handlers.registry import list_handlers
from app.schemas import (
    HandlerInfoResponse,
    HandlerListResponse,
    HealthResponse,
)

router = APIRouter(prefix="/api/v1")


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/handlers", response_model=HandlerListResponse)
def get_handlers() -> HandlerListResponse:
    items = [
        HandlerInfoResponse(
            name=h.name,
            description=h.description,
            params_schema=h.params_schema,
        )
        for h in list_handlers()
    ]
    return HandlerListResponse(items=items)


router.include_router(groups_router)
router.include_router(runs_router)
router.include_router(tasks_router)
router.include_router(workers_router)
router.include_router(schedules_router)
