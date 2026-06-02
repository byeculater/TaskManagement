# Task Management — Task Distribution Platform

A task management and distribution system with scheduling, retry, checkpoint recovery, and large-log-safe viewing.

## Features

- Task lifecycle: create, execute (manual/scheduled), stop
- Task groups for batch listing
- Cron schedules with enable/disable
- Checkpoint-based recovery after worker failure
- Exponential backoff retry
- Paginated log read and tail (no full-file reads)

## Prerequisites

- Python 3.12+
- PostgreSQL 14+

## Setup

```bash
# Install dependencies
pip install -e ".[dev]"

# Copy environment config
cp .env.example .env

# Create database
createdb taksmanagement

# Run migrations
alembic upgrade head
```

## Start Services

Open three terminals:

```bash
# Terminal 1 — API
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

```bash
# Terminal 2 — Scheduler
python -m app.scheduler
```

```bash
# Terminal 3 — Worker (can run multiple instances)
python -m app.worker
```

## Run End-to-End Demo

With all three services running:

```bash
python scripts/demo_e2e.py
```

This creates a task group, creates a `sleep_steps` task, executes it, polls until completion, and prints logs/checkpoints.

## Manual API Example

```bash
# Create task
curl -X POST http://localhost:8000/api/v1/tasks \
  -H "Content-Type: application/json" \
  -d '{"name":"task1","handler":"sleep_steps","params":{"steps":5,"delay_seconds":1}}'

# Execute (replace TASK_ID)
curl -X POST http://localhost:8000/api/v1/tasks/TASK_ID/execute

# Check run (replace RUN_ID)
curl http://localhost:8000/api/v1/runs/RUN_ID

# Tail logs
curl "http://localhost:8000/api/v1/runs/RUN_ID/logs/tail?lines=50"
```

## Run Tests

```bash
pytest
```

## Architecture

- **API** (`app.main`) — REST endpoints for tasks, schedules, runs, logs, workers
- **Scheduler** (`app.scheduler`) — polls DB for schedules, retries, expired leases, assigns pending runs
- **Worker** (`app.worker`) — registers, heartbeats, executes handlers, reports checkpoints

See [docs/DOMAIN.md](docs/DOMAIN.md) for the full domain model and API reference.

## Large Log Handling

Logs are stored as append-only chunks in PostgreSQL (`task_log_chunks`) and mirrored to files under `LOG_DIR`. The API reads by byte offset (`cursor` + `limit`) or tails the last N lines — never loading the entire log into memory.

## Configuration


| Variable                          | Default                    | Description             |
| --------------------------------- | -------------------------- | ----------------------- |
| `DATABASE_URL`                    | `postgresql+psycopg://...` | PostgreSQL connection   |
| `API_BASE_URL`                    | `http://localhost:8000`    | Worker → API base URL   |
| `SCHEDULER_POLL_INTERVAL_SECONDS` | 2                          | Scheduler poll interval |
| `LEASE_DURATION_SECONDS`          | 30                         | Worker lease TTL        |
| `HEARTBEAT_TIMEOUT_SECONDS`       | 30                         | Worker dead detection   |


## Built-in Handlers


| Handler          | Params                   |
| ---------------- | ------------------------ |
| `sleep_steps`    | `steps`, `delay_seconds` |
| `fail_retryable` | `fail_count`             |
| `fail_fatal`     | —                        |


