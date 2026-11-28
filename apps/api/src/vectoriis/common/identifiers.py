"""Database-backed identifiers for customer, order, and conversation records."""

from __future__ import annotations

import base64
import re
import secrets
from threading import Lock
from weakref import WeakKeyDictionary

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

# Target schema không có sequence: cấp mã kế tiếp = số lớn nhất hiện có + 1.
_ID_SOURCES = {
    "customer": ("customers", "customer_id", "C", 3),
    "order": ("orders", "order_id", "OD", 6),
    "session": ("conversation_sessions", "session_id", "S", 6),
}

_TURN_ID_RE = re.compile(r"^T[A-Za-z0-9_-]{22}$")
_SESSION_ID_RE = re.compile(r"^S\d{6}$")
_CANONICAL_TURN_RE = re.compile(r"^S\d{6}-T\d{3}$")
_RETRY_KEY_RE = re.compile(r"^R[A-Za-z0-9_-]{22}$")
_ORDER_ID_RE = re.compile(r"^OD[1-9]\d{5}$")
_SQLITE_ID_LOCK = Lock()
_SQLITE_NEXT_EVENT_ID: WeakKeyDictionary[Engine, int] = WeakKeyDictionary()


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


def _next_number(engine: Engine, sequence: str, connection=None) -> int:
    # Sequence names are constants at call sites; values are atomic in PostgreSQL.
    if connection is not None:
        value = connection.execute(
            text("SELECT nextval(CAST(:sequence_name AS regclass))"),
            {"sequence_name": f"{sequence}"},
        ).scalar_one()
        return int(value)
    with engine.begin() as connection:
        value = connection.execute(
            text("SELECT nextval(CAST(:sequence_name AS regclass))"),
            {"sequence_name": f"{sequence}"},
        ).scalar_one()
    return int(value)


def new_order_id() -> str:
    """Random anti-enumeration order ID. Retry when the caller hits a collision."""
    return f"OD{secrets.randbelow(900_000) + 100_000}"


def is_valid_order_id(value: str) -> bool:
    return bool(_ORDER_ID_RE.fullmatch(value or ""))


def format_turn_id(session_id: str, turn_number: int) -> str:
    """Deterministic turn ID from the session and the turn number."""
    if not _SESSION_ID_RE.fullmatch(session_id or ""):
        raise ValueError("session_id must match S followed by 6 digits.")
    if turn_number < 1 or turn_number > 999:
        raise ValueError("turn_number must be from 1 to 999.")
    return f"{session_id}-T{turn_number:03d}"


def new_retry_key() -> str:
    """Client retry key. This is not a turn ID."""
    encoded = base64.urlsafe_b64encode(secrets.token_bytes(16)).decode("ascii")
    retry_key = "R" + encoded.rstrip("=")
    if not _RETRY_KEY_RE.fullmatch(retry_key):
        raise RuntimeError("Secure retry key generation produced an invalid value.")
    return retry_key


def _labeled_id(engine: Engine, sequence: str, prefix: str, width: int, connection=None) -> str:
    return f"{prefix}{_next_number(engine, sequence, connection):0{width}d}"


def next_callback_id(engine: Engine, connection=None) -> str:
    return _labeled_id(engine, "callback_id_seq", "CB", 6, connection)


def next_ticket_id(engine: Engine, connection=None) -> str:
    return _labeled_id(engine, "handoff_ticket_seq", "HT", 6, connection)


def next_request_id(engine: Engine, connection=None) -> str:
    return _labeled_id(engine, "order_request_seq", "RQ", 6, connection)


def next_tool_call_id(engine: Engine, connection=None) -> str:
    return _labeled_id(engine, "tool_call_id_seq", "TC", 8, connection)


def next_episode_id(engine: Engine, connection=None) -> str:
    """Next EP id. Seed rows are ahead of episode_id_seq, so skip an id already stored."""
    def allocate(conn: Connection) -> str:
        for _ in range(1000):
            episode_id = _labeled_id(engine, "episode_id_seq", "EP", 6, conn)
            taken = conn.execute(
                text("SELECT 1 FROM episodes WHERE episode_id = :episode_id"),
                {"episode_id": episode_id},
            ).first()
            if taken is None:
                return episode_id
        raise RuntimeError("episode_id_seq did not pass existing episode ids")

    if connection is not None:
        return allocate(connection)
    with engine.begin() as own:
        return allocate(own)


def next_profile_fact_id(engine: Engine, connection=None) -> str:
    return _labeled_id(engine, "profile_fact_id_seq", "PF", 6, connection)


def format_event_id(number: int) -> str:
    if number < 1:
        raise ValueError("event ID sequence values must be positive")
    return f"EVT{number:06d}"


def next_event_id(engine: Engine, connection=None) -> str:
    """Allocate an event ID atomically; SQLite support is for test adapters."""
    if engine.dialect.name == "sqlite":
        if connection is None:
            with engine.begin() as sqlite_connection:
                return next_event_id(engine, sqlite_connection)
        with _SQLITE_ID_LOCK:
            number = _SQLITE_NEXT_EVENT_ID.get(engine)
            if number is None:
                maximum = connection.execute(
                    text(
                        "SELECT MAX(CAST(substr(event_id, 4) AS INTEGER)) "
                        "FROM working_events WHERE event_id GLOB 'EVT[0-9]*'"
                    )
                ).scalar_one_or_none()
                number = int(maximum or 0) + 1
            _SQLITE_NEXT_EVENT_ID[engine] = number + 1
            return format_event_id(number)
    return format_event_id(_next_number(engine, "event_id_seq", connection))


def new_turn_id() -> str:
    """Create T + 22 unpadded Base64URL chars from 16 secure random bytes."""
    encoded = base64.urlsafe_b64encode(secrets.token_bytes(16)).decode("ascii")
    turn_id = "T" + encoded.rstrip("=")
    if not _TURN_ID_RE.fullmatch(turn_id):
        raise RuntimeError("Secure turn ID generation produced an invalid value.")
    return turn_id


def is_canonical_turn_id(value: str) -> bool:
    return bool(_CANONICAL_TURN_RE.fullmatch(value or ""))


def is_valid_turn_id(value: str) -> bool:
    """Accept the current S######-T### ID and legacy T+Base64 rows."""
    return bool(_CANONICAL_TURN_RE.fullmatch(value or "") or _TURN_ID_RE.fullmatch(value or ""))


def is_valid_retry_key(value: str) -> bool:
    return bool(_RETRY_KEY_RE.fullmatch(value or ""))


def sync_id_sequences(connection) -> None:
    """Advance PostgreSQL allocators past all existing normalized IDs."""
    for sequence, table, column, pattern in (
        ("customer_id_seq", "customers", "customer_id", r"^C([0-9]+)$"),
        ("order_id_seq", "orders", "order_id", r"^OD([0-9]+)$"),
        ("session_id_seq", "conversation_sessions", "session_id", r"^S([0-9]+)$"),
    ):
        connection.execute(
            text(
                "SELECT setval(CAST(:sequence_name AS regclass), "
                "GREATEST(COALESCE((SELECT MAX(substring(" + column +
                " from :pattern)::bigint) FROM " + table +
                " WHERE " + column + " ~ :pattern), 1), 1), "
                "COALESCE((SELECT MAX(substring(" + column +
                " from :pattern)::bigint) FROM " + table +
                " WHERE " + column + " ~ :pattern), 0) > 0)"
            ),
            {"sequence_name": f"{sequence}", "pattern": pattern},
        )
