"""End-to-end demo: create task, execute, poll until complete."""

import sys
import time

import httpx

BASE = "http://localhost:8000/api/v1"


def main() -> int:
    client = httpx.Client(timeout=30.0)

    print("1. Health check")
    r = client.get(f"{BASE}/health")
    r.raise_for_status()
    print(r.json())

    print("2. Create task group")
    r = client.post(f"{BASE}/groups", json={"name": "demo-group", "description": "E2E demo"})
    r.raise_for_status()
    group_id = r.json()["id"]
    print(f"   group_id={group_id}")

    print("3. Create sleep_steps task")
    # r = client.post(
    #     f"{BASE}/tasks",
    #     json={
    #         "name": "demo-sleep",
    #         "handler": "sleep_steps",
    #         "params": {"steps": 3, "delay_seconds": 1},
    #         "group_id": group_id,
    #         "max_retries": 2,
    #     },
    # )
    r = client.post(
        f"{BASE}/tasks",
        json={
            "name": "demo-fail-retryable",
            "handler": "fail_retryable",
            "params": {"fail_count": 10},
            "group_id": group_id,
            "max_retries": 2,
        },
    )
    r.raise_for_status()
    task_id = r.json()["id"]
    print(f"   task_id={task_id}")

    print("4. Execute task")
    r = client.post(f"{BASE}/tasks/{task_id}/execute")
    r.raise_for_status()
    run_id = r.json()["run_id"]
    print(f"   run_id={run_id}")

    print("5. Poll run status")
    for _ in range(30):
        r = client.get(f"{BASE}/runs/{run_id}")
        r.raise_for_status()
        data = r.json()
        status = data["status"]
        print(f"   status={status}")
        if status in {"SUCCEEDED", "FAILED", "STOPPED"}:
            break
        time.sleep(1)
    else:
        print("   timeout waiting for run")
        return 1

    print("6. Tail logs")
    r = client.get(f"{BASE}/runs/{run_id}/logs/tail", params={"lines": 20})
    r.raise_for_status()
    print(r.json()["content"])

    print("7. List checkpoints")
    r = client.get(f"{BASE}/runs/{run_id}/checkpoints")
    r.raise_for_status()
    print(r.json())

    if data["status"] != "SUCCEEDED":
        print("Run did not succeed")
        return 1

    print("Demo completed successfully")
    return 0


if __name__ == "__main__":
    sys.exit(main())
