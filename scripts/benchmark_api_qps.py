"""API + DB throughput benchmark (no Scheduler / Worker required).

Measures HTTP request rate and latency for selected endpoints only.
Runs stay PENDING (execute mode) or are read-only (get/list/health).

Prerequisites:
  - API running: uvicorn app.main:app --host 0.0.0.0 --port 8000
  - PostgreSQL with migrations applied

Examples:
  python scripts/benchmark_api_qps.py health --requests 1000 --concurrency 50
  python scripts/benchmark_api_qps.py create_task --requests 500 --concurrency 20
  python scripts/benchmark_api_qps.py execute --requests 200 --concurrency 20
  python scripts/benchmark_api_qps.py get_task --requests 1000 --concurrency 50
  python scripts/benchmark_api_qps.py list_tasks --requests 500 --concurrency 20
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path
from uuid import UUID

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _bench_utils import BenchResult, run_concurrent  # noqa: E402

DEFAULT_BASE = "http://localhost:8000/api/v1"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="API + DB throughput benchmark")
    parser.add_argument(
        "endpoint",
        choices=("health", "create_task", "execute", "get_task", "list_tasks"),
        help="Endpoint workload to benchmark",
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE, help="API base URL")
    parser.add_argument("--requests", type=int, default=200, help="Total requests to send")
    parser.add_argument("--concurrency", type=int, default=20, help="Parallel workers")
    parser.add_argument(
        "--setup-tasks",
        type=int,
        default=0,
        help="Pre-create N tasks for execute/get_task (default: auto = --requests)",
    )
    return parser.parse_args()


def setup_tasks(base: str, count: int) -> list[UUID]:
    task_ids: list[UUID] = []
    with httpx.Client(timeout=60.0) as client:
        for i in range(count):
            r = client.post(
                f"{base}/tasks",
                json={
                    "name": f"api-bench-{i}",
                    "handler": "sleep_steps",
                    "params": {"steps": 1, "delay_seconds": 0},
                },
            )
            r.raise_for_status()
            task_ids.append(UUID(r.json()["id"]))
    return task_ids


_create_name_lock = threading.Lock()
_create_name_counter = 0
_thread_local = threading.local()
_pooled_clients: list[httpx.Client] = []
_pooled_clients_lock = threading.Lock()


def _thread_client() -> httpx.Client:
    client = getattr(_thread_local, "client", None)
    if client is None:
        client = httpx.Client(timeout=30.0)
        _thread_local.client = client
        with _pooled_clients_lock:
            _pooled_clients.append(client)
    return client


def _close_pooled_clients() -> None:
    with _pooled_clients_lock:
        for client in _pooled_clients:
            client.close()
        _pooled_clients.clear()


def bench_health(base: str, count: int, concurrency: int) -> BenchResult:
    def one(_i: int) -> tuple[bool, float]:
        t0 = time.perf_counter()
        try:
            r = _thread_client().get(f"{base}/health")
            ok = r.status_code == 200
        except Exception:
            ok = False
        return ok, (time.perf_counter() - t0) * 1000

    try:
        return run_concurrent("GET /health", count, concurrency, one)
    finally:
        _close_pooled_clients()


def bench_create_task(base: str, count: int, concurrency: int) -> BenchResult:
    def one(_i: int) -> tuple[bool, float]:
        global _create_name_counter
        t0 = time.perf_counter()
        try:
            with _create_name_lock:
                n = _create_name_counter
                _create_name_counter += 1
            r = _thread_client().post(
                f"{base}/tasks",
                json={
                    "name": f"api-bench-create-{n}",
                    "handler": "sleep_steps",
                    "params": {"steps": 1, "delay_seconds": 0},
                },
            )
            ok = r.status_code == 201
        except Exception:
            ok = False
        return ok, (time.perf_counter() - t0) * 1000

    try:
        return run_concurrent("POST /tasks", count, concurrency, one)
    finally:
        _close_pooled_clients()


def bench_execute(base: str, task_ids: list[UUID], count: int, concurrency: int) -> BenchResult:
    def one(i: int) -> tuple[bool, float]:
        task_id = task_ids[i % len(task_ids)]
        t0 = time.perf_counter()
        try:
            r = _thread_client().post(f"{base}/tasks/{task_id}/execute")
            ok = r.status_code == 202
        except Exception:
            ok = False
        return ok, (time.perf_counter() - t0) * 1000

    try:
        return run_concurrent("POST /tasks/{id}/execute", count, concurrency, one)
    finally:
        _close_pooled_clients()


def bench_get_task(base: str, task_ids: list[UUID], count: int, concurrency: int) -> BenchResult:
    def one(i: int) -> tuple[bool, float]:
        task_id = task_ids[i % len(task_ids)]
        t0 = time.perf_counter()
        try:
            r = _thread_client().get(f"{base}/tasks/{task_id}")
            ok = r.status_code == 200
        except Exception:
            ok = False
        return ok, (time.perf_counter() - t0) * 1000

    try:
        return run_concurrent("GET /tasks/{id}", count, concurrency, one)
    finally:
        _close_pooled_clients()


def bench_list_tasks(base: str, count: int, concurrency: int) -> BenchResult:
    def one(_i: int) -> tuple[bool, float]:
        t0 = time.perf_counter()
        try:
            r = _thread_client().get(f"{base}/tasks", params={"page": 1, "page_size": 20})
            ok = r.status_code == 200
        except Exception:
            ok = False
        return ok, (time.perf_counter() - t0) * 1000

    try:
        return run_concurrent("GET /tasks", count, concurrency, one)
    finally:
        _close_pooled_clients()


def main() -> int:
    args = parse_args()
    base = args.base_url.rstrip("/")

    print("API + DB throughput benchmark")
    print(f"  endpoint:    {args.endpoint}")
    print(f"  base_url:    {base}")
    print(f"  requests:    {args.requests}")
    print(f"  concurrency: {args.concurrency}")
    print("  note: Scheduler/Worker not required; execute leaves runs PENDING")

    with httpx.Client(timeout=10.0) as client:
        r = client.get(f"{base}/health")
        if r.status_code != 200:
            print("API health check failed", file=sys.stderr)
            return 1

    task_ids: list[UUID] = []
    if args.endpoint in ("execute", "get_task"):
        setup_count = max(args.setup_tasks or 0, args.requests)
        print(f"\nPre-creating {setup_count} tasks for {args.endpoint}...")
        task_ids = setup_tasks(base, setup_count)

    if args.endpoint == "health":
        result = bench_health(base, args.requests, args.concurrency)
    elif args.endpoint == "create_task":
        result = bench_create_task(base, args.requests, args.concurrency)
    elif args.endpoint == "execute":
        result = bench_execute(base, task_ids, args.requests, args.concurrency)
    elif args.endpoint == "get_task":
        result = bench_get_task(base, task_ids, args.requests, args.concurrency)
    else:
        result = bench_list_tasks(base, args.requests, args.concurrency)

    result.print_report()
    return 0 if result.errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
