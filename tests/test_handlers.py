import pytest

import app.handlers  # noqa: F401
from app.exceptions import FatalError, RetryableError
from app.handlers.registry import (
    HandlerContext,
    get_handler,
    list_handlers,
    validate_handler_params,
)
from app.services import _retry_delay


def test_retry_delay_exponential_cap():
    assert _retry_delay(5, 0) == 5
    assert _retry_delay(5, 1) == 10
    assert _retry_delay(5, 10) == 300


def test_handlers_registered():
    names = {h.name for h in list_handlers()}
    assert names == {"sleep_steps", "fail_retryable", "fail_fatal"}


def test_validate_handler_params_missing():
    with pytest.raises(FatalError):
        validate_handler_params("unknown_handler", {})


def test_sleep_steps_completes():
    handler = get_handler("sleep_steps")
    checkpoints = []
    logs = []

    ctx = HandlerContext(
        report_checkpoint=lambda state: checkpoints.append(state),
        append_log=lambda text: logs.append(text),
        should_stop=lambda: False,
    )

    result = handler.run({"steps": 3, "delay_seconds": 0}, None, ctx)
    assert result["completed_steps"] == 3
    assert len(checkpoints) == 3


def test_sleep_steps_resumes_from_checkpoint():
    handler = get_handler("sleep_steps")
    checkpoints = []

    ctx = HandlerContext(
        report_checkpoint=lambda state: checkpoints.append(state),
        append_log=lambda text: None,
        should_stop=lambda: False,
    )

    result = handler.run({"steps": 5, "delay_seconds": 0}, {"current_step": 3}, ctx)
    assert result["completed_steps"] == 5
    assert len(checkpoints) == 2


def test_fail_retryable_then_succeeds():
    handler = get_handler("fail_retryable")

    ctx = HandlerContext(
        report_checkpoint=lambda _state: None,
        append_log=lambda _text: None,
        should_stop=lambda: False,
    )

    with pytest.raises(RetryableError):
        handler.run({"fail_count": 2}, None, ctx)

    result = handler.run({"fail_count": 2}, {"attempts": 2}, ctx)
    assert result["recovered_after_failures"] == 2


def test_fail_fatal():
    handler = get_handler("fail_fatal")

    ctx = HandlerContext(
        report_checkpoint=lambda _state: None,
        append_log=lambda _text: None,
        should_stop=lambda: False,
    )

    with pytest.raises(FatalError):
        handler.run({}, None, ctx)
