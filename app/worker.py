import logging
import socket
import threading
import time
import uuid

import httpx
from sqlalchemy import select

from app.config import settings
from app.db.session import SessionLocal
from app.db.models import TaskRun
from app.enums import TaskRunStatus
from app.exceptions import FatalError, RetryableError
from app.handlers.registry import HandlerContext, get_handler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("worker")


class WorkerClient:
    def __init__(self, base_url: str, worker_id: uuid.UUID):
        self.base_url = base_url.rstrip("/")
        self.worker_id = worker_id
        self.client = httpx.Client(timeout=30.0)

    def heartbeat(self) -> None:
        self.client.post(f"{self.base_url}/api/v1/workers/{self.worker_id}/heartbeat")

    def fetch_dispatched_runs(self) -> list[uuid.UUID]:
        db = SessionLocal()
        try:
            runs = db.scalars(
                select(TaskRun).where(
                    TaskRun.worker_id == self.worker_id,
                    TaskRun.status == TaskRunStatus.DISPATCHED,
                )
            ).all()
            return [r.id for r in runs]
        finally:
            db.close()

    def fetch_stopping_runs(self) -> list[uuid.UUID]:
        db = SessionLocal()
        try:
            runs = db.scalars(
                select(TaskRun).where(
                    TaskRun.worker_id == self.worker_id,
                    TaskRun.status == TaskRunStatus.STOPPING,
                )
            ).all()
            return [r.id for r in runs]
        finally:
            db.close()

    def ack(self, run_id: uuid.UUID) -> None:
        self.client.post(f"{self.base_url}/api/v1/workers/{self.worker_id}/runs/{run_id}/ack")

    def checkpoint(self, run_id: uuid.UUID, sequence: int, state: dict) -> None:
        self.client.post(
            f"{self.base_url}/api/v1/workers/{self.worker_id}/runs/{run_id}/checkpoint",
            json={"sequence": sequence, "state": state},
        )

    def complete(self, run_id: uuid.UUID, result: dict) -> None:
        self.client.post(
            f"{self.base_url}/api/v1/workers/{self.worker_id}/runs/{run_id}/complete",
            json={"result": result},
        )

    def fail(self, run_id: uuid.UUID, code: str, message: str, retryable: bool) -> None:
        self.client.post(
            f"{self.base_url}/api/v1/workers/{self.worker_id}/runs/{run_id}/fail",
            json={"error_code": code, "error_message": message, "retryable": retryable},
        )

    def stopped(self, run_id: uuid.UUID) -> None:
        self.client.post(f"{self.base_url}/api/v1/workers/{self.worker_id}/runs/{run_id}/stopped")


class RunExecutor:
    def __init__(self, api: WorkerClient):
        self.api = api
        self._stop_flags: dict[uuid.UUID, threading.Event] = {}

    def request_stop(self, run_id: uuid.UUID) -> None:
        if run_id in self._stop_flags:
            self._stop_flags[run_id].set()

    def execute(self, run_id: uuid.UUID) -> None:
        stop_event = threading.Event()
        self._stop_flags[run_id] = stop_event
        checkpoint_seq = {"value": 0}

        db = SessionLocal()
        try:
            run = db.get(TaskRun, run_id)
            if not run:
                return
            task_params = dict(run.task.params)
            task_handler = run.task.handler
            handler = get_handler(task_handler)
            from app.services import WorkerService

            checkpoint = WorkerService.get_checkpoint_for_run(db, run)
        finally:
            db.close()

        def append_log(text: str) -> None:
            log_db = SessionLocal()
            try:
                from app.services.logs import LogService

                LogService.append(log_db, run_id, text)
            finally:
                log_db.close()

        def report_checkpoint(state: dict) -> None:
            checkpoint_seq["value"] += 1
            self.api.checkpoint(run_id, checkpoint_seq["value"], state)

        ctx = HandlerContext(
            report_checkpoint=report_checkpoint,
            append_log=append_log,
            should_stop=stop_event.is_set,
        )

        try:
            self.api.ack(run_id)
            append_log(f"Run {run_id} acknowledged by worker {self.api.worker_id}\n")
            result = handler.run(task_params, checkpoint, ctx)
            self.api.complete(run_id, result)
            append_log(f"Run {run_id} completed successfully\n")
        except RetryableError as exc:
            append_log(f"Retryable error: {exc.message}\n")
            self.api.fail(run_id, "RETRYABLE_ERROR", exc.message, True)
        except FatalError as exc:
            append_log(f"Fatal error: {exc.message}\n")
            self.api.fail(run_id, "FATAL_ERROR", exc.message, False)
        except Exception as exc:
            append_log(f"Unexpected error: {exc}\n")
            self.api.fail(run_id, "UNEXPECTED_ERROR", str(exc), True)
        finally:
            self._stop_flags.pop(run_id, None)


def run_worker() -> None:
    hostname = socket.gethostname()
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(
            f"{settings.api_base_url}/api/v1/workers/register",
            json={"hostname": hostname},
        )
        resp.raise_for_status()
        worker_id = uuid.UUID(resp.json()["worker"]["id"])

    api = WorkerClient(settings.api_base_url, worker_id)
    executor = RunExecutor(api)
    active_threads: dict[uuid.UUID, threading.Thread] = {}

    logger.info("Worker %s registered as %s", hostname, worker_id)

    while True:
        try:
            api.heartbeat()
        except Exception:
            logger.exception("Heartbeat failed")

        for run_id in api.fetch_stopping_runs():
            executor.request_stop(run_id)

        for run_id in api.fetch_dispatched_runs():
            if run_id in active_threads and active_threads[run_id].is_alive():
                continue
            thread = threading.Thread(target=executor.execute, args=(run_id,))
            active_threads[run_id] = thread
            thread.start()

        dead = [rid for rid, t in active_threads.items() if not t.is_alive()]
        for rid in dead:
            active_threads.pop(rid, None)

        time.sleep(settings.worker_poll_interval_seconds)


if __name__ == "__main__":
    run_worker()
