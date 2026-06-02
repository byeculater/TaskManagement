"""Shared helpers for benchmark scripts."""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = int(len(ordered) * pct / 100)
    return ordered[min(index, len(ordered) - 1)]


@dataclass
class BenchResult:
    label: str
    total: int
    success: int
    errors: int
    wall_seconds: float
    latencies_ms: list[float] = field(default_factory=list)

    @property
    def qps(self) -> float:
        if self.wall_seconds <= 0:
            return 0.0
        return self.success / self.wall_seconds

    def print_report(self) -> None:
        lat = self.latencies_ms
        print(f"\n=== {self.label} ===")
        print(f"  requests:   {self.total}")
        print(f"  success:    {self.success}")
        print(f"  errors:     {self.errors}")
        print(f"  wall time:  {self.wall_seconds:.3f}s")
        print(f"  QPS:        {self.qps:.2f} req/s")
        if lat:
            print(f"  latency ms: min={min(lat):.1f}  avg={statistics.mean(lat):.1f}  "
                  f"p50={percentile(lat, 50):.1f}  p95={percentile(lat, 95):.1f}  "
                  f"p99={percentile(lat, 99):.1f}  max={max(lat):.1f}")


def run_concurrent(
    label: str,
    count: int,
    concurrency: int,
    worker_fn: Callable[[int], tuple[bool, float]],
) -> BenchResult:
    latencies: list[float] = []
    success = 0
    errors = 0

    # t0 = time.perf_counter()
    t0 = None
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(worker_fn, i) for i in range(count)]
        for future in as_completed(futures):
            if not t0:
                t0 = time.perf_counter()
            ok, elapsed_ms = future.result()
            latencies.append(elapsed_ms)
            if ok:
                success += 1
            else:
                errors += 1
    wall = time.perf_counter() - t0 if t0 else 0.0

    return BenchResult(
        label=label,
        total=count,
        success=success,
        errors=errors,
        wall_seconds=wall,
        latencies_ms=latencies,
    )


def poll_until(
    is_done: Callable[[], bool],
    *,
    timeout: float,
    interval: float,
) -> bool:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if is_done():
            return True
        time.sleep(interval)
    return is_done()
