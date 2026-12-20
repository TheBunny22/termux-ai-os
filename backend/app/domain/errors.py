"""Framework-independent application error taxonomy."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Structured error mapped consistently across HTTP and JSON-RPC transports."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 500,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details: dict[str, Any] = details or {}


def unauthenticated(message: str = "Authentication required.") -> AppError:
    return AppError("UNAUTHENTICATED", message, status_code=401)


def forbidden(message: str = "Insufficient permissions.") -> AppError:
    return AppError("FORBIDDEN", message, status_code=403)


def policy_denied(message: str) -> AppError:
    return AppError("POLICY_DENIED", message, status_code=403)


def not_found(message: str = "Resource not found.") -> AppError:
    return AppError("NOT_FOUND", message, status_code=404)


def conflict(message: str) -> AppError:
    return AppError("CONFLICT", message, status_code=409)


def validation_error(message: str, details: dict[str, Any] | None = None) -> AppError:
    return AppError("VALIDATION_ERROR", message, status_code=422, details=details)


def rate_limited(message: str = "Too many attempts. Please try again later.") -> AppError:
    return AppError("RATE_LIMITED", message, status_code=429)


def not_implemented(message: str) -> AppError:
    return AppError("NOT_IMPLEMENTED", message, status_code=501)
