# Step 1: Domain Model and API Reference

This document captures the domain model and REST API contract for the task management platform.

## Technology Stack

- Python 3.12 + FastAPI
- PostgreSQL (scheduling locks, heartbeat, queue via DB polling + advisory locks)
- Scheduler process + one or more worker processes
- Built-in script handlers with JSON parameters
- Checkpoint-based recovery after worker failure

## Entities


| Entity         | Purpose                                         |
| -------------- | ----------------------------------------------- |
| TaskGroup      | Groups related tasks for batch listing          |
| Task           | Task definition (handler, params, retry policy) |
| TaskSchedule   | Cron schedule for automatic execution           |
| TaskRun        | Single execution attempt                        |
| TaskCheckpoint | Checkpoint state for resume-after-failure       |
| TaskLogChunk   | Append-only log storage (large log safe)        |
| Worker         | Execution node                                  |
| WorkerLease    | Run lease with expiry for orphan detection      |


## Task Status (definition level)

`CREATED` → `PENDING` → `RUNNING` → `SUCCEEDED` / `FAILED` / `STOPPED`

Also: `STOPPING` while waiting for worker acknowledgement.

Concurrent execute rejected with HTTP 409 when an active run exists.

## TaskRun Status (execution level)

`PENDING` → `DISPATCHED` → `RUNNING` → `SUCCEEDED` / `FAILED` / `STOPPED`

Failure path: `FAILED` → `RETRY_WAIT` → `PENDING` (if retries remain)

Orphan path: `RUNNING` → `ORPHANED` → new recovery run created

## Retry Policy

- Max retries: `max_retries` (default 3, excluding first attempt)
- Backoff: `min(retry_base_seconds * 2^attempt, 300)` seconds
- Retryable: `RetryableError`; Fatal: `FatalError`; Stop: no retry

## Recovery Policy

Workers report checkpoints during execution. When a lease expires:

1. Run marked `ORPHANED`
2. New run created with `trigger_type=RECOVERY`
3. Handler receives latest checkpoint state from orphaned run

## REST API (`/api/v1`)

### Groups

- `POST /groups` — create
- `GET /groups` — list (paginated)
- `GET /groups/{group_id}` — detail
- `GET /groups/{group_id}/tasks` — tasks in group

### Tasks

- `POST /tasks` — create
- `GET /tasks` — list (`group_id`, `status`, pagination)
- `GET /tasks/{task_id}` — detail
- `POST /tasks/{task_id}/execute` — manual trigger (202)
- `POST /tasks/{task_id}/stop` — stop active run

### Schedules

- `POST /tasks/{task_id}/schedules` — create
- `GET /tasks/{task_id}/schedules` — list
- `PATCH /schedules/{schedule_id}` — update/enable/disable
- `DELETE /schedules/{schedule_id}` — delete

### Runs

- `GET /tasks/{task_id}/runs` — history
- `GET /runs/{run_id}` — detail
- `GET /runs/{run_id}/checkpoints` — checkpoint list

### Logs

- `GET /runs/{run_id}/logs?cursor=&limit=` — paginated byte-offset read
- `GET /runs/{run_id}/logs/tail?lines=` — tail N lines

### Workers (internal)

- `POST /workers/register`
- `POST /workers/{worker_id}/heartbeat`
- `POST /workers/{worker_id}/runs/{run_id}/ack`
- `POST /workers/{worker_id}/runs/{run_id}/checkpoint`
- `POST /workers/{worker_id}/runs/{run_id}/complete`
- `POST /workers/{worker_id}/runs/{run_id}/fail`
- `POST /workers/{worker_id}/runs/{run_id}/stopped`
- `GET /workers` — list

### Utility

- `GET /handlers` — registered handlers
- `GET /health` — health check

## Error Response

```json
{
  "code": "TASK_NOT_FOUND",
  "message": "Task ... not found",
  "details": {}
}
```

## Handlers


| Name             | Description                                  |
| ---------------- | -------------------------------------------- |
| `sleep_steps`    | N-step sleep with checkpoint after each step |
| `fail_retryable` | Fail K times with RetryableError             |
| `fail_fatal`     | Immediate FatalError                         |


