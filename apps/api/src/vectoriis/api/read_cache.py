"""Bộ nhớ đệm ngắn hạn trong tiến trình cho API đọc dữ liệu tham chiếu (sản phẩm, KM, chính sách).

Dữ liệu này đến từ ``data/`` (chỉ đọc) nên gần như không đổi khi server chạy; TTL vẫn giới hạn
độ cũ nếu bảng được nạp lại. Khóa cache phải gồm ``engine`` để các DB cô lập (test, eval) không
dùng chung kết quả.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Hashable, Tuple, TypeVar

T = TypeVar("T")

REFERENCE_TTL_SECONDS = 300.0
MAX_ENTRIES = 256

_lock = threading.Lock()
_entries: Dict[Hashable, Tuple[float, Any]] = {}


def cached(key: Hashable, load: Callable[[], T], ttl_seconds: float = REFERENCE_TTL_SECONDS) -> T:
    """Trả kết quả ``load()`` đã lưu cho ``key`` nếu còn hạn; kết quả không được sửa tại chỗ."""
    now = time.monotonic()
    with _lock:
        hit = _entries.get(key)
        if hit is not None and now - hit[0] < ttl_seconds:
            return hit[1]
    value = load()
    with _lock:
        if len(_entries) >= MAX_ENTRIES:
            # shortcut: xóa sạch khi đầy thay vì LRU; đủ cho vài chục tổ hợp bộ lọc.
            _entries.clear()
        _entries[key] = (now, value)
    return value


def clear() -> None:
    with _lock:
        _entries.clear()
