import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    UUID,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.enums import TaskRunStatus, TaskStatus, TriggerType, WorkerStatus


def _str_enum_column(enum_cls: type[enum.Enum], **kwargs):
    """VARCHAR-backed enum: persists .value, returns enum members on load."""
    return mapped_column(
        SAEnum(
            enum_cls,
            native_enum=False,
            length=32,
            values_callable=lambda members: [m.value for m in members],
        ),
        **kwargs,
    )


class Base(DeclarativeBase):
    pass


class TaskGroup(Base):
    __tablename__ = "task_groups"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    tasks: Mapped[list["Task"]] = relationship(back_populates="group")


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("task_groups.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    handler: Mapped[str] = mapped_column(String(64), nullable=False)
    params: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    retry_base_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    status: Mapped[TaskStatus] = _str_enum_column(TaskStatus, nullable=False, default=TaskStatus.CREATED)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    group: Mapped[TaskGroup | None] = relationship(back_populates="tasks")
    schedules: Mapped[list["TaskSchedule"]] = relationship(back_populates="task")
    runs: Mapped[list["TaskRun"]] = relationship(back_populates="task")


class TaskSchedule(Base):
    __tablename__ = "task_schedules"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=False)
    cron_expr: Mapped[str] = mapped_column(String(128), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Shanghai")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    task: Mapped[Task] = relationship(back_populates="schedules")


class TaskRun(Base):
    __tablename__ = "task_runs"
    __table_args__ = (
        Index(
            "ix_task_runs_one_active_per_task",
            "task_id",
            unique=True,
            postgresql_where=(
                f"status IN ('{TaskRunStatus.PENDING.value}', '{TaskRunStatus.DISPATCHED.value}', "
                f"'{TaskRunStatus.RUNNING.value}', '{TaskRunStatus.STOPPING.value}', "
                f"'{TaskRunStatus.RETRY_WAIT.value}')"
            ),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[TaskRunStatus] = _str_enum_column(
        TaskRunStatus, nullable=False, default=TaskRunStatus.PENDING
    )
    trigger_type: Mapped[TriggerType] = _str_enum_column(TriggerType, nullable=False)
    worker_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("workers.id"), nullable=True)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retry_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recovery_source_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("task_runs.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    task: Mapped[Task] = relationship(back_populates="runs")
    worker: Mapped["Worker | None"] = relationship(back_populates="runs")
    checkpoints: Mapped[list["TaskCheckpoint"]] = relationship(back_populates="run")
    log_chunks: Mapped[list["TaskLogChunk"]] = relationship(back_populates="run")
    lease: Mapped["WorkerLease | None"] = relationship(back_populates="run", uselist=False)


class TaskCheckpoint(Base):
    __tablename__ = "task_checkpoints"
    __table_args__ = (UniqueConstraint("run_id", "sequence", name="uq_checkpoint_run_sequence"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("task_runs.id"), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    run: Mapped[TaskRun] = relationship(back_populates="checkpoints")


class TaskLogChunk(Base):
    __tablename__ = "task_log_chunks"
    __table_args__ = (UniqueConstraint("run_id", "byte_offset", name="uq_log_chunk_run_offset"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("task_runs.id"), nullable=False)
    byte_offset: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    run: Mapped[TaskRun] = relationship(back_populates="log_chunks")


class Worker(Base):
    __tablename__ = "workers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    hostname: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[WorkerStatus] = _str_enum_column(WorkerStatus, nullable=False, default=WorkerStatus.ACTIVE)
    last_heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    runs: Mapped[list[TaskRun]] = relationship(back_populates="worker")
    leases: Mapped[list["WorkerLease"]] = relationship(back_populates="worker")


class WorkerLease(Base):
    __tablename__ = "worker_leases"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("task_runs.id"), nullable=False, unique=True
    )
    worker_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("workers.id"), nullable=False)
    leased_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    run: Mapped[TaskRun] = relationship(back_populates="lease")
    worker: Mapped[Worker] = relationship(back_populates="leases")
