"""Domain exceptions and centralized FastAPI exception handlers."""

import logging
from typing import Any
from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base application exception mapped to a consistent JSON error payload."""

    def __init__(
        self,
        message: str,
        code: str = "APP_ERROR",
        status_code: int = status.HTTP_400_BAD_REQUEST,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details
        self.headers = headers


class NotFoundError(AppError):
    """Raised when a requested resource does not exist."""

    def __init__(self, message: str = "Resource not found", details: Any = None) -> None:
        super().__init__(message, code="NOT_FOUND", status_code=status.HTTP_404_NOT_FOUND, details=details)


class ValidationDomainError(AppError):
    """Raised when business invariants (e.g., stock levels, safety stock) are violated."""

    def __init__(self, message: str, details: Any = None) -> None:
        super().__init__(
            message,
            code="DOMAIN_VALIDATION_ERROR",
            status_code=getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422),
            details=details,
        )


class ConflictError(AppError):
    """Raised on invalid state transitions, duplicate executions, idempotency conflicts, or version conflicts."""

    def __init__(self, message: str, code: str = "CONFLICT", details: Any = None) -> None:
        super().__init__(message, code=code, status_code=status.HTTP_409_CONFLICT, details=details)


class AuthenticationError(AppError):
    """Raised when authentication credentials are missing, invalid, or unconfigured."""

    def __init__(self, message: str = "Authentication required", details: Any = None) -> None:
        super().__init__(message, code="UNAUTHORIZED", status_code=status.HTTP_401_UNAUTHORIZED, details=details)


class AuthorizationError(AppError):
    """Raised when an authenticated principal lacks role or facility permission."""

    def __init__(self, message: str = "Forbidden", details: Any = None) -> None:
        super().__init__(message, code="FORBIDDEN", status_code=status.HTTP_403_FORBIDDEN, details=details)


class TransactionUnsupportedError(AppError):
    """Raised when the configured MongoDB deployment does not support atomic multi-document transactions."""

    def __init__(
        self,
        message: str = "Configured MongoDB deployment does not support multi-document transactions.",
        details: Any = None,
    ) -> None:
        super().__init__(
            message,
            code="TRANSACTIONS_UNSUPPORTED",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            details=details,
        )


class RateLimitError(AppError):
    """Raised when caller exceeds configured rate limits."""

    def __init__(
        self,
        message: str = "Rate limit exceeded. Please try again shortly.",
        details: Any = None,
        retry_after_seconds: int | None = None,
    ) -> None:
        headers = {"Retry-After": str(max(1, int(retry_after_seconds)))} if retry_after_seconds is not None else None
        super().__init__(
            message,
            code="RATE_LIMIT_EXCEEDED",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            details=details,
            headers=headers,
        )


class ServiceUnavailableError(AppError):
    """Raised when a required security or infrastructure dependency is unavailable."""

    def __init__(
        self,
        message: str = "Required security backend is unavailable.",
        code: str = "SERVICE_UNAVAILABLE",
        details: Any = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            details=details,
        )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach centralized exception handlers to the FastAPI application."""

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", 422),
            content={
                "error": {
                    "code": "REQUEST_VALIDATION_ERROR",
                    "message": "Invalid request payload",
                    "details": jsonable_encoder(exc.errors()),
                }
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server exception", exc_info=exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": {"code": "INTERNAL_SERVER_ERROR", "message": "An unexpected error occurred.", "details": None}},
        )
