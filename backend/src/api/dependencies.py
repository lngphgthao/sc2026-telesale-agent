"""Dependency dùng chung cho router."""

from __future__ import annotations

import hmac
import os

from fastapi import Header

from src.api.errors import ApiError


def require_internal_token(x_internal_token: str | None = Header(default=None)) -> None:
    """Chỉ Next.js proxy (có ``BACKEND_INTERNAL_TOKEN``) được gọi API.

    Khi biến môi trường chưa đặt (dev/test), bỏ qua kiểm tra; ``main`` cảnh báo lúc khởi động.
    """
    expected = os.getenv("BACKEND_INTERNAL_TOKEN", "").strip()
    if not expected:
        return
    if not x_internal_token or not hmac.compare_digest(x_internal_token, expected):
        raise ApiError(401, "UNAUTHORIZED", "Missing or invalid internal token.")
