"""Dependency dùng chung cho router."""

from __future__ import annotations

import hmac
import os

from fastapi import Header

from vectoriis.api.errors import ApiError


def public_deployment() -> bool:
    return os.getenv("ENV", "development").strip().lower() == "production"


def assert_public_auth_configured() -> None:
    """Production phải có token trước khi nhận request. Dev/test được để trống."""
    if public_deployment() and not os.getenv("BACKEND_INTERNAL_TOKEN", "").strip():
        raise RuntimeError("ENV=production requires BACKEND_INTERNAL_TOKEN")


def require_internal_token(x_internal_token: str | None = Header(default=None)) -> None:
    """Chỉ Next.js proxy (có ``BACKEND_INTERNAL_TOKEN``) được gọi API.

    Dev/test bỏ qua khi biến chưa đặt. ``ENV=production`` từ chối mọi request nếu token rỗng.
    """
    expected = os.getenv("BACKEND_INTERNAL_TOKEN", "").strip()
    if not expected:
        if public_deployment():
            raise ApiError(401, "UNAUTHORIZED", "Missing or invalid internal token.")
        return
    if not x_internal_token or not hmac.compare_digest(x_internal_token, expected):
        raise ApiError(401, "UNAUTHORIZED", "Missing or invalid internal token.")
