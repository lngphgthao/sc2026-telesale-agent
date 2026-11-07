"""Đọc brief nguồn hoặc fixture riêng cho test, luôn trả về object mới."""

from __future__ import annotations

import json
from pathlib import Path

from data_gen.config import BRIEFS_DIR


ROOT = Path(__file__).resolve().parents[2]


def load_brief(identifier: str) -> dict:
    """Đọc brief nguồn hiện hành để kiểm tra thiết kế và tích hợp."""
    return json.loads((BRIEFS_DIR / f"{identifier}.json").read_text(encoding="utf-8"))


def load_fixture_brief(identifier: str) -> dict:
    """Đọc fixture cố định để kiểm tra hành vi độc lập với review nguồn."""
    path = Path(__file__).parent / "fixtures" / f"{identifier}.json"
    return json.loads(path.read_text(encoding="utf-8"))
