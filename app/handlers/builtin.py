import time
from typing import Any

from app.exceptions import FatalError, RetryableError
from app.handlers.registry import HandlerContext, HandlerDefinition, register_handler


class SleepStepsHandler:
    def run(
        self,
        params: dict[str, Any],
        checkpoint: dict[str, Any] | None,
        ctx: HandlerContext,
    ) -> dict[str, Any]:
        steps = int(params.get("steps", 10))
        delay = float(params.get("delay_seconds", 1))
        start_step = 0
        if checkpoint:
            start_step = int(checkpoint.get("current_step", 0))

        ctx.append_log(f"Starting sleep_steps from step {start_step}/{steps}\n")
        for step in range(start_step, steps):
            if ctx.should_stop():
                ctx.append_log(f"Stop requested at step {step}\n")
                raise FatalError("Stopped by user")
            ctx.append_log(f"Completed step {step + 1}/{steps}\n")
            ctx.report_checkpoint({"current_step": step + 1, "total_steps": steps})
            time.sleep(delay)

        return {"completed_steps": steps}


class FailRetryableHandler:
    def run(
        self,
        params: dict[str, Any],
        checkpoint: dict[str, Any] | None,
        ctx: HandlerContext,
    ) -> dict[str, Any]:
        fail_count = int(params.get("fail_count", 1))
        attempts = 0
        if checkpoint:
            attempts = int(checkpoint.get("attempts", 0))

        ctx.append_log(f"fail_retryable attempt {attempts + 1}, will fail {fail_count} times\n")
        if attempts < fail_count:
            ctx.report_checkpoint({"attempts": attempts + 1})
            raise RetryableError(f"Simulated retryable failure ({attempts + 1}/{fail_count})")

        return {"recovered_after_failures": fail_count}


class FailFatalHandler:
    def run(
        self,
        params: dict[str, Any],
        checkpoint: dict[str, Any] | None,
        ctx: HandlerContext,
    ) -> dict[str, Any]:
        ctx.append_log("fail_fatal: immediate fatal error\n")
        raise FatalError("Simulated fatal failure")


def register_builtin_handlers() -> None:
    register_handler(
        HandlerDefinition(
            name="sleep_steps",
            description="Sleep for N steps, writing a checkpoint after each step",
            params_schema={
                "type": "object",
                "required": [],
                "properties": {
                    "steps": {"type": "integer", "default": 10},
                    "delay_seconds": {"type": "number", "default": 1},
                },
            },
            factory=SleepStepsHandler,
        )
    )
    register_handler(
        HandlerDefinition(
            name="fail_retryable",
            description="Fail with RetryableError for the first K attempts",
            params_schema={
                "type": "object",
                "required": [],
                "properties": {"fail_count": {"type": "integer", "default": 1}},
            },
            factory=FailRetryableHandler,
        )
    )
    register_handler(
        HandlerDefinition(
            name="fail_fatal",
            description="Immediately fail with FatalError",
            params_schema={"type": "object", "required": [], "properties": {}},
            factory=FailFatalHandler,
        )
    )
