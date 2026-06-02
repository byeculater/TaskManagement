from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas import (
    CheckpointReportRequest,
    CheckpointResponse,
    CompleteRunRequest,
    FailRunRequest,
    RunResponse,
    WorkerRegisterRequest,
    WorkerRegisterResponse,
    WorkerResponse,
)
from app.services import WorkerService

router = APIRouter(prefix="/workers", tags=["Workers"])


@router.post("/register", response_model=WorkerRegisterResponse, status_code=201)
def register_worker(
    body: WorkerRegisterRequest, db: Session = Depends(get_db)
) -> WorkerRegisterResponse:
    worker = WorkerService.register(db, body.hostname)
    return WorkerRegisterResponse(worker=WorkerResponse.model_validate(worker))


@router.get("", response_model=list[WorkerResponse])
def list_workers(db: Session = Depends(get_db)) -> list[WorkerResponse]:
    workers = WorkerService.list_workers(db)
    return [WorkerResponse.model_validate(w) for w in workers]


@router.post("/{worker_id}/heartbeat", response_model=WorkerResponse)
def heartbeat(worker_id: UUID, db: Session = Depends(get_db)) -> WorkerResponse:
    worker = WorkerService.heartbeat(db, worker_id)
    return WorkerResponse.model_validate(worker)


@router.post("/{worker_id}/runs/{run_id}/ack", response_model=RunResponse)
def ack_run(worker_id: UUID, run_id: UUID, db: Session = Depends(get_db)) -> RunResponse:
    run = WorkerService.ack_run(db, worker_id, run_id)
    return RunResponse.model_validate(run)


@router.post("/{worker_id}/runs/{run_id}/checkpoint", response_model=CheckpointResponse)
def report_checkpoint(
    worker_id: UUID,
    run_id: UUID,
    body: CheckpointReportRequest,
    db: Session = Depends(get_db),
) -> CheckpointResponse:
    cp = WorkerService.report_checkpoint(db, worker_id, run_id, body.sequence, body.state)
    return CheckpointResponse.model_validate(cp)


@router.post("/{worker_id}/runs/{run_id}/complete", response_model=RunResponse)
def complete_run(
    worker_id: UUID,
    run_id: UUID,
    body: CompleteRunRequest,
    db: Session = Depends(get_db),
) -> RunResponse:
    run = WorkerService.complete_run(db, worker_id, run_id, body.result)
    return RunResponse.model_validate(run)


@router.post("/{worker_id}/runs/{run_id}/fail", response_model=RunResponse)
def fail_run(
    worker_id: UUID,
    run_id: UUID,
    body: FailRunRequest,
    db: Session = Depends(get_db),
) -> RunResponse:
    run = WorkerService.fail_run(
        db, worker_id, run_id, body.error_code, body.error_message, body.retryable
    )
    return RunResponse.model_validate(run)


@router.post("/{worker_id}/runs/{run_id}/stopped", response_model=RunResponse)
def stopped_run(worker_id: UUID, run_id: UUID, db: Session = Depends(get_db)) -> RunResponse:
    run = WorkerService.confirm_stopped(db, worker_id, run_id)
    return RunResponse.model_validate(run)
