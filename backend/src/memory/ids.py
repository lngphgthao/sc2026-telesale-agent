"""Database-backed identifiers for customer, order, and conversation records."""

from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

# Target schema không có sequence: cấp mã kế tiếp = số lớn nhất hiện có + 1.
_ID_SOURCES = {
    "customer": ("customers", "customer_id", "C", 3),
    "order": ("orders", "order_id", "OD", 6),
    "session": ("conversation_sessions", "session_id", "S", 6),
}


def _allocate(connection: Connection, kind: str) -> str:
    table, column, prefix, width = _ID_SOURCES[kind]
    if connection.dialect.name == "postgresql":
        # Giữ khóa tới hết transaction để hai lần cấp song song không trùng mã.
        connection.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
            {"lock_key": f"id:{table}"},
        )
    pattern = re.compile(rf"^{prefix}(\d+)$")
    # shortcut: quét toàn bộ mã trong Python để chạy được cả SQLite; đổi sang
    # MAX(substring(...)) hoặc sequence khi bảng lớn.
    values = connection.execute(
        text(f"SELECT {column} FROM {table} WHERE {column} LIKE :prefix"),
        {"prefix": f"{prefix}%"},
    ).scalars()
    current = max(
        (int(match.group(1)) for value in values if (match := pattern.match(str(value)))),
        default=0,
    )
    return f"{prefix}{current + 1:0{width}d}"


def _next_id(engine: Engine, kind: str, connection: Connection | None) -> str:
    if connection is not None:
        return _allocate(connection, kind)
    with engine.begin() as own_connection:
        return _allocate(own_connection, kind)


def next_customer_id(engine: Engine, connection: Connection | None = None) -> str:
    return _next_id(engine, "customer", connection)


def next_order_id(engine: Engine, connection: Connection | None = None) -> str:
    return _next_id(engine, "order", connection)


def next_session_id(engine: Engine, connection: Connection | None = None) -> str:
    return _next_id(engine, "session", connection)
