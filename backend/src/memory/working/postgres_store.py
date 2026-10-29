"""SQLAlchemy persistence for working events, episodes, and profile facts."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import re
from threading import RLock
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    MetaData,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.engine import Engine, make_url


import uuid
from src.memory.ids import (
    format_turn_id,
    is_canonical_turn_id,
    new_turn_id,
    next_event_id,
    next_session_id,
)


def _json_default(obj: Any) -> Any:
    if isinstance(obj, uuid.UUID):
        return str(obj)
    if isinstance(obj, (datetime, )):
        return obj.isoformat()
    if hasattr(obj, "dict") and callable(obj.dict):
        return obj.dict()
    if hasattr(obj, "model_dump") and callable(obj.model_dump):
        return obj.model_dump()
    return str(obj)


def _dumps_json(value: Any, separators=(",", ":")) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=separators,
        default=_json_default,
    )


def _decode_json(value: Any) -> Any:
    if isinstance(value, str):
        return json.loads(value)
    return value



def _bounded_limit(limit: int, default: int = 10) -> int:
    return max(1, min(int(limit or default), 1000))


def _table_columns(engine: Engine, table: str) -> set[str]:
    inspector = inspect(engine)
    try:
        columns = inspector.get_columns(table)
    except Exception:
        if engine.dialect.name != "sqlite":
            raise
        columns = inspector.get_columns(table, schema="public")
    return {column["name"] for column in columns}


def default_database_url() -> str:
    database_url = (
        os.getenv("SUPABASE_DATABASE_URL") or os.getenv("DATABASE_URL") or ""
    ).strip()
    if not database_url:
        raise RuntimeError(
            "SUPABASE_DATABASE_URL or DATABASE_URL must be configured "
            "for PostgreSQL memory storage."
        )
    return database_url


def checkpointer_database_url() -> str:
    """Prefer the Supavisor pooler for long-lived checkpointer pools.

    Direct ``db.<ref>.supabase.co:5432`` connections are frequently closed on
    idle IPv6 from Windows/dev machines (``pool-1`` errors on Turn 2+).
    ``SUPABASE_POOLER_URL`` is optional; falls back to ``default_database_url``.
    """
    pooler_url = os.getenv("SUPABASE_POOLER_URL", "").strip()
    if pooler_url:
        return pooler_url
    return default_database_url()


def describe_database_url(database_url: str) -> str:
    """Safe host/port/db summary for logs (never includes credentials)."""
    try:
        url = make_url(database_url)
        host = url.host or "unknown-host"
        port = url.port or "default-port"
        database = url.database or "unknown-db"
        query = dict(url.query)
        sslmode = query.get("sslmode", "unset")
        return f"{host}:{port}/{database} sslmode={sslmode}"
    except Exception:
        return "unparseable-database-url"


def _normalized_database_url(database_url: str):
    url = make_url(database_url)
    if url.get_backend_name() == "postgresql":
        if url.drivername in {"postgres", "postgresql"}:
            url = url.set(drivername="postgresql+psycopg2")
        query = dict(url.query)
        query.setdefault("sslmode", "require")
        url = url.set(query=query)
    return url


class PostgresMemoryStore:
    """Persist graph state and customer profile facts in SQL databases.

    Simplified schema: all DDL is owned by src/memory/migrations/*.sql.
    This runtime never creates tables or indexes.
    """

    def __init__(self, database_url: Optional[str] = None):
        configured_url = database_url or default_database_url()
        url = _normalized_database_url(configured_url)
        connect_args = (
            {"connect_timeout": 10}
            if url.get_backend_name() == "postgresql"
            else {}
        )
        self.engine: Engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_recycle=300,
            connect_args=connect_args,
        )
        self.metadata = MetaData()

    def allocate_turn_id(
        self,
        session_id: str,
        retry_key: Optional[str] = None,
    ) -> str:
        """Reserve the next S######-T### ID, or reuse one for the same retry key.

        Sessions that are not yet S###### keep a legacy turn ID so older stores
        can still append the event.
        """
        if not re.fullmatch(r"S\d{6}", session_id or ""):
            return new_turn_id()
        turn_columns = self._optional_columns("turns")
        with self.engine.begin() as connection:
            if self.engine.dialect.name == "postgresql":
                connection.execute(
                    text(
                        "SELECT pg_advisory_xact_lock(hashtextextended(:session_id, 0))"
                    ),
                    {"session_id": session_id},
                )
            if retry_key and "client_retry_key" in turn_columns:
                existing = connection.execute(
                    text(
                        """
                        SELECT turn_id FROM turns
                        WHERE session_id = :session_id
                          AND client_retry_key = :retry_key
                        """
                    ),
                    {"session_id": session_id, "retry_key": retry_key},
                ).mappings().first()
                if existing:
                    return str(existing["turn_id"])
            source = "turns" if "turn_number" in turn_columns else "working_events"
            latest = connection.execute(
                text(
                    f"SELECT MAX(turn_number) AS turn_number FROM {source} "
                    "WHERE session_id = :session_id"
                ),
                {"session_id": session_id},
            ).mappings().one()
            turn_number = int(latest["turn_number"] or 0) + 1
            turn_id = format_turn_id(session_id, turn_number)
            if "turn_id" in turn_columns:
                insert_columns = ["turn_id", "session_id", "turn_number"]
                params = {
                    "turn_id": turn_id,
                    "session_id": session_id,
                    "turn_number": turn_number,
                    "retry_key": retry_key,
                    "trace_json": "{}",
                }
                if "client_retry_key" in turn_columns:
                    insert_columns.append("client_retry_key")
                if "trace_json" in turn_columns:
                    insert_columns.append("trace_json")
                value_sql = []
                for name in insert_columns:
                    if name == "trace_json" and self.engine.dialect.name == "postgresql":
                        value_sql.append("CAST(:trace_json AS jsonb)")
                    elif name == "client_retry_key":
                        value_sql.append(":retry_key")
                    else:
                        value_sql.append(f":{name}")
                connection.execute(
                    text(
                        f"INSERT INTO turns ({', '.join(insert_columns)}) "
                        f"VALUES ({', '.join(value_sql)})"
                    ),
                    params,
                )
            return turn_id

    def _optional_columns(self, table: str) -> set[str]:
        try:
            return _table_columns(self.engine, table)
        except Exception:
            return set()

    def append_turn(
        self,
        *,
        session_id: str,
        turn_id: str,
        customer_id: Optional[str],
        created_at: str,
        payload: Dict[str, Any],
        channel: str = "web_chat",
    ) -> int:
        """Append or idempotently update an event and return its turn number."""
        if is_canonical_turn_id(turn_id) and "trace_json" in self._optional_columns("turns"):
            return self._append_canonical_turn(
                session_id=session_id,
                turn_id=turn_id,
                customer_id=customer_id,
                created_at=created_at,
                payload=payload,
                channel=channel,
            )
        self.ensure_session(
            session_id=session_id,
            customer_id=customer_id,
            channel=channel,
        )
        payload_json = _dumps_json(payload)
        with self.engine.begin() as connection:

            if self.engine.dialect.name == "postgresql":
                connection.execute(
                    text(
                        "SELECT pg_advisory_xact_lock("
                        "hashtextextended(:session_id, 0))"
                    ),
                    {"session_id": session_id},
                )

            existing = connection.execute(
                text(
                    """
                    SELECT turn_number, customer_id, payload_json FROM working_events
                    WHERE session_id = :session_id AND turn_id = :turn_id
                    """
                ),
                {"session_id": session_id, "turn_id": turn_id},
            ).mappings().first()
            if existing:
                turn_number = int(existing["turn_number"])
                event_customer_id = customer_id or existing["customer_id"]
                if not customer_id and existing["customer_id"]:
                    previous_payload = _decode_json(existing["payload_json"]) or {}
                    identity = previous_payload.setdefault("identity", {})
                    identity.setdefault("customer_id", existing["customer_id"])
                    payload_json = json.dumps(
                        previous_payload,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                connection.execute(
                    text(
                        """
                        UPDATE working_events
                        SET customer_id = :customer_id, created_at = :created_at,
                            payload_json = :payload_json
                        WHERE session_id = :session_id AND turn_id = :turn_id
                        """
                    ),
                    {
                        "customer_id": event_customer_id,
                        "created_at": created_at,
                        "payload_json": payload_json,
                        "session_id": session_id,
                        "turn_id": turn_id,
                    },
                )
                return turn_number

            latest = connection.execute(
                text(
                    """
                    SELECT MAX(turn_number) AS turn_number
                    FROM working_events WHERE session_id = :session_id
                    """
                ),
                {"session_id": session_id},
            ).mappings().one()
            turn_number = int(latest["turn_number"] or 0) + 1
            event_id = next_event_id(self.engine, connection)
            connection.execute(
                text(
                    """
                    INSERT INTO working_events (
                        event_id, session_id, turn_id, turn_number, customer_id,
                        created_at, payload_json
                    ) VALUES (
                        :event_id, :session_id, :turn_id, :turn_number,
                        :customer_id, :created_at, :payload_json
                    )
                    """
                ),
                {
                    "event_id": event_id,
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "turn_number": turn_number,
                    "customer_id": customer_id,
                    "created_at": created_at,
                    "payload_json": payload_json,
                },
            )
            return turn_number

    def _append_canonical_turn(
        self,
        *,
        session_id: str,
        turn_id: str,
        customer_id: Optional[str],
        created_at: str,
        payload: Dict[str, Any],
        channel: str,
    ) -> int:
        """Write the turn into public.turns. The ID already encodes the number."""
        self.ensure_session(
            session_id=session_id,
            customer_id=customer_id,
            channel=channel,
        )
        turn_number = int(turn_id.rsplit("-T", 1)[1])
        messages = payload.get("messages") if isinstance(payload, dict) else None
        input_text = ""
        if isinstance(messages, list):
            for message in messages:
                if isinstance(message, dict) and message.get("type") == "human":
                    input_text = str(message.get("content") or "")
                    break
        turn_columns = self._optional_columns("turns")
        trace_sql = (
            "CAST(:trace_json AS jsonb)"
            if self.engine.dialect.name == "postgresql"
            else ":trace_json"
        )
        assignments = [
            "input_masked = excluded.input_masked",
            f"trace_json = excluded.trace_json",
        ]
        insert_columns = [
            "turn_id",
            "session_id",
            "turn_number",
            "input_masked",
            "trace_json",
            "created_at",
        ]
        values = [
            ":turn_id",
            ":session_id",
            ":turn_number",
            ":input_masked",
            trace_sql,
            ":created_at",
        ]
        if "customer_id" in turn_columns:
            insert_columns.insert(3, "customer_id")
            values.insert(3, ":customer_id")
            assignments.insert(
                0,
                "customer_id = COALESCE(excluded.customer_id, turns.customer_id)",
            )
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    f"INSERT INTO turns ({', '.join(insert_columns)}) "
                    f"VALUES ({', '.join(values)}) "
                    f"ON CONFLICT(turn_id) DO UPDATE SET {', '.join(assignments)}"
                ),
                {
                    "turn_id": turn_id,
                    "session_id": session_id,
                    "turn_number": turn_number,
                    "customer_id": customer_id,
                    "input_masked": input_text,
                    "trace_json": _dumps_json(payload),
                    "created_at": created_at,
                },
            )
        return turn_number

    def record_tool_call(
        self,
        *,
        turn_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        result: Any,
        status: str,
        duration_ms: int,
    ) -> None:
        """Persist one finished tool call when the turn ID is canonical."""
        if not is_canonical_turn_id(turn_id):
            return
        if "tool_name" not in self._optional_columns("tool_calls"):
            return
        stored_status = {
            "running": "running",
            "success": "success",
            "success_empty": "success",
            "partial": "success",
            "error": "error",
            "timeout": "timeout",
        }.get(status, "error")
        from src.memory.ids import next_tool_call_id

        argument_sql = (
            "CAST(:arguments AS jsonb)"
            if self.engine.dialect.name == "postgresql"
            else ":arguments"
        )
        result_sql = (
            "CAST(:result AS jsonb)"
            if self.engine.dialect.name == "postgresql"
            else ":result"
        )
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO tool_calls ("
                    "tool_call_id, turn_id, tool_name, arguments_masked, "
                    f"result_masked, status, duration_ms) VALUES ("
                    f":tool_call_id, :turn_id, :tool_name, {argument_sql}, "
                    f"{result_sql}, :status, :duration_ms)"
                ),
                {
                    "tool_call_id": next_tool_call_id(self.engine, connection),
                    "turn_id": turn_id,
                    "tool_name": tool_name,
                    "arguments": _dumps_json(arguments),
                    "result": _dumps_json(result),
                    "status": stored_status,
                    "duration_ms": duration_ms,
                },
            )

    def ensure_session(
        self,
        *,
        session_id: str,
        customer_id: Optional[str] = None,
        channel: str = "web_chat",
    ) -> Optional[str]:
        """Create the session row idempotently, preserving known ownership.

        A missing customer ID never clears a previously resolved customer. A
        conflicting non-null customer ID is rejected instead of reassigning a
        session.
        """
        if not session_id or not session_id.strip():
            raise ValueError(
                "session_id is required to create a conversation session."
            )
        now_fn = "now()" if self.engine.dialect.name != "sqlite" else "datetime('now')"
        with self.engine.begin() as connection:
            session_columns = _table_columns(self.engine, "conversation_sessions")
            activity_update = (
                f"last_activity_at = {now_fn}"
                if "last_activity_at" in session_columns
                else ""
            )
            activity_clause = f", {activity_update}" if activity_update else ""
            connection.execute(
                text(
                    """
                    INSERT INTO conversation_sessions (
                        session_id, customer_id, channel
                    ) VALUES (
                        :session_id, :customer_id, :channel
                    )
                    ON CONFLICT(session_id) DO UPDATE SET
                        customer_id = COALESCE(
                            conversation_sessions.customer_id,
                            excluded.customer_id
                        )""" + activity_clause + """
                    """
                ),
                {
                    "session_id": session_id,
                    "customer_id": customer_id,
                    "channel": channel or "web_chat",
                },
            )
            row = connection.execute(
                text(
                    """
                    SELECT customer_id FROM conversation_sessions
                    WHERE session_id = :session_id
                    """
                ),
                {"session_id": session_id},
            ).mappings().one()
            stored_customer_id = row["customer_id"]
            if (
                customer_id is not None
                and stored_customer_id is not None
                and customer_id != stored_customer_id
            ):
                raise RuntimeError(
                    "Session is already associated with a different customer."
                )
            return stored_customer_id

    def create_session(self, channel: str = "web_chat") -> str:
        """Allocate and insert a fresh session, retrying any ID collision."""
        for _ in range(5):
            session_id = next_session_id(self.engine)
            with self.engine.begin() as connection:
                inserted = connection.execute(
                    text(
                        "INSERT INTO conversation_sessions (session_id, customer_id, channel) "
                        "VALUES (:session_id, NULL, :channel) "
                        "ON CONFLICT(session_id) DO NOTHING"
                    ),
                    {"session_id": session_id, "channel": channel or "web_chat"},
                ).rowcount
            if inserted == 1:
                return session_id
        raise RuntimeError("Could not allocate a unique conversation session ID.")

    def get_session_events(
        self,
        session_id: str,
        customer_id: Optional[str] = None,
        limit: int = 20,
        unassigned_only: bool = False,
    ) -> List[Dict[str, Any]]:
        """Read only a bounded tail of events from the requested session.

        When a customer is known, unassigned events from before identity
        resolution remain visible, but events assigned to another customer do
        not.
        """
        params: Dict[str, Any] = {
            "session_id": session_id,
            "limit": _bounded_limit(limit, default=20),
        }
        customer_filter = ""
        if customer_id:
            customer_filter = (
                " AND (customer_id = :customer_id OR customer_id IS NULL)"
            )
            params["customer_id"] = customer_id
        elif unassigned_only:
            customer_filter = " AND customer_id IS NULL"
        if "trace_json" in self._optional_columns("turns"):
            with self.engine.connect() as connection:
                has_turns = connection.execute(
                    text(
                        "SELECT 1 FROM turns WHERE session_id = :session_id LIMIT 1"
                    ),
                    {"session_id": session_id},
                ).first()
            if has_turns:
                return self._events_from_turns(
                    session_id, params, customer_filter
                )
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(f"""
                    SELECT event_id, session_id, turn_id, turn_number, customer_id,
                           created_at, payload_json
                    FROM (
                        SELECT event_id, session_id, turn_id, turn_number,
                               customer_id, created_at, payload_json
                        FROM working_events
                        WHERE session_id = :session_id{customer_filter}
                        ORDER BY turn_number DESC
                        LIMIT :limit
                    ) recent_events
                    ORDER BY turn_number
                """),
                params,
            ).mappings().all()
        return [
            {
                "event_id": row["event_id"],
                "session_id": row["session_id"],
                "turn_id": row["turn_id"],
                "turn_number": row["turn_number"],
                "customer_id": row["customer_id"],
                "created_at": row["created_at"],
                "payload": _decode_json(row["payload_json"]) or {},
            }
            for row in rows
        ]

    def _events_from_turns(
        self,
        session_id: str,
        params: Dict[str, Any],
        customer_filter: str,
    ) -> List[Dict[str, Any]]:
        has_customer = "customer_id" in self._optional_columns("turns")
        if not has_customer:
            customer_filter = ""
        customer_sql = "customer_id" if has_customer else "NULL AS customer_id"
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    f"""
                    SELECT turn_id, session_id, turn_number, {customer_sql},
                           created_at, trace_json
                    FROM turns
                    WHERE session_id = :session_id{customer_filter}
                    ORDER BY turn_number DESC
                    LIMIT :limit
                    """
                ),
                params,
            ).mappings().all()
        rows = list(reversed(rows))
        return [
            {
                "event_id": row["turn_id"],
                "session_id": row["session_id"],
                "turn_id": row["turn_id"],
                "turn_number": row["turn_number"],
                "customer_id": row["customer_id"],
                "created_at": row["created_at"],
                "payload": _decode_json(row["trace_json"]) or {},
            }
            for row in rows
        ]

    def get_session_customer_id(self, session_id: str) -> Optional[str]:
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT customer_id FROM conversation_sessions
                    WHERE session_id = :session_id
                    """
                ),
                {"session_id": session_id},
            ).mappings().first()
        return row["customer_id"] if row else None

    def update_session_customer_id(
        self, session_id: str, customer_id: str
    ) -> None:
        """Backfill a resolved customer ID across session and working events.

        Updates ``conversation_sessions.customer_id`` and every
        ``working_events.customer_id``/payload identity for the session in a
        single transaction so session and event state stay consistent.
        """
        updated_at = datetime.now(timezone.utc).isoformat()
        with self.engine.begin() as connection:
            conflicting_event = connection.execute(
                text(
                    "SELECT event_id FROM working_events WHERE session_id = :session_id "
                    "AND customer_id IS NOT NULL AND customer_id <> :customer_id LIMIT 1"
                ),
                {"session_id": session_id, "customer_id": customer_id},
            ).first()
            if conflicting_event:
                raise RuntimeError(
                    "Session contains a working event assigned to a different customer."
                )
            # Update the session record (only this session, not others).
            result = connection.execute(
                text(
                    """
                    UPDATE conversation_sessions
                    SET customer_id = :customer_id, updated_at = :updated_at
                    WHERE session_id = :session_id
                      AND (customer_id IS NULL OR customer_id = :customer_id)
                    """
                ),
                {
                    "customer_id": customer_id,
                    "session_id": session_id,
                    "updated_at": updated_at,
                },
            )
            if result.rowcount == 0:
                existing = connection.execute(
                    text(
                        """
                        SELECT customer_id FROM conversation_sessions
                        WHERE session_id = :session_id
                        """
                    ),
                    {"session_id": session_id},
                ).mappings().first()
                if existing and existing["customer_id"] not in (None, customer_id):
                    raise RuntimeError(
                        "Session is already associated with a different customer."
                    )
                if existing is None:
                    raise RuntimeError("Cannot assign a customer to a missing session.")
            # Backfill every working event in this session.
            rows = connection.execute(
                text(
                    """
                    SELECT event_id, payload_json FROM working_events
                    WHERE session_id = :session_id
                      AND (customer_id = :customer_id OR customer_id IS NULL)
                    """
                ),
                {"session_id": session_id, "customer_id": customer_id},
            ).mappings().all()
            for row in rows:
                payload = _decode_json(row["payload_json"]) or {}
                identity = payload.setdefault("identity", {})
                identity["customer_id"] = customer_id
                connection.execute(
                    text(
                        """
                        UPDATE working_events
                        SET customer_id = :customer_id, payload_json = :payload_json
                        WHERE event_id = :event_id AND session_id = :session_id
                          AND (customer_id = :customer_id OR customer_id IS NULL)
                        """
                    ),
                    {
                        "customer_id": customer_id,
                        "payload_json": json.dumps(
                            payload, ensure_ascii=False, separators=(",", ":")
                        ),
                        "event_id": row["event_id"],
                        "session_id": session_id,
                    },
                )

    def save_call_brief(
        self,
        session_id: str,
        customer_id: Optional[str],
        call_brief: Dict[str, Any],
        updated_at: Optional[str] = None,
    ) -> int:
        """Persist one session's latest brief and atomically advance revision."""
        timestamp = updated_at or datetime.now(timezone.utc).isoformat()
        with self.engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    INSERT INTO conversation_sessions (
                        session_id, customer_id, call_brief_json,
                        call_brief_revision, call_brief_updated_at, updated_at
                    ) VALUES (
                        :session_id, :customer_id, :call_brief_json,
                        1, :updated_at, :updated_at
                    )
                    ON CONFLICT(session_id) DO UPDATE SET
                        customer_id = COALESCE(
                            excluded.customer_id,
                            conversation_sessions.customer_id
                        ),
                        call_brief_json = excluded.call_brief_json,
                        call_brief_revision =
                            conversation_sessions.call_brief_revision + 1,
                        call_brief_updated_at = excluded.call_brief_updated_at,
                        updated_at = excluded.updated_at
                    WHERE conversation_sessions.customer_id IS NULL
                       OR excluded.customer_id IS NULL
                       OR conversation_sessions.customer_id = excluded.customer_id
                    """
                ),
                {
                    "session_id": session_id,
                    "customer_id": customer_id,
                    "call_brief_json": json.dumps(
                        call_brief, ensure_ascii=False, separators=(",", ":")
                    ),
                    "updated_at": timestamp,
                },
            )
            row = connection.execute(
                text(
                    """
                    SELECT call_brief_revision FROM conversation_sessions
                    WHERE session_id = :session_id
                    """
                ),
                {"session_id": session_id},
            ).mappings().first()
            if result.rowcount == 0:
                raise RuntimeError(
                    "Call Brief was not saved because the session belongs "
                    "to a different customer."
                )
            if row is None:
                raise RuntimeError("Call Brief session row was not persisted.")
            return int(row["call_brief_revision"])

    def save_episode(
        self,
        *,
        session_id: str,
        customer_id: Optional[str],
        ended_at: str,
        payload: Dict[str, Any],
    ) -> None:
        """Upsert the structured summary of a completed session."""
        columns = _table_columns(self.engine, "episodic_memory")
        if "summary" in columns:
            values: Dict[str, Any] = {
                "session_id": session_id,
                "customer_id": customer_id,
                "ended_at": ended_at,
                "summary": str(payload.get("summary") or "Session completed."),
                "current_need": payload.get("current_need"),
                "outcome": payload.get("outcome"),
                "handoff_reason": payload.get("handoff_reason"),
                "products_advised": json.dumps(
                    payload.get("products_advised", []), ensure_ascii=False
                ),
                "orders_summary": json.dumps(
                    payload.get("orders", []), ensure_ascii=False
                ),
                "open_questions": json.dumps(
                    payload.get("open_questions", []), ensure_ascii=False
                ),
                "open_blockers": json.dumps(
                    payload.get("open_blockers", []), ensure_ascii=False
                ),
                "next_actions": json.dumps(
                    payload.get("next_actions", []), ensure_ascii=False
                ),
                "turn_count": int(payload.get("turn_count") or 0),
                "started_at": payload.get("started_at"),
                "updated_at": ended_at,
            }
            if "source_event_ids" in columns:
                values["source_event_ids"] = (
                    payload.get("event_ids", [])
                    if self.engine.dialect.name != "sqlite"
                    else json.dumps(payload.get("event_ids", []))
                )
            if "payload_json" in columns:
                values["payload_json"] = _dumps_json(payload)
            names = [name for name in values if name in columns]
            insert_columns = ", ".join(names)
            bind_names = ", ".join(f":{name}" for name in names)
            updates = ", ".join(
                f"{name} = excluded.{name}"
                for name in names
                if name != "session_id"
            )
            statement = (
                f"INSERT INTO episodic_memory ({insert_columns}) "
                f"VALUES ({bind_names}) ON CONFLICT(session_id) DO UPDATE SET {updates}"
            )
        else:
            values = {
                "session_id": session_id,
                "customer_id": customer_id,
                "ended_at": ended_at,
                "payload_json": _dumps_json(payload),
            }
            statement = """
                INSERT INTO episodic_memory (
                    session_id, customer_id, ended_at, payload_json
                ) VALUES (
                    :session_id, :customer_id, :ended_at, :payload_json
                )
                ON CONFLICT(session_id) DO UPDATE SET
                    customer_id = excluded.customer_id,
                    ended_at = excluded.ended_at,
                    payload_json = excluded.payload_json
            """

        with self.engine.begin() as connection:
            session_columns = _table_columns(self.engine, "conversation_sessions")
            session_fields = ["customer_id"]
            if "started_at" in session_columns:
                session_fields.append("started_at")
            session_owner = connection.execute(
                text(
                    f"SELECT {', '.join(session_fields)} FROM conversation_sessions "
                    "WHERE session_id = :sid"
                ),
                {"sid": session_id},
            ).mappings().first()
            if session_owner is None:
                raise RuntimeError("Cannot finalize a missing conversation session.")
            owner_id = session_owner["customer_id"]
            if owner_id and customer_id and owner_id != customer_id:
                raise RuntimeError("Cannot finalize a session for a different customer.")
            if "started_at" in values and not values["started_at"]:
                values["started_at"] = session_owner.get("started_at")
            if customer_id and not owner_id:
                connection.execute(
                    text("UPDATE conversation_sessions SET customer_id = :cid "
                         "WHERE session_id = :sid AND customer_id IS NULL"),
                    {"cid": customer_id, "sid": session_id},
                )
            connection.execute(text(statement), values)

            # Finalization fields and the episode commit in the same transaction.
            lifecycle_values = {
                "status": "ended",
                "ended_at": ended_at,
                "finalized_at": ended_at,
                "outcome": payload.get("outcome"),
                "handoff_reason": payload.get("handoff_reason"),
                "updated_at": ended_at,
            }
            assignments = []
            for name, value in lifecycle_values.items():
                if name not in session_columns:
                    continue
                if name in {"ended_at", "finalized_at"}:
                    assignments.append(f"{name} = COALESCE({name}, :{name})")
                elif name == "status":
                    assignments.append("status = 'ended'")
                else:
                    assignments.append(f"{name} = :{name}")
            if assignments:
                connection.execute(
                    text("UPDATE conversation_sessions SET " + ", ".join(assignments)
                         + " WHERE session_id = :session_id"),
                    {**lifecycle_values, "session_id": session_id},
                )

    def finalize_empty_session(
        self,
        *,
        session_id: str,
        customer_id: Optional[str],
        ended_at: str,
    ) -> None:
        """Finalize a session with no turns without creating an empty episode."""
        columns = _table_columns(self.engine, "conversation_sessions")
        lifecycle_values = {
            "status": "ended",
            "ended_at": ended_at,
            "finalized_at": ended_at,
            "updated_at": ended_at,
        }
        assignments = []
        for name, value in lifecycle_values.items():
            if name not in columns:
                continue
            if name in {"ended_at", "finalized_at"}:
                assignments.append(f"{name} = COALESCE({name}, :{name})")
            elif name == "status":
                assignments.append("status = 'ended'")
            else:
                assignments.append(f"{name} = :{name}")
        if customer_id and "customer_id" in columns:
            assignments.append("customer_id = COALESCE(customer_id, :customer_id)")
        with self.engine.begin() as connection:
            result = connection.execute(
                text(
                    "UPDATE conversation_sessions SET " + ", ".join(assignments)
                    + " WHERE session_id = :session_id"
                    + (" AND (customer_id IS NULL OR customer_id = :customer_id)"
                       if customer_id else "")
                ),
                {**lifecycle_values, "session_id": session_id, "customer_id": customer_id},
            )
            if result.rowcount == 0:
                raise RuntimeError(
                    "Empty session could not be finalized: it is missing or belongs "
                    "to a different customer."
                )

    def get_recent_episodes(
        self,
        customer_id: str,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        columns = _table_columns(self.engine, "episodic_memory")
        available = [
            name
            for name in (
                "session_id",
                "customer_id",
                "ended_at",
                "payload_json",
                "summary",
                "current_need",
                "outcome",
                "handoff_reason",
                "products_advised",
                "orders_summary",
                "open_questions",
                "open_blockers",
                "next_actions",
            )
            if name in columns
        ]
        if not {"session_id", "customer_id", "ended_at"}.issubset(columns):
            raise RuntimeError("episodic_memory is missing required columns.")
        selected_columns = ", ".join(available)
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    f"""
                    SELECT {selected_columns}
                    FROM episodic_memory
                    WHERE customer_id = :customer_id
                    ORDER BY ended_at DESC
                    LIMIT :limit
                    """
                ),
                {"customer_id": customer_id, "limit": _bounded_limit(limit)},
            ).mappings().all()
        episodes = []
        json_columns = {
            "payload_json",
            "products_advised",
            "orders_summary",
            "open_questions",
            "open_blockers",
            "next_actions",
        }
        for row in rows:
            payload = _decode_json(row.get("payload_json")) or {}
            if not isinstance(payload, dict):
                payload = {}
            episode = {**payload}
            for name in available:
                if name == "payload_json":
                    continue
                value = row[name]
                if name in json_columns and value is not None:
                    value = _decode_json(value)
                episode[name] = value
            episodes.append(episode)
        return episodes

    def get_profile_facts_with_provenance(
        self, customer_id: str
    ) -> Dict[str, Dict[str, Any]]:
        """Return current profile facts with provenance (simplified schema)."""
        columns = _table_columns(self.engine, "profile_facts")
        required = {"profile_key", "profile_value"}
        if not required.issubset(columns):
            raise RuntimeError("profile_facts is missing current-value columns.")
        optional = (
            "source_session_id", "source_event_id", "source_kind",
            "confidence", "updated_at",
        )
        selected = ["profile_key", "profile_value"] + [
            name for name in optional if name in columns
        ]
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    f"SELECT {', '.join(selected)} FROM profile_facts "
                    "WHERE customer_id = :customer_id"
                ),
                {"customer_id": customer_id},
            ).mappings().all()
        facts = {}
        for row in rows:
            facts[row["profile_key"]] = {
                "value": _decode_json(row["profile_value"]),
                "source_session_id": row.get("source_session_id"),
                "source_event_id": str(row["source_event_id"]) if row.get("source_event_id") else None,
                "source_kind": row.get("source_kind"),
                "confidence": float(row["confidence"]) if row.get("confidence") is not None else None,
                "updated_at": row.get("updated_at"),
            }
        return facts

    def get_profile_facts(self, customer_id: str) -> Dict[str, Any]:
        return {
            key: fact["value"]
            for key, fact in self.get_profile_facts_with_provenance(
                customer_id
            ).items()
        }

    def get_episode(self, session_id: str) -> Optional[Dict[str, Any]]:
        episodes = self.get_recent_episodes_for_session(session_id)
        return episodes

    def get_recent_episodes_for_session(
        self, session_id: str
    ) -> Optional[Dict[str, Any]]:
        columns = _table_columns(self.engine, "episodic_memory")
        available = [
            name
            for name in (
                "session_id",
                "customer_id",
                "ended_at",
                "payload_json",
                "summary",
                "current_need",
                "outcome",
                "handoff_reason",
                "products_advised",
                "orders_summary",
                "open_questions",
                "open_blockers",
                "next_actions",
            )
            if name in columns
        ]
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    f"""
                    SELECT {", ".join(available)}
                    FROM episodic_memory
                    WHERE session_id = :session_id
                    """
                ),
                {"session_id": session_id},
            ).mappings().first()
        if row is None:
            return None
        payload = _decode_json(row.get("payload_json")) or {}
        episode = dict(payload) if isinstance(payload, dict) else {}
        json_columns = {
            "products_advised",
            "orders_summary",
            "open_questions",
            "open_blockers",
            "next_actions",
        }
        for name in available:
            if name == "payload_json":
                continue
            value = row[name]
            if name in json_columns and value is not None:
                value = _decode_json(value)
            episode[name] = value
        return episode

    def save_profile_facts(
        self,
        customer_id: str,
        facts: List[Dict[str, Any]],
        session_id: str,
        updated_at: str,
        source_event_id: Optional[str] = None,
        source_kind: str = "customer_stated",
        confidence: Optional[float] = None,
    ) -> None:
        """UPSERT current profile facts (simplified schema, no history table)."""
        is_sqlite = self.engine.dialect.name == "sqlite"
        columns = _table_columns(self.engine, "profile_facts")
        with self.engine.begin() as connection:
            session_owner = connection.execute(
                text(
                    "SELECT customer_id FROM conversation_sessions "
                    "WHERE session_id = :session_id"
                ),
                {"session_id": session_id},
            ).mappings().first()
            if session_owner is None:
                raise RuntimeError("Cannot save profile facts for a missing session.")
            if session_owner["customer_id"] != customer_id:
                raise RuntimeError("Profile fact customer does not own the source session.")
            for fact in facts:
                key = fact["key"]
                new_value_json = _dumps_json(fact["value"])
                fact_event_id = fact.get("source_event_id", source_event_id)
                if fact_event_id:
                    source_event = connection.execute(
                        text(
                            "SELECT customer_id FROM working_events "
                            "WHERE event_id = :event_id AND session_id = :session_id"
                        ),
                        {"event_id": fact_event_id, "session_id": session_id},
                    ).mappings().first()
                    if source_event is None or source_event["customer_id"] not in (
                        None, customer_id
                    ):
                        raise RuntimeError(
                            "Profile fact event does not belong to the source session/customer."
                        )
                all_values = {
                    "customer_id": customer_id,
                    "profile_key": key,
                    "profile_value": new_value_json,
                    "source_session_id": session_id,
                    "source_event_id": fact_event_id,
                    "source_kind": fact.get("source_kind") or source_kind,
                    "confidence": fact.get("confidence", confidence),
                    "updated_at": updated_at,
                }
                names = [name for name in all_values if name in columns]
                if "profile_value" not in names:
                    raise RuntimeError("profile_facts is missing profile_value.")
                insert_values = []
                for name in names:
                    placeholder = f":{name}"
                    if not is_sqlite and name == "profile_value":
                        placeholder = f"CAST({placeholder} AS JSONB)"
                    elif not is_sqlite and name == "source_event_id":
                        placeholder = f"CAST({placeholder} AS TEXT)"
                    elif not is_sqlite and name == "updated_at":
                        placeholder = f"CAST({placeholder} AS TIMESTAMPTZ)"
                    insert_values.append(placeholder)
                updates = [
                    f"{name} = excluded.{name}"
                    for name in names
                    if name not in {"customer_id", "profile_key"}
                ]
                statement = (
                    f"INSERT INTO profile_facts ({', '.join(names)}) "
                    f"VALUES ({', '.join(insert_values)}) "
                    "ON CONFLICT(customer_id, profile_key) DO UPDATE SET "
                    + ", ".join(updates)
                )
                if is_sqlite:
                    # SQLite has no JSONB/UUID/TIMESTAMPTZ casts; store ISO text.
                    connection.execute(
                        text(
                            statement
                        ),
                        all_values,
                    )
                    continue
                connection.execute(
                    text(statement),
                    all_values,
                )

    def get_profile_fact_history(
        self, customer_id: str, profile_key: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Removed with simplified schema: only current profile_value is kept."""
        raise RuntimeError(
            "profile_fact_history was removed by the simplified schema; "
            "use get_profile_facts_with_provenance() for the current value."
        )

    def close(self) -> None:
        self.engine.dispose()


_default_store: Optional[PostgresMemoryStore] = None
_default_store_lock = RLock()


def get_postgres_memory_store() -> PostgresMemoryStore:
    global _default_store
    if _default_store is None:
        with _default_store_lock:
            if _default_store is None:
                _default_store = PostgresMemoryStore()
    return _default_store


def close_postgres_memory_store() -> None:
    global _default_store
    with _default_store_lock:
        store = _default_store
        _default_store = None
    if store is not None:
        store.close()
