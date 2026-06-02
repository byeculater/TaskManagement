"""End-to-end throughput benchmark (API + Scheduler + Workers + handlers).

Prerequisites (must be running before you start this script):
  1. API:       uvicorn app.main:app --host 0.0.0.0 --port 8000
  2. Scheduler: python -m app.scheduler
  3. Workers:   start N processes — python -m app.worker  (one per terminal)

Example:
  python scripts/benchmark_qps.py --tasks 50 --workers 3
  python scripts/benchmark_qps.py --tasks 100 --workers 5 --steps 5 --delay 0.5
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from uuid import UUID

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _bench_utils import percentile, poll_until  # noqa: E402

DEFAULT_BASE = "http://localhost:8000/api/v1"
TERMINAL = frozenset({"SUCCEEDED", "FAILED", "STOPPED", "ORPHANED"})


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="End-to-end task throughput benchmark")
    parser.add_argument("--base-url", default=DEFAULT_BASE, help="API base URL")
    parser.add_argument("--tasks", type=int, default=20, help="Number of tasks to create and run")
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Expected ACTIVE worker count (informational check only; start workers yourself)",
    )
    parser.add_argument("--handler", default="sleep_steps", help="Task handler name")
    parser.add_argument("--steps", type=int, default=1, help="sleep_steps: steps param")
    parser.add_argument("--delay", type=float, default=0.0, help="sleep_steps: delay_seconds param")
    parser.add_argument("--poll-interval", type=float, default=0.5, help="Run status poll interval (s)")
    parser.add_argument("--timeout", type=float, default=600.0, help="Max wait for all runs to finish (s)")
    parser.add_argument(
        "--create-concurrency",
        type=int,
        default=10,
        help="Parallel HTTP requests when creating tasks",
    )
    return parser.parse_args()


def check_health(client: httpx.Client, base: str) -> None:
    r = client.get(f"{base}/health")
    r.raise_for_status()


def count_active_workers(client: httpx.Client, base: str) -> int:
    r = client.get(f"{base}/workers")
    r.raise_for_status()
    workers = r.json()
    return sum(1 for w in workers if w.get("status") == "ACTIVE")


def create_task(client: httpx.Client, base: str, index: int, handler: str, params: dict) -> UUID:
    r = client.post(
        f"{base}/tasks",
        json={
            "name": f"bench-task-{index}",
            "handler": handler,
            "params": params,
        },
    )
    r.raise_for_status()
    return UUID(r.json()["id"])


def execute_task(client: httpx.Client, base: str, task_id: UUID) -> tuple[UUID, float]:
    t0 = time.perf_counter()
    r = client.post(f"{base}/tasks/{task_id}/execute")
    r.raise_for_status()
    elapsed_ms = (time.perf_counter() - t0) * 1000
    return UUID(r.json()["run_id"]), elapsed_ms


def fetch_run(client: httpx.Client, base: str, run_id: UUID) -> dict:
    r = client.get(f"{base}/runs/{run_id}")
    r.raise_for_status()
    return r.json()


def main() -> int:
    args = parse_args()
    base = args.base_url.rstrip("/")
    params = {"steps": args.steps, "delay_seconds": args.delay}

    print("End-to-end throughput benchmark")
    print(f"  base_url:  {base}")
    print(f"  tasks:     {args.tasks}")
    print(f"  workers:   {args.workers} (expected ACTIVE)")
    print(f"  handler:   {args.handler}  params={json.dumps(params)}")

    with httpx.Client(timeout=60.0) as client:
        check_health(client, base)
        active_workers = count_active_workers(client, base)
        print(f"  active workers seen: {active_workers}")
        if active_workers < args.workers:
            print(
                f"  WARNING: expected {args.workers} ACTIVE workers, found {active_workers}. "
                "Start more worker processes for accurate results.",
                file=sys.stderr,
            )

        print("\nCreating tasks...")
        create_thread_local = threading.local()
        create_clients: list[httpx.Client] = []
        create_clients_lock = threading.Lock()

        def create_thread_client() -> httpx.Client:
            client = getattr(create_thread_local, "client", None)
            if client is None:
                client = httpx.Client(timeout=60.0)
                create_thread_local.client = client
                with create_clients_lock:
                    create_clients.append(client)
            return client

        def create_one(i: int) -> UUID:
            return create_task(create_thread_client(), base, i, args.handler, params)

        t_create = time.perf_counter()
        with ThreadPoolExecutor(max_workers=args.create_concurrency) as pool:
            task_ids = list(pool.map(create_one, range(args.tasks)))

        create_seconds = time.perf_counter() - t_create
        print(f"  created {len(task_ids)} tasks in {create_seconds:.2f}s")

        print("\nExecuting tasks...")
        run_ids: list[UUID] = []
        execute_latencies: list[float] = []
        t_execute_start = time.perf_counter()
        for task_id in task_ids:
            run_id, lat = execute_task(client, base, task_id)
            run_ids.append(run_id)
            execute_latencies.append(lat)
        execute_submit_seconds = time.perf_counter() - t_execute_start
        print(f"  submitted {len(run_ids)} runs in {execute_submit_seconds:.2f}s")

        print("\nWaiting for runs to finish...")
        t_wait_start = time.perf_counter()
        statuses: dict[UUID, str] = {}
        finished_at_by_run: dict[UUID, datetime | None] = {}

        def all_terminal() -> bool:
            nonlocal statuses, finished_at_by_run
            for run_id in run_ids:
                data = fetch_run(client, base, run_id)
                statuses[run_id] = data["status"]
                finished_at_by_run[run_id] = data.get("finished_at")
            return all(statuses[rid] in TERMINAL for rid in run_ids)

        if not poll_until(all_terminal, timeout=args.timeout, interval=args.poll_interval):
            print(f"  TIMEOUT after {args.timeout}s", file=sys.stderr)
            return 1
        wait_seconds = time.perf_counter() - t_wait_start

        succeeded = sum(1 for s in statuses.values() if s == "SUCCEEDED")
        failed = sum(1 for s in statuses.values() if s != "SUCCEEDED")
        worker_ids = Counter(
            fetch_run(client, base, rid).get("worker_id") for rid in run_ids
        )
        for client in create_clients:
            client.close()

    e2e_start = t_execute_start
    e2e_end = t_wait_start + wait_seconds
    e2e_seconds = e2e_end - e2e_start
    throughput_qps = succeeded / e2e_seconds if e2e_seconds > 0 else 0.0

    print("\n=== Results ===")
    print(f"  succeeded:        {succeeded}/{args.tasks}")
    print(f"  failed/other:     {failed}")
    print(f"  execute submit:   {execute_submit_seconds:.3f}s")
    print(f"  wait for finish:  {wait_seconds:.3f}s")
    print(f"  end-to-end time:  {e2e_seconds:.3f}s  (execute → all terminal)")
    print(f"  throughput QPS:   {throughput_qps:.2f} runs/s  (SUCCEEDED / e2e time)")
    if execute_latencies:
        print(
            f"  execute API ms:   p50={percentile(execute_latencies, 50):.1f}  "
            f"p95={percentile(execute_latencies, 95):.1f}  max={max(execute_latencies):.1f}"
        )
    print(f"  runs per worker:  {dict(worker_ids)}")

    if failed:
        status_counts = Counter(statuses.values())
        print(f"  status breakdown: {dict(status_counts)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
