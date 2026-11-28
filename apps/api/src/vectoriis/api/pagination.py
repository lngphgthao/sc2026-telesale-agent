"""Con trỏ phân trang mờ (base64url của JSON) và giới hạn ``limit``."""

from __future__ import annotations

import base64
import json
from typing import Any, Optional

from fastapi import Query

from vectoriis.api.errors import ApiError

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def limit_param(limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)) -> int:
    return limit


def encode_cursor(value: Any) -> str:
    raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: Optional[str]) -> Any:
    if not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        return json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, UnicodeError) as error:
        raise ApiError(400, "INVALID_CURSOR", "Cursor is malformed.") from error
