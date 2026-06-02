"""Integration tests for multi-task assignment and concurrency rules.

Requires PostgreSQL with migrations applied (see README).
"""

import threading
import uuid

from sqlalchemy import func, select

from app.db.models import TaskRun
from app.db.session import SessionLocal
from app.enums import TaskRunStatus, TriggerType
from app.services import ExecutionService, TaskService, WorkerService


def _create_sleep_task(db, name: str) -> uuid.UUID:
    task = TaskService.create(
        db,
        name=name,
        handler="sleep_steps",
        params={"steps": 1, "delay_seconds": 0},
        group_id=None,
        max_retries=3,
        retry_base_seconds=5,
    )
    return task.id


def _trigger_manual(db, task_id: uuid.UUID) -> TaskRun:
    return ExecutionService.trigger(db, task_id, TriggerType.MANUAL)


def test_assign_pending_runs_balances_across_workers(db) -> None:
    """Multiple tasks should be assigned in one tick and spread across workers."""
    for i in range(3):
        WorkerService.register(db, f"worker-{i}")

    task_count = 6
    for i in range(task_count):
        task_id = _create_sleep_task(db, f"parallel-task-{i}")
        _trigger_manual(db, task_id)

    assigned = WorkerService.assign_pending_runs(db)
    assert assigned == task_count

    runs = list(db.scalars(select(TaskRun)).all())
    assert len(runs) == task_count
    assert all(r.status == TaskRunStatus.DISPATCHED for r in runs)
    assert all(r.worker_id is not None for r in runs)

    load_by_worker: dict[uuid.UUID, int] = {}
    for run in runs:
        load_by_worker[run.worker_id] = load_by_worker.get(run.worker_id, 0) + 1

    assert len(load_by_worker) == 3
    assert set(load_by_worker.values()) == {2}


def test_single_worker_can_run_multiple_runs_concurrently(db) -> None:
    """One worker may hold several RUNNING runs at the same time (multi-threaded execution)."""
    worker = WorkerService.register(db, "solo-worker")
    run_count = 5
    run_ids: list[uuid.UUID] = []

    for i in range(run_count):
        task_id = _create_sleep_task(db, f"solo-task-{i}")
        run = _trigger_manual(db, task_id)
        run_ids.append(run.id)

    assert WorkerService.assign_pending_runs(db) == run_count

    # Workers + main thread: all ack, main verifies RUNNING count, then workers complete.
    gate = threading.Barrier(run_count + 1)

    def ack_and_hold(run_id: uuid.UUID) -> None:
        session = SessionLocal()
        try:
            WorkerService.ack_run(session, worker.id, run_id)
            # print(f"Run {str(run_id)[:8]}... acknowledged.")
            gate.wait()
            gate.wait()
            WorkerService.complete_run(session, worker.id, run_id, {"completed_steps": 1})
            # print(f"Run {str(run_id)[:8]}... completed.")
        finally:
            session.close()

    threads = [threading.Thread(target=ack_and_hold, args=(run_id,)) for run_id in run_ids]
    for thread in threads:
        thread.start()

    gate.wait()
    concurrent_running = db.scalar(
        select(func.count())
        .select_from(TaskRun)
        .where(
            TaskRun.worker_id == worker.id,
            TaskRun.status == TaskRunStatus.RUNNING,
        )
    )
    assert concurrent_running == run_count
    gate.wait()

    for thread in threads:
        thread.join(timeout=10)
        assert not thread.is_alive()

    succeeded = db.scalar(
        select(func.count())
        .select_from(TaskRun)
        .where(
            TaskRun.worker_id == worker.id,
            TaskRun.status == TaskRunStatus.SUCCEEDED,
        )
    )
    assert succeeded == run_count


def test_same_task_rejects_concurrent_execute(client) -> None:
    """A task cannot start a second run while one is already active."""
    create_resp = client.post(
        "/api/v1/tasks",
        json={
            "name": "exclusive-task",
            "handler": "sleep_steps",
            "params": {"steps": 3, "delay_seconds": 1},
        },
    )
    assert create_resp.status_code == 201
    task_id = create_resp.json()["id"]

    first = client.post(f"/api/v1/tasks/{task_id}/execute")
    assert first.status_code == 202
    assert first.json()["status"] == "PENDING"

    second = client.post(f"/api/v1/tasks/{task_id}/execute")
    assert second.status_code == 409
    assert second.json()["code"] == "TASK_ALREADY_RUNNING"
    assert "run_id" in second.json()["details"]
