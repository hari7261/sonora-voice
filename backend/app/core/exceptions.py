"""Structured domain exceptions mapped to consistent JSON error responses."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code or "error"


class QuotaError(AppError):
    def __init__(self, reason: str, status_code: int = 429) -> None:
        super().__init__(reason, status_code=status_code, code="quota_exceeded")


class AuthError(AppError):
    def __init__(self, message: str = "Unauthorized", status_code: int = 401) -> None:
        super().__init__(message, status_code=status_code, code="unauthorized")


class ForbiddenError(AppError):
    def __init__(self, message: str = "Forbidden", status_code: int = 403) -> None:
        super().__init__(message, status_code=status_code, code="forbidden")


class NotFoundError(AppError):
    def __init__(self, message: str = "Not found") -> None:
        super().__init__(message, status_code=404, code="not_found")


class ConflictError(AppError):
    def __init__(self, message: str = "Conflict") -> None:
        super().__init__(message, status_code=409, code="conflict")


class ServiceUnavailableError(AppError):
    def __init__(self, message: str = "Service temporarily unavailable") -> None:
        super().__init__(message, status_code=503, code="service_unavailable")


async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    # Preserve {"error": "..."} contract expected by existing frontend & widget.
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.message, "code": exc.code},
        headers={"Cache-Control": "no-store"},
    )
