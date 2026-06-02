"""Application exception types."""

from typing import Any


class AppError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400, details: dict[str, Any] | None = None):
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


class RetryableError(Exception):
    """Raised by handlers for transient failures."""

    def __init__(self, message: str = "Retryable error"):
        self.message = message
        super().__init__(message)


class FatalError(Exception):
    """Raised by handlers for non-retryable failures."""

    def __init__(self, message: str = "Fatal error"):
        self.message = message
        super().__init__(message)
