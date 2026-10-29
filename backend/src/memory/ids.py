"""Database-backed identifiers for customer, order, and conversation records."""

from __future__ import annotations

import base64
import re
import secrets
from threading import Lock
from weakref import WeakKeyDictionary

from sqlalchemy import text
from sqlalchemy.engine import Engine

_TURN_ID_RE = re.compile(r"^T[A-Za-z0-9_-]{22}$")
_SQLITE_ID_LOCK = Lock()
_SQLITE_NEXT_EVENT_ID: WeakKeyDictionary[Engine, int] = WeakKeyDictionary()


def _next_number(engine: Engine, sequence: str, connection=None) -> int:
    # Sequence names are constants at call sites; values are atomic in PostgreSQL.
    if connection is not None:
        value = connection.execute(
            text("SELECT nextval(CAST(:sequence_name AS regclass))"),
            {"sequence_name": f"public.{sequence}"},
        ).scalar_one()
        return int(value)
    with engine.begin() as connection:
        value = connection.execute(
            text("SELECT nextval(CAST(:sequence_name AS regclass))"),
            {"sequence_name": f"public.{sequence}"},
        ).scalar_one()
    return int(value)


def next_customer_id(engine: Engine, connection=None) -> str:
    return f"C{_next_number(engine, 'customer_id_seq', connection):03d}"


def next_order_id(engine: Engine, connection=None) -> str:
    return f"OD{_next_number(engine, 'order_id_seq', connection):06d}"


def next_session_id(engine: Engine) -> str:
    return f"S{_next_number(engine, 'session_id_seq'):06d}"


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


def is_valid_turn_id(value: str) -> bool:
    return bool(_TURN_ID_RE.fullmatch(value))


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
                " from :pattern)::bigint) FROM public." + table +
                " WHERE " + column + " ~ :pattern), 1), 1), "
                "COALESCE((SELECT MAX(substring(" + column +
                " from :pattern)::bigint) FROM public." + table +
                " WHERE " + column + " ~ :pattern), 0) > 0)"
            ),
            {"sequence_name": f"public.{sequence}", "pattern": pattern},
        )
