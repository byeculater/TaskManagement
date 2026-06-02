from dataclasses import dataclass
from typing import Any, Callable, Protocol

from app.exceptions import FatalError, RetryableError


@dataclass
class HandlerContext:
    report_checkpoint: Callable[[dict[str, Any]], None]
    append_log: Callable[[str], None]
    should_stop: Callable[[], bool]


# class HandlerContext(Protocol):
#     def report_checkpoint(self, state: dict[str, Any]) -> None:
#         ...

#     def append_log(self, text: str) -> None:
#         ...

#     def should_stop(self) -> bool:
#         ...


class TaskHandler(Protocol):
    def run(
        self,
        params: dict[str, Any],
        checkpoint: dict[str, Any] | None,
        ctx: HandlerContext,
    ) -> dict[str, Any]: ...


@dataclass
class HandlerDefinition:
    name: str
    description: str
    params_schema: dict[str, Any]
    factory: Callable[[], TaskHandler]


_REGISTRY: dict[str, HandlerDefinition] = {}


def register_handler(defn: HandlerDefinition) -> None:
    _REGISTRY[defn.name] = defn


def get_handler(name: str) -> TaskHandler:
    if name not in _REGISTRY:
        raise FatalError(f"Unknown handler: {name}")
    return _REGISTRY[name].factory()


def list_handlers() -> list[HandlerDefinition]:
    return list(_REGISTRY.values())


def validate_handler_params(handler_name: str, params: dict[str, Any]) -> None:
    if handler_name not in _REGISTRY:
        raise FatalError(f"Unknown handler: {handler_name}")
    schema = _REGISTRY[handler_name].params_schema
    required = schema.get("required", [])
    for key in required:
        if key not in params:
            raise FatalError(f"Missing required param: {key}")


__all__ = [
    "HandlerContext",
    "HandlerDefinition",
    "TaskHandler",
    "FatalError",
    "RetryableError",
    "get_handler",
    "list_handlers",
    "register_handler",
    "validate_handler_params",
]
