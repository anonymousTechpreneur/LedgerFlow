"""Typed error hierarchy and FastAPI exception handlers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.logging import get_logger
from app.core.tracing import get_trace_id

log = get_logger(__name__)


class LedgerFlowError(Exception):
    """Base application error carrying machine-readable code, HTTP status, and details."""

    def __init__(
        self,
        code: str,
        message: str,
        http_status: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details = details or {}


class DomainError(LedgerFlowError):
    """Pure domain validation or rule violation (HTTP 422)."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(code=code, message=message, http_status=422, details=details)


class NotFoundError(LedgerFlowError):
    """Requested resource does not exist or belongs to another business (HTTP 404)."""

    def __init__(
        self, message: str = "Resource not found", details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(code="NOT_FOUND", message=message, http_status=404, details=details)


class VersionConflictError(LedgerFlowError):
    """Optimistic concurrency conflict on a draft session (HTTP 409)."""

    def __init__(self, latest: dict[str, Any]) -> None:
        super().__init__(
            code="VERSION_CONFLICT",
            message="This order changed on another device.",
            http_status=409,
            details={"latest": latest},
        )


class NeedsAckError(LedgerFlowError):
    """Commit requires explicit owner acknowledgement of warnings (HTTP 409)."""

    def __init__(self, warnings: list[dict[str, Any]]) -> None:
        super().__init__(
            code="NEEDS_ACK",
            message="Confirmation required for warnings.",
            http_status=409,
            details={"warnings": warnings},
        )


class DraftNotReadyError(LedgerFlowError):
    """Draft still has blocking issues and cannot be committed (HTTP 422)."""

    def __init__(self, issues: list[dict[str, Any]]) -> None:
        super().__init__(
            code="DRAFT_NOT_READY",
            message="Draft has unresolved issues.",
            http_status=422,
            details={"issues": issues},
        )


class AuthError(LedgerFlowError):
    """Authentication or authorization failure (HTTP 401/403)."""

    def __init__(
        self,
        message: str = "Authentication required.",
        http_status: int = 401,
        code: str = "AUTH_ERROR",
    ) -> None:
        super().__init__(code=code, message=message, http_status=http_status)


class RateLimitedError(LedgerFlowError):
    """Per-IP/user/business rate limit exceeded (HTTP 429)."""

    def __init__(self, message: str = "Too many requests. Please wait.") -> None:
        super().__init__(code="RATE_LIMITED", message=message, http_status=429)


class LLMNotConfiguredError(LedgerFlowError):
    """No LLM model/key configured for an operation that requires one (HTTP 503)."""

    def __init__(self, message: str = "LLM is not configured.") -> None:
        super().__init__(code="LLM_NOT_CONFIGURED", message=message, http_status=503)


class LLMFailedError(LedgerFlowError):
    """LLM call timed out, errored, or failed schema validation (HTTP 502)."""

    def __init__(
        self, message: str = "LLM processing failed.", details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(code="LLM_FAILED", message=message, http_status=502, details=details)


class LLMUnavailableError(LLMFailedError):
    """A model endpoint or model is unavailable, rather than producing invalid output."""


class SpeechNotConfiguredError(LedgerFlowError):
    """Requested speech-to-text adapter has no credentials configured (HTTP 503)."""

    def __init__(self, message: str = "Speech adapter is not configured.") -> None:
        super().__init__(code="SPEECH_NOT_CONFIGURED", message=message, http_status=503)


class UnsafeSqlError(LedgerFlowError):
    """SQL query rejected by the static guard (HTTP 422)."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            code="UNSAFE_SQL",
            message=f"Unsafe SQL rejected: {reason}",
            http_status=422,
            details={"reason": reason},
        )


def register_exception_handlers(app: FastAPI) -> None:
    """Register LedgerFlowError and unexpected exception handlers on FastAPI."""

    @app.exception_handler(LedgerFlowError)
    async def _handle_ledgerflow_error(_request: Request, exc: LedgerFlowError) -> JSONResponse:
        trace_id = get_trace_id()
        log.warning("request.error", code=exc.code, status=exc.http_status, message=exc.message)
        return JSONResponse(
            status_code=exc.http_status,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                    "trace_id": trace_id,
                }
            },
            headers={"X-Trace-Id": trace_id},
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(_request: Request, exc: Exception) -> JSONResponse:
        trace_id = get_trace_id()
        log.exception("request.unhandled_error", error=type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "An unexpected error occurred.",
                    "details": {},
                    "trace_id": trace_id,
                }
            },
            headers={"X-Trace-Id": trace_id},
        )
