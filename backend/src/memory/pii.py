"""Che PII trước khi ghi persistence hoặc trả ra API."""

from __future__ import annotations

import re
from typing import Any, Optional

_PHONE_RE = re.compile(r"(?<![\w-])(?:\+?84|0)(\d{5})(\d{4})(?![\w-])")
# CCCD (12 số), số tài khoản (9–19 số). Giá có dấu chấm và nhóm số trong UUID
# (đứng cạnh chữ hoặc dấu gạch) không bị che.
_LONG_DIGITS_RE = re.compile(r"(?<![\w-])\d{9,19}(?![\w-])")
MASKED_ID = "[đã ẩn]"


def mask_phone(phone: Optional[str]) -> Optional[str]:
    """Giữ 4 số cuối của SĐT, ví dụ ``******4567``."""
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) < 4:
        return None
    return "******" + digits[-4:]


def mask_text(text: Optional[str]) -> Optional[str]:
    """Che SĐT (giữ 4 số cuối), CCCD và số tài khoản trong văn bản tự do."""
    if text is None:
        return None
    masked = _PHONE_RE.sub(lambda match: "******" + match.group(2), str(text))
    return _LONG_DIGITS_RE.sub(MASKED_ID, masked)


def mask_value(value: Any) -> Any:
    """Che PII đệ quy trong dict/list JSON."""
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        return {key: mask_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [mask_value(item) for item in value]
    return value
