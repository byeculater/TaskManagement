import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from croniter import croniter
from dateutil import tz
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import (
    Task,
    TaskCheckpoint,
    TaskGroup,
    TaskRun,
    TaskSchedule,
    Worker,
    WorkerLease,
)
from app.enums import ACTIVE_RUN_STATUSES, TaskRunStatus, TaskStatus, TriggerType, WorkerStatus
from app.exceptions import AppError
from app.handlers.registry import validate_handler_params


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _task_lock_key(task_id: uuid.UUID) -> int:
    digest = hashlib.sha256(str(task_id).encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _retry_delay(base_seconds: int, attempt: int) -> int:
    return min(base_seconds * (2**attempt), 300)


def compute_next_run(cron_expr: str, timezone_name: str, base: datetime | None = None) -> datetime:
    base = base or _utcnow()
    tzinfo = tz.gettz(timezone_name) or tz.UTC
    local_base = base.astimezone(tzinfo)
    cron = croniter(cron_expr, local_base)
    next_local = cron.get_next(datetime)
    if next_local.tzinfo is None:
        next_local = next_local.replace(tzinfo=tzinfo)
    return next_local.astimezone(UTC)


class GroupService:
    @staticmethod
    def create(db: Session, name: str, description: str | None) -> TaskGroup:
        group = TaskGroup(name=name, description=description)
        db.add(group)
        db.commit()
        db.refresh(group)
        return group

    @staticmethod
    def list_groups(db: Session, page: int, page_size: int) -> tuple[list[TaskGroup], int]:
        total = db.scalar(select(func.count()).select_from(TaskGroup)) or 0
        items = db.scalars(
            select(TaskGroup)
            .order_by(TaskGroup.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(items), total

    @staticmethod
    def get(db: Session, group_id: uuid.UUID) -> TaskGroup:
        group = db.get(TaskGroup, group_id)
        if not group:
            raise AppError("GROUP_NOT_FOUND", f"Group {group_id} not found", 404)
        return group


class TaskService:
    @staticmethod
    def create(
        db: Session,
        name: str,
        handler: str,
        params: dict,
        group_id: uuid.UUID | None,
        max_retries: int,
        retry_base_seconds: int,
    ) -> Task:
        validate_handler_params(handler, params)
        if group_id:
            GroupService.get(db, group_id)
        task = Task(
            name=name,
            handler=handler,
            params=params,
            group_id=group_id,
            max_retries=max_retries,
            retry_base_seconds=retry_base_seconds,
            status=TaskStatus.CREATED,
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        return task

    @staticmethod
    def get(db: Session, task_id: uuid.UUID) -> Task:
        task = db.get(Task, task_id)
        if not task:
            raise AppError("TASK_NOT_FOUND", f"Task {task_id} not found", 404)
        return task

    @staticmethod
    def list_tasks(
        db: Session,
        page: int,
        page_size: int,
        group_id: uuid.UUID | None = None,
        status: TaskStatus | None = None,
    ) -> tuple[list[Task], int]:
        query = select(Task)
        if group_id:
            query = query.where(Task.group_id == group_id)
        if status:
            query = query.where(Task.status == status)
        total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
        items = db.scalars(
            query.order_by(Task.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        ).all()
        return list(items), total


class ScheduleService:
    @staticmethod
    def create(db: Session, task_id: uuid.UUID, cron_expr: str, timezone_name: str, enabled: bool) -> TaskSchedule:
        task = TaskService.get(db, task_id)
        if not croniter.is_valid(cron_expr):
            raise AppError("INVALID_CRON", f"Invalid cron expression: {cron_expr}", 422)
        next_run = compute_next_run(cron_expr, timezone_name) if enabled else None
        schedule = TaskSchedule(
            task_id=task.id,
            cron_expr=cron_expr,
            timezone=timezone_name,
            enabled=enabled,
            next_run_at=next_run,
        )
        db.add(schedule)
        db.commit()
        db.refresh(schedule)
        return schedule

    @staticmethod
    def list_for_task(db: Session, task_id: uuid.UUID) -> list[TaskSchedule]:
        TaskService.get(db, task_id)
        return list(db.scalars(select(TaskSchedule).where(TaskSchedule.task_id == task_id)).all())

    @staticmethod
    def get(db: Session, schedule_id: uuid.UUID) -> TaskSchedule:
        schedule = db.get(TaskSchedule, schedule_id)
        if not schedule:
            raise AppError("SCHEDULE_NOT_FOUND", f"Schedule {schedule_id} not found", 404)
        return schedule

    @staticmethod
    def update(
        db: Session,
        schedule_id: uuid.UUID,
        cron_expr: str | None,
        timezone_name: str | None,
        enabled: bool | None,
    ) -> TaskSchedule:
        schedule = ScheduleService.get(db, schedule_id)
        if cron_expr is not None:
            if not croniter.is_valid(cron_expr):
                raise AppError("INVALID_CRON", f"Invalid cron expression: {cron_expr}", 422)
            schedule.cron_expr = cron_expr
        if timezone_name is not None:
            schedule.timezone = timezone_name
        if enabled is not None:
            schedule.enabled = enabled
        if schedule.enabled:
            schedule.next_run_at = compute_next_run(schedule.cron_expr, schedule.timezone)
        else:
            schedule.next_run_at = None
        db.commit()
        db.refresh(schedule)
        return schedule

    @staticmethod
    def delete(db: Session, schedule_id: uuid.UUID) -> None:
        schedule = ScheduleService.get(db, schedule_id)
        db.delete(schedule)
        db.commit()


class ExecutionService:
    @staticmethod
    def _active_run(db: Session, task_id: uuid.UUID) -> TaskRun | None:
        return db.scalar(
            select(TaskRun).where(
                TaskRun.task_id == task_id,
                TaskRun.status.in_(ACTIVE_RUN_STATUSES),
            )
        )

    @staticmethod
    def _latest_checkpoint_for_task(db: Session, task_id: uuid.UUID) -> dict | None:
        checkpoint = db.scalar(
            select(TaskCheckpoint)
            .join(TaskRun, TaskCheckpoint.run_id == TaskRun.id)
            .where(TaskRun.task_id == task_id)
            .order_by(TaskCheckpoint.created_at.desc())
            .limit(1)
        )
        return checkpoint.state if checkpoint else None

    @staticmethod
    def _latest_checkpoint_source_run(db: Session, task_id: uuid.UUID) -> uuid.UUID | None:
        checkpoint = db.scalar(
            select(TaskCheckpoint)
            .join(TaskRun, TaskCheckpoint.run_id == TaskRun.id)
            .where(TaskRun.task_id == task_id)
            .order_by(TaskCheckpoint.created_at.desc())
            .limit(1)
        )
        return checkpoint.run_id if checkpoint else None

    @staticmethod
    def trigger(
        db: Session,
        task_id: uuid.UUID,
        trigger_type: TriggerType,
        recovery_source_run_id: uuid.UUID | None = None,
    ) -> TaskRun:
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _task_lock_key(task_id)})

        task = TaskService.get(db, task_id)
        active = ExecutionService._active_run(db, task_id)
        if active:
            raise AppError(
                "TASK_ALREADY_RUNNING",
                f"Task {task_id} already has active run {active.id}",
                409,
                {"run_id": str(active.id)},
            )

        last_attempt = db.scalar(
            select(func.max(TaskRun.attempt)).where(TaskRun.task_id == task_id)
        ) or 0

        source_run_id = recovery_source_run_id
        if trigger_type == TriggerType.RECOVERY and not source_run_id:
            source_run_id = ExecutionService._latest_checkpoint_source_run(db, task_id)

        run = TaskRun(
            task_id=task.id,
            attempt=last_attempt + 1,
            status=TaskRunStatus.PENDING,
            trigger_type=trigger_type,
            recovery_source_run_id=source_run_id,
        )
        task.status = TaskStatus.PENDING
        db.add(run)
        db.commit()
        db.refresh(run)
        return run

    @staticmethod
    def stop(db: Session, task_id: uuid.UUID) -> tuple[Task, TaskRun | None]:
        task = TaskService.get(db, task_id)
        active = ExecutionService._active_run(db, task_id)
        if not active:
            return task, None
        if active.status in {TaskRunStatus.STOPPING, TaskRunStatus.STOPPED}:
            return task, active
        active.status = TaskRunStatus.STOPPING
        task.status = TaskStatus.STOPPING
        db.commit()
        db.refresh(task)
        db.refresh(active)
        return task, active

    @staticmethod
    def promote_retry(db: Session, run: TaskRun) -> TaskRun:
        run.status = TaskRunStatus.PENDING
        run.retry_after = None
        run.worker_id = None
        task = db.get(Task, run.task_id)
        if task:
            task.status = TaskStatus.PENDING
        db.commit()
        db.refresh(run)
        return run

    @staticmethod
    def handle_failure(db: Session, run: TaskRun, error_code: str, error_message: str, retryable: bool) -> TaskRun:
        task = db.get(Task, run.task_id)
        if not task:
            raise AppError("TASK_NOT_FOUND", f"Task {run.task_id} not found", 404)
        run.error_code = error_code
        run.error_message = error_message
        run.finished_at = _utcnow()

        if not retryable or run.attempt > task.max_retries:
            run.status = TaskRunStatus.FAILED
            task.status = TaskStatus.FAILED
        else:
            delay = _retry_delay(task.retry_base_seconds, run.attempt - 1)
            run.status = TaskRunStatus.RETRY_WAIT
            run.retry_after = _utcnow() + timedelta(seconds=delay)
            task.status = TaskStatus.PENDING

        if run.lease:
            db.delete(run.lease)
        db.commit()
        db.refresh(run)
        return run


class RunService:
    @staticmethod
    def get(db: Session, run_id: uuid.UUID) -> TaskRun:
        run = db.get(TaskRun, run_id)
        if not run:
            raise AppError("RUN_NOT_FOUND", f"Run {run_id} not found", 404)
        return run

    @staticmethod
    def list_for_task(db: Session, task_id: uuid.UUID, page: int, page_size: int) -> tuple[list[TaskRun], int]:
        TaskService.get(db, task_id)
        base = select(TaskRun).where(TaskRun.task_id == task_id)
        total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
        items = db.scalars(
            base.order_by(TaskRun.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        ).all()
        return list(items), total

    @staticmethod
    def list_checkpoints(db: Session, run_id: uuid.UUID) -> list[TaskCheckpoint]:
        RunService.get(db, run_id)
        return list(
            db.scalars(
                select(TaskCheckpoint)
                .where(TaskCheckpoint.run_id == run_id)
                .order_by(TaskCheckpoint.sequence.asc())
            ).all()
        )


class WorkerService:
    @staticmethod
    def register(db: Session, hostname: str) -> Worker:
        worker = Worker(hostname=hostname, status=WorkerStatus.ACTIVE, last_heartbeat_at=_utcnow())
        db.add(worker)
        db.commit()
        db.refresh(worker)
        return worker

    @staticmethod
    def list_workers(db: Session) -> list[Worker]:
        return list(db.scalars(select(Worker).order_by(Worker.registered_at.desc())).all())

    @staticmethod
    def get(db: Session, worker_id: uuid.UUID) -> Worker:
        worker = db.get(Worker, worker_id)
        if not worker:
            raise AppError("WORKER_NOT_FOUND", f"Worker {worker_id} not found", 404)
        return worker

    @staticmethod
    def heartbeat(db: Session, worker_id: uuid.UUID) -> Worker:
        worker = WorkerService.get(db, worker_id)
        worker.last_heartbeat_at = _utcnow()
        if worker.status == WorkerStatus.DEAD:
            worker.status = WorkerStatus.ACTIVE
        now = _utcnow()
        for lease in worker.leases:
            lease.expires_at = now + timedelta(seconds=settings.lease_duration_seconds)
        db.commit()
        db.refresh(worker)
        return worker

    @staticmethod
    def assign_pending_runs(db: Session) -> int:
        workers = db.scalars(
            select(Worker).where(Worker.status == WorkerStatus.ACTIVE)
        ).all()
        if not workers:
            return 0

        load = {w.id: len([l for l in w.leases if l.expires_at > _utcnow()]) for w in workers}
        assigned = 0
        pending_runs = db.scalars(
            select(TaskRun).where(TaskRun.status == TaskRunStatus.PENDING).order_by(TaskRun.created_at.asc())
        ).all()

        for run in pending_runs:
            worker_id = min(load.keys(), key=lambda k: load[k])
            worker = WorkerService.get(db, worker_id)
            task = db.get(Task, run.task_id)
            run.status = TaskRunStatus.DISPATCHED
            run.worker_id = worker.id
            if task:
                task.status = TaskStatus.RUNNING
            expires = _utcnow() + timedelta(seconds=settings.lease_duration_seconds)
            db.add(WorkerLease(run_id=run.id, worker_id=worker.id, expires_at=expires))
            load[worker_id] += 1
            assigned += 1

        if assigned:
            db.commit()
        return assigned

    @staticmethod
    def ack_run(db: Session, worker_id: uuid.UUID, run_id: uuid.UUID) -> TaskRun:
        run = RunService.get(db, run_id)
        if run.worker_id != worker_id:
            raise AppError("RUN_NOT_ASSIGNED", "Run not assigned to this worker", 409)
        if run.status != TaskRunStatus.DISPATCHED:
            raise AppError("INVALID_RUN_STATE", f"Cannot ack run in status {run.status}", 409)
        run.status = TaskRunStatus.RUNNING
        run.started_at = _utcnow()
        task = db.get(Task, run.task_id)
        if task:
            task.status = TaskStatus.RUNNING
        db.commit()
        db.refresh(run)
        return run

    @staticmethod
    def report_checkpoint(db: Session, worker_id: uuid.UUID, run_id: uuid.UUID, sequence: int, state: dict) -> TaskCheckpoint:
        run = RunService.get(db, run_id)
        if run.worker_id != worker_id:
            raise AppError("RUN_NOT_ASSIGNED", "Run not assigned to this worker", 409)
        existing = db.scalar(
            select(TaskCheckpoint).where(
                TaskCheckpoint.run_id == run_id,
                TaskCheckpoint.sequence == sequence,
            )
        )
        if existing:
            existing.state = state
            db.commit()
            db.refresh(existing)
            return existing
        cp = TaskCheckpoint(run_id=run_id, sequence=sequence, state=state)
        db.add(cp)
        db.commit()
        db.refresh(cp)
        return cp

    @staticmethod
    def complete_run(db: Session, worker_id: uuid.UUID, run_id: uuid.UUID, result: dict) -> TaskRun:
        run = RunService.get(db, run_id)
        if run.worker_id != worker_id:
            raise AppError("RUN_NOT_ASSIGNED", "Run not assigned to this worker", 409)
        run.status = TaskRunStatus.SUCCEEDED
        run.result = result
        run.finished_at = _utcnow()
        task = db.get(Task, run.task_id)
        if task:
            task.status = TaskStatus.SUCCEEDED
        if run.lease:
            db.delete(run.lease)
        db.commit()
        db.refresh(run)
        return run

    @staticmethod
    def fail_run(
        db: Session,
        worker_id: uuid.UUID,
        run_id: uuid.UUID,
        error_code: str,
        error_message: str,
        retryable: bool,
    ) -> TaskRun:
        run = RunService.get(db, run_id)
        if run.worker_id != worker_id:
            raise AppError("RUN_NOT_ASSIGNED", "Run not assigned to this worker", 409)
        return ExecutionService.handle_failure(db, run, error_code, error_message, retryable)

    @staticmethod
    def confirm_stopped(db: Session, worker_id: uuid.UUID, run_id: uuid.UUID) -> TaskRun:
        run = RunService.get(db, run_id)
        if run.worker_id != worker_id:
            raise AppError("RUN_NOT_ASSIGNED", "Run not assigned to this worker", 409)
        run.status = TaskRunStatus.STOPPED
        run.finished_at = _utcnow()
        task = db.get(Task, run.task_id)
        if task:
            task.status = TaskStatus.STOPPED
        if run.lease:
            db.delete(run.lease)
        db.commit()
        db.refresh(run)
        return run

    @staticmethod
    def get_checkpoint_for_run(db: Session, run: TaskRun) -> dict | None:
        if run.recovery_source_run_id:
            cp = db.scalar(
                select(TaskCheckpoint)
                .where(TaskCheckpoint.run_id == run.recovery_source_run_id)
                .order_by(TaskCheckpoint.sequence.desc())
                .limit(1)
            )
            if cp:
                return cp.state
        return ExecutionService._latest_checkpoint_for_task(db, run.task_id)


class SchedulerService:
    @staticmethod
    def process_schedules(db: Session) -> int:
        now = _utcnow()
        schedules = db.scalars(
            select(TaskSchedule).where(
                TaskSchedule.enabled.is_(True),
                TaskSchedule.next_run_at.is_not(None),
                TaskSchedule.next_run_at <= now,
            )
        ).all()
        triggered = 0
        for schedule in schedules:
            try:
                ExecutionService.trigger(db, schedule.task_id, TriggerType.SCHEDULED)
                schedule.last_run_at = now
                schedule.next_run_at = compute_next_run(schedule.cron_expr, schedule.timezone, now)
                triggered += 1
            except AppError as exc:
                if exc.code != "TASK_ALREADY_RUNNING":
                    raise
        if triggered:
            db.commit()
        return triggered

    @staticmethod
    def process_retries(db: Session) -> int:
        now = _utcnow()
        runs = db.scalars(
            select(TaskRun).where(
                TaskRun.status == TaskRunStatus.RETRY_WAIT,
                TaskRun.retry_after.is_not(None),
                TaskRun.retry_after <= now,
            )
        ).all()
        count = 0
        for run in runs:
            ExecutionService.promote_retry(db, run)
            count += 1
        return count

    @staticmethod
    def process_expired_leases(db: Session) -> int:
        now = _utcnow()
        expired = db.scalars(
            select(WorkerLease).where(WorkerLease.expires_at < now)
        ).all()
        recovered = 0
        for lease in expired:
            run = lease.run
            if run.status not in {TaskRunStatus.DISPATCHED, TaskRunStatus.RUNNING, TaskRunStatus.STOPPING}:
                db.delete(lease)
                continue
            run.status = TaskRunStatus.ORPHANED
            run.finished_at = now
            if lease.worker:
                lease.worker.status = WorkerStatus.DEAD
            db.delete(lease)
            try:
                ExecutionService.trigger(
                    db,
                    run.task_id,
                    TriggerType.RECOVERY,
                    recovery_source_run_id=run.id,
                )
                recovered += 1
            except AppError:
                pass
        if expired:
            db.commit()
        return recovered

    @staticmethod
    def mark_dead_workers(db: Session) -> int:
        cutoff = _utcnow() - timedelta(seconds=settings.heartbeat_timeout_seconds)
        workers = db.scalars(
            select(Worker).where(
                Worker.status == WorkerStatus.ACTIVE,
                Worker.last_heartbeat_at < cutoff,
            )
        ).all()
        for worker in workers:
            worker.status = WorkerStatus.DEAD
        if workers:
            db.commit()
        return len(workers)

    @staticmethod
    def tick(db: Session) -> dict[str, int]:
        return {
            "schedules": SchedulerService.process_schedules(db),
            "retries": SchedulerService.process_retries(db),
            "expired_leases": SchedulerService.process_expired_leases(db),
            "dead_workers": SchedulerService.mark_dead_workers(db),
            "assigned": WorkerService.assign_pending_runs(db),
        }
