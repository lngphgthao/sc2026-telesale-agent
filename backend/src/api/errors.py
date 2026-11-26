"""Một dạng lỗi chung cho mọi endpoint: ``{"error": {code, message, details}}``."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.memory.working.postgres_store import (
    SessionEndedError,
    SessionNotFoundError,
    SessionOwnershipError,
)

logger = logging.getLogger(__name__)


class ApiError(Exception):
    """Lỗi có chủ đích, trả về đúng status và code đã khai báo."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}
        self.headers = headers or {}


def error_body(code: str, message: str, details: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def api_error_from_exception(error: Exception) -> ApiError:
    """Ánh xạ lỗi domain sang ApiError; dùng chung cho HTTP và sự kiện SSE ``error``."""
    if isinstance(error, ApiError):
        return error
    if isinstance(error, SessionNotFoundError):
        return ApiError(404, "SESSION_NOT_FOUND", "Session not found.")
    if isinstance(error, SessionOwnershipError):
        return ApiError(409, "SESSION_CUSTOMER_MISMATCH", "Session belongs to a different customer.")
    if isinstance(error, SessionEndedError):
        return ApiError(409, "SESSION_ENDED", "Session has already ended.")
    if isinstance(error, OperationalError):
        return ApiError(503, "UPSTREAM_UNAVAILABLE", "A backing service is unavailable.")
    return ApiError(500, "INTERNAL_ERROR", "Internal server error.")


_HTTP_CODES = {401: "UNAUTHORIZED", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


def install_error_handlers(app: FastAPI) -> None:
    async def handle_api_error(_request: Request, error: Exception) -> JSONResponse:
        api_error = api_error_from_exception(error)
        if api_error.status_code >= 500:
            logger.error("API request failed: %s", type(error).__name__, exc_info=error)
        return JSONResponse(
            status_code=api_error.status_code,
            content=error_body(api_error.code, api_error.message, api_error.details),
            headers=api_error.headers or None,
        )

    async def handle_validation(_request: Request, error: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": list(item.get("loc", [])), "msg": str(item.get("msg")), "type": str(item.get("type"))}
            for item in error.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=error_body("VALIDATION_ERROR", "Invalid request.", {"errors": errors}),
        )

    async def handle_http(_request: Request, error: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(error.status_code, "HTTP_ERROR")
        return JSONResponse(
            status_code=error.status_code,
            content=error_body(code, str(error.detail)),
        )

    for exception_type in (
        ApiError,
        SessionNotFoundError,
        SessionOwnershipError,
        SessionEndedError,
        OperationalError,
        Exception,
    ):
        app.add_exception_handler(exception_type, handle_api_error)
    app.add_exception_handler(RequestValidationError, handle_validation)
    app.add_exception_handler(StarletteHTTPException, handle_http)
