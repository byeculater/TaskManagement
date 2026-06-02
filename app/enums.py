import enum


class TaskStatus(str, enum.Enum):
    CREATED = "CREATED"
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    STOPPED = "STOPPED"


class TaskRunStatus(str, enum.Enum):
    PENDING = "PENDING"
    DISPATCHED = "DISPATCHED"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    RETRY_WAIT = "RETRY_WAIT"
    ORPHANED = "ORPHANED"


class TriggerType(str, enum.Enum):
    MANUAL = "MANUAL"
    SCHEDULED = "SCHEDULED"
    RECOVERY = "RECOVERY"
    RETRY = "RETRY"


class WorkerStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    DEAD = "DEAD"


ACTIVE_RUN_STATUSES = frozenset(
    {
        TaskRunStatus.PENDING,
        TaskRunStatus.DISPATCHED,
        TaskRunStatus.RUNNING,
        TaskRunStatus.STOPPING,
        TaskRunStatus.RETRY_WAIT,
    }
)
