"""SQLAlchemy persistence for working events, episodes, and profile facts."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
import logging
import os
import re
from threading import RLock
from weakref import WeakKeyDictionary
from typing import Any, Dict, List, Optional, Tuple, Union

from sqlalchemy import (
    MetaData,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.pool import StaticPool


import uuid
from vectoriis.agent.timing import timed
from vectoriis.common.privacy import mask_text, mask_value
from vectoriis.common.identifiers import format_turn_id, is_canonical_turn_id, new_turn_id, next_event_id

logger = logging.getLogger(__name__)

DEFAULT_CALL_DATE = "2026-10-15"

MEMORY_EVENT_KINDS = {
    "order.create": "order_created",
    "schedule.callback": "callback_scheduled",
    "handoff.transfer": "handoff_created",
}


class SessionNotFoundError(LookupError, RuntimeError):
    """Phiên hội thoại không tồn tại."""


class SessionOwnershipError(RuntimeError):
    """Phiên đã gắn với một khách hàng khác."""


class SessionEndedError(RuntimeError):
    """Phiên đã kết thúc, không nhận thêm lượt."""


def iso(value: Any) -> Optional[str]:
    """Chuẩn hóa timestamp từ PostgreSQL (datetime) hoặc SQLite (text)."""
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _as_utc_datetime(value: Any) -> Optional[datetime]:
    """Đọc timestamp DB (datetime/ISO text) về UTC aware để so sánh idle."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, date) and not isinstance(value, datetime):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    text_value = str(value).strip()
    if not text_value:
        return None
    try:
        parsed = datetime.fromisoformat(text_value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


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


_CCCD_PATTERN = re.compile(r"\b0\d{11}\b")
_BANK_PATTERN = re.compile(r"\b\d{9,14}\b")
_SHOP_ZONE = timezone(timedelta(hours=7))


def mask_stored_text(value: str) -> str:
    """Same order as the eval mock: CCCD first, then any remaining 9–14 digit run."""
    value = _CCCD_PATTERN.sub(lambda match: match.group()[:4] + "****" + match.group()[-4:], value)
    return _BANK_PATTERN.sub(lambda match: "*" * (len(match.group()) - 4) + match.group()[-4:], value)


def _mask_content(content: Any) -> Any:
    if isinstance(content, str):
        return mask_stored_text(content)
    if isinstance(content, list):
        masked = []
        for block in content:
            if isinstance(block, str):
                masked.append(mask_stored_text(block))
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                masked.append({**block, "text": mask_stored_text(block["text"])})
            else:
                masked.append(block)
        return masked
    return content


def _mask_stored_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Mask CCCD and account numbers in the stored utterance. Structured identity stays intact."""
    messages = payload.get("messages")
    if isinstance(messages, list):
        for message in messages:
            if not isinstance(message, dict) or message.get("type") not in {"human", "user", "ai", "assistant"}:
                continue
            if "content" in message:
                message["content"] = _mask_content(message.get("content"))
            data = message.get("data")
            if isinstance(data, dict) and "content" in data:
                data["content"] = _mask_content(data.get("content"))
    context = payload.get("current_call_context")
    if isinstance(context, dict):
        for key in ("original_text", "normalized_text"):
            if isinstance(context.get(key), str):
                context[key] = mask_stored_text(context[key])
    return payload


def _shop_time(value: str) -> datetime:
    text_value = str(value or "").strip()
    if "T" in text_value:
        stamp = datetime.fromisoformat(text_value)
        return stamp if stamp.tzinfo else stamp.replace(tzinfo=_SHOP_ZONE)
    return datetime.strptime(text_value[:10], "%Y-%m-%d").replace(tzinfo=_SHOP_ZONE)


def privacy_deadline(on: str) -> str:
    return (_shop_time(on) + timedelta(hours=72)).isoformat()

def _lock_session(connection, session_id: str) -> None:
    if connection.dialect.name == "postgresql":
        connection.execute(
            text(
                "SELECT pg_advisory_xact_lock("
                "hashtextextended(current_schema() || ':' || :session_id, 0))"
            ),
            {"session_id": session_id},
        )


def _conflicts(previous: Any, value: Any) -> bool:
    """A new value disagreeing with the one on record. A first value or a deletion is not a conflict."""
    return previous is not None and value is not None and previous != value


def _decode_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            # PostgreSQL JSONB scalar strings are already decoded by the driver.
            return value
    return value


def _bounded_limit(limit: int, default: int = 10) -> int:
    return max(1, min(int(limit or default), 1000))


def _next_text_id(connection, table: str, column: str, prefix: str, width: int) -> str:
    """Test/local adapter for schemas whose production IDs use PostgreSQL sequences."""
    latest = connection.execute(text(
        f"SELECT MAX({column}) FROM {table} WHERE {column} LIKE :pattern"
    ), {"pattern": f"{prefix}%"}).scalar_one_or_none()
    number = 0
    if latest:
        match = re.search(r"(\d+)$", str(latest))
        number = int(match.group(1)) if match else 0
    return f"{prefix}{number + 1:0{width}d}"


_SCHEMA_COLUMNS = WeakKeyDictionary()
_SCHEMA_LOCK = RLock()


def _table_columns(bind: Union[Engine, Connection], table: str) -> set[str]:
    is_conn = isinstance(bind, Connection)
    engine = bind.engine if is_conn else bind
    if engine.dialect.name == "postgresql":
        from vectoriis.eval.environment import storage_schema
        schema = storage_schema()
        with _SCHEMA_LOCK:
            cached = _SCHEMA_COLUMNS.get(engine, {}).get(schema, {}).get(table)
            if cached:
                return set(cached)
            if is_conn:
                rows = bind.execute(text("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema=:schema"), {"schema": schema}).all()
            else:
                with engine.connect() as connection:
                    rows = connection.execute(text("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema=:schema"), {"schema": schema}).all()
            tables = {}
            for row in rows:
                tables.setdefault(row[0], set()).add(row[1])
            _SCHEMA_COLUMNS.setdefault(engine, {})[schema] = {key: frozenset(value) for key, value in tables.items()}
            return set(tables.get(table, set()))
    inspector = inspect(bind)
    from vectoriis.eval.environment import enabled, data_schema
    if engine.dialect.name == "postgresql" and enabled():
        columns = inspector.get_columns(table, schema=data_schema())
        result = {column["name"] for column in columns}
        with _SCHEMA_LOCK:
            _SCHEMA_COLUMNS.setdefault(engine, {})[table] = frozenset(result)
        return result
    try:
        columns = inspector.get_columns(table)
    except Exception:
        if engine.dialect.name != "sqlite":
            raise
        columns = inspector.get_columns(table, schema="public")
    result = {column["name"] for column in columns}
    if engine.dialect.name == "postgresql" and result:
        with _SCHEMA_LOCK:
            _SCHEMA_COLUMNS.setdefault(engine, {})[table] = frozenset(result)
    return result


def default_database_url() -> str:
    pooler_url = (os.getenv("SUPABASE_POOLER_URL") or "").strip()
    if pooler_url:
        return pooler_url
    database_url = (
        os.getenv("SUPABASE_DATABASE_URL") or os.getenv("DATABASE_URL") or ""
    ).strip()
    if not database_url:
        raise RuntimeError(
            "SUPABASE_POOLER_URL, SUPABASE_DATABASE_URL, or DATABASE_URL must be configured "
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


def is_supabase_session_pooler(database_url: str) -> bool:
    """Return true for the stricter Supabase session pooler mode.

    Session mode exposes a smaller per-project connection cap (15) than the
    transaction-mode pooler. When the runtime is pointed at port 5432 we keep the
    SQLAlchemy and checkpoint pools deliberately small to avoid exhausting the
    shared session budget.
    """
    try:
        url = make_url(database_url)
        host = (url.host or "").lower()
        port = url.port or 5432
    except Exception:
        return False
    pooler_host = host.endswith(".pooler.supabase.com") or host.endswith("-pooler.supabase.com")
    return pooler_host and port == 5432


def connection_pool_limits(database_url: str) -> tuple[int, int]:
    """Keep session-mode poolers well under the Supabase project cap."""
    if is_supabase_session_pooler(database_url):
        return 1, 0
    return 2, 2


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

    Simplified schema: all DDL is owned by vectoriis/modules/memory/migrations/*.sql.
    This runtime never creates tables or indexes.
    """

    def __init__(self, database_url: Optional[str] = None):
        configured_url = database_url or default_database_url()
        url = _normalized_database_url(configured_url)
        connect_args = (
            {
                "connect_timeout": 10,
                "keepalives": 1,
                "keepalives_idle": 30,
                "keepalives_interval": 10,
                "keepalives_count": 5,
            }
            if url.get_backend_name() == "postgresql"
            else {}
        )
        engine_options: Dict[str, Any] = {}
        if url.get_backend_name() == "postgresql":
            from vectoriis.modules.memory.database_metrics import TimedQueuePool
            engine_options["poolclass"] = TimedQueuePool
            pool_size, max_overflow = connection_pool_limits(str(url))
            env_pool_size = os.getenv("DB_POOL_SIZE", "").strip()
            env_max_overflow = os.getenv("DB_MAX_OVERFLOW", "").strip()
            if env_pool_size.isdigit():
                pool_size = int(env_pool_size)
            if env_max_overflow.isdigit():
                max_overflow = int(env_max_overflow)
            # Session-mode Supabase allows 15 clients for the whole project. Keep
            # the working-memory pool far below that cap, especially when the app
            # is pointed at the session pooler.
            engine_options["pool_size"] = pool_size
            engine_options["max_overflow"] = max_overflow
        if url.get_backend_name() == "sqlite" and url.database in (None, "", ":memory:"):
            # Keep the schema on one in-memory connection while inspection and
            # transaction helpers open nested engine connections in tests.
            connect_args = {"check_same_thread": False}
            engine_options["poolclass"] = StaticPool
        self.engine: Engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_recycle=300,
            connect_args=connect_args,
            **engine_options,
        )
        self.metadata = MetaData()
        from vectoriis.modules.memory.database_metrics import instrument_engine
        instrument_engine(self.engine)
        from vectoriis.eval.environment import scope_engine
        scope_engine(self.engine)

    def warm_pool(self, count: int = 2) -> None:
        """Open connections at startup so the first CRM lookup is not a new TLS handshake."""
        if self.engine.dialect.name != "postgresql":
            return
        pool_size, max_overflow = connection_pool_limits(str(self.engine.url))
        target = max(1, min(count, pool_size + max_overflow))
        held = []
        try:
            for _ in range(target):
                held.append(self.engine.connect())
            if held:
                _table_columns(held[0], "conversation_sessions")
        except Exception:
            logger.warning("postgres pool warmup failed", exc_info=True)
        finally:
            for connection in held:
                connection.close()

    @timed("allocate_turn_id")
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
                        "SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || ':' || :session_id, 0))"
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

    def _optional_columns(self, table: str, bind: Optional[Union[Engine, Connection]] = None) -> set[str]:
        try:
            return _table_columns(bind or self.engine, table)
        except Exception:
            return set()

    @timed("append_turn")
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
        if isinstance(payload, dict):
            payload = _mask_stored_payload(payload)
        if "trace_json" in self._optional_columns("turns") and (
            is_canonical_turn_id(turn_id) or not self._optional_columns("working_events")
        ):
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
                        "hashtextextended(current_schema() || ':' || :session_id, 0))"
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
        """Write the turn into public.turns.

        Canonical IDs encode the number; other IDs (target schema without
        ``working_events``) reuse their row's number or take the next one.
        """
        self.ensure_session(
            session_id=session_id,
            customer_id=customer_id,
            channel=channel,
        )
        if is_canonical_turn_id(turn_id):
            turn_number = int(turn_id.rsplit("-T", 1)[1])
        else:
            with self.engine.connect() as connection:
                existing = connection.execute(
                    text("SELECT turn_number FROM turns WHERE turn_id = :id"),
                    {"id": turn_id},
                ).scalar_one_or_none()
                turn_number = int(existing or 0) or int(
                    connection.execute(
                        text("SELECT MAX(turn_number) FROM turns WHERE session_id = :sid"),
                        {"sid": session_id},
                    ).scalar_one_or_none()
                    or 0
                ) + 1
        messages = payload.get("messages") if isinstance(payload, dict) else None
        input_text = ""
        if isinstance(messages, list):
            for message in messages:
                if isinstance(message, dict) and message.get("type") in {"human", "user"}:
                    data = message.get("data") if isinstance(message.get("data"), dict) else message
                    input_text = str(data.get("content") or "")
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
        content_fields = {
            "normalized_input_masked": mask_text(
                payload.get("normalized_input_masked") or input_text
            ),
            "assistant_output_masked": mask_text(
                payload.get("assistant_output_masked") or self._assistant_text(payload)
            ),
        }
        for name, value in content_fields.items():
            if name in turn_columns:
                insert_columns.append(name)
                values.append(f":{name}")
                assignments.append(f"{name} = excluded.{name}")
        with self.engine.begin() as connection:
            prior = connection.execute(text("SELECT trace_json FROM turns WHERE turn_id=:id"), {"id": turn_id}).scalar_one_or_none()
            prior = _decode_json(prior) or {}
            if prior.get("_tool_effects"):
                payload = {**payload, "_tool_effects": prior["_tool_effects"]}
            if prior.get("_execution"):
                payload = {**payload, "_execution": prior["_execution"]}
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
                    "input_masked": mask_text(input_text),
                    "trace_json": _dumps_json(payload),
                    "created_at": created_at,
                    **content_fields,
                },
            )
        return turn_number

    @staticmethod
    def _assistant_text(payload: Dict[str, Any]) -> str:
        messages = payload.get("messages") if isinstance(payload, dict) else None
        if isinstance(messages, list):
            for message in reversed(messages):
                if isinstance(message, dict) and message.get("type") in {"ai", "assistant"}:
                    data = message.get("data") if isinstance(message.get("data"), dict) else message
                    content = data.get("content")
                    if isinstance(content, str):
                        return content
        return ""

    @timed("update_turn_latency")
    def update_turn_latency(
        self,
        turn_id: str,
        ttft_ms: int,
        total_latency_ms: int,
        input_mode: Optional[str] = None,
    ) -> None:
        """Store measured request latency (and ``input_mode`` in the trace) when supported."""
        columns = self._optional_columns("turns")
        values = {key: max(0, int(value)) for key, value in {
            "ttft_ms": ttft_ms, "total_latency_ms": total_latency_ms
        }.items() if key in columns}
        if input_mode and "input_mode" in columns:
            values["input_mode"] = input_mode
        if not values and not (input_mode and "trace_json" in columns):
            return
        with self.engine.begin() as connection:
            if values:
                values["turn_id"] = turn_id
                connection.execute(text(
                    "UPDATE turns SET " + ", ".join(f"{key} = :{key}" for key in values if key != "turn_id") +
                    " WHERE turn_id = :turn_id"
                ), values)
            if input_mode and "trace_json" in columns:
                trace = connection.execute(
                    text("SELECT trace_json FROM turns WHERE turn_id = :id"), {"id": turn_id}
                ).scalar_one_or_none()
                if trace is not None:
                    payload = _decode_json(trace) or {}
                    payload["input_mode"] = input_mode
                    self._write_turn_payload(connection, turn_id, payload)

    def claim_turn_execution(self, turn_id: str, fingerprint: str):
        from fastapi import HTTPException
        with self.engine.begin() as connection:
            if self.engine.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || ':' || :id, 0))"), {"id": turn_id})
            value = connection.execute(text("SELECT trace_json FROM turns WHERE turn_id=:id"), {"id": turn_id}).scalar_one()
            payload = _decode_json(value) or {}
            previous = payload.get("_execution")
            if previous:
                if previous["fingerprint"] != fingerprint:
                    raise HTTPException(409, "Retry key was reused with a different request")
                if previous["state"] == "completed":
                    return previous["response"]
                raise HTTPException(409, {"state": previous["state"], "message": "This logical turn cannot be executed again"})
            if payload.get("messages"):
                raise HTTPException(409, "A pre-existing turn needs reconciliation before replay")
            payload["_execution"] = {"fingerprint": fingerprint, "state": "running"}
            self._write_turn_payload(connection, turn_id, payload)
        return None

    @timed("finish_turn_execution")
    def finish_turn_execution(self, turn_id: str, response):
        with self.engine.begin() as connection:
            value = connection.execute(text("SELECT trace_json FROM turns WHERE turn_id=:id"), {"id": turn_id}).scalar_one()
            payload = _decode_json(value) or {}
            payload["_execution"].update(state="completed" if response is not None else "indeterminate", response=response)
            self._write_turn_payload(connection, turn_id, payload)

    def claim_tool_effect(self, turn_id: str, key: str, name: str):
        """Reserve a write before I/O. Unknown/crashed writes are never replayed."""
        with self.engine.begin() as connection:
            if self.engine.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || ':' || :id, 0))"), {"id": turn_id})
            value = connection.execute(text("SELECT trace_json FROM turns WHERE turn_id=:id"), {"id": turn_id}).scalar_one()
            payload = _decode_json(value) or {}
            effects = payload.setdefault("_tool_effects", {})
            if key in effects:
                effect = effects[key]
                if effect["state"] == "completed":
                    return effect["result"]
                return {"status": "blocked", "error": "write_indeterminate", "tool": name, "retryable": False}
            for previous in effects.values():
                if previous.get("tool") != name:
                    continue
                if previous.get("state") != "completed":
                    return {"status": "blocked", "error": "write_indeterminate", "tool": name, "retryable": False}
                result = previous.get("result") or {}
                if isinstance(result, dict) and (result.get("callback_id") or result.get("ticket_id") or result.get("status") in {"created", "updated", "pickup_scheduled", "queued", "success"}):
                    return {"status": "blocked", "error": "write_already_completed_in_turn", "tool": name, "retryable": False}
            effects[key] = {"state": "running", "tool": name}
            self._write_turn_payload(connection, turn_id, payload)
        return None

    def finish_tool_effect(self, turn_id: str, key: str, result, state: str):
        with self.engine.begin() as connection:
            if self.engine.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || ':' || :id, 0))"), {"id": turn_id})
            value = connection.execute(text("SELECT trace_json FROM turns WHERE turn_id=:id"), {"id": turn_id}).scalar_one()
            payload = _decode_json(value) or {}
            effect = payload.setdefault("_tool_effects", {}).setdefault(key, {})
            effect.update(state=state, result=result)
            self._write_turn_payload(connection, turn_id, payload)

    def _write_turn_payload(self, connection, turn_id, payload):
        value_sql = "CAST(:payload AS jsonb)" if self.engine.dialect.name == "postgresql" else ":payload"
        connection.execute(text(f"UPDATE turns SET trace_json={value_sql} WHERE turn_id=:id"), {"payload": _dumps_json(payload), "id": turn_id})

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
        from vectoriis.common.identifiers import next_tool_call_id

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
                    "arguments": _dumps_json(mask_value(arguments)),
                    "result": _dumps_json(mask_value(result)),
                    "status": stored_status,
                    "duration_ms": duration_ms,
                },
            )

    @timed("ensure_session")
    def ensure_session(
        self,
        *,
        session_id: str,
        customer_id: Optional[str] = None,
        channel: str = "web_chat",
        call_date: str = DEFAULT_CALL_DATE,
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
        session_columns = self._optional_columns("conversation_sessions")
        with self.engine.begin() as connection:
            activity_update = (
                f"last_activity_at = {now_fn}"
                if "last_activity_at" in session_columns
                else ""
            )
            activity_clause = f", {activity_update}" if activity_update else ""
            names, values = self._new_session_columns(session_columns)
            connection.execute(
                text(
                    f"""
                    INSERT INTO conversation_sessions ({names})
                    VALUES ({values})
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
                    "call_date": call_date,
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
                raise SessionOwnershipError(
                    "Session is already associated with a different customer."
                )
            return stored_customer_id

    @staticmethod
    def _new_session_columns(session_columns: set[str]) -> tuple[str, str]:
        """Cột INSERT cho phiên mới; ``call_date``/``status`` chỉ có ở target schema."""
        names = ["session_id", "customer_id", "channel"]
        values = [":session_id", ":customer_id", ":channel"]
        if "call_date" in session_columns:
            names.append("call_date")
            values.append(":call_date")
        if "status" in session_columns:
            names.append("status")
            values.append("'active'")
        return ", ".join(names), ", ".join(values)


    @timed("create_session")
    def create_session(self, channel: str = "web_chat", call_date: Optional[str] = None) -> str:
        """Allocate and insert a fresh session, retrying any ID collision."""
        session_columns = self._optional_columns("conversation_sessions")
        for _ in range(5):
            with self.engine.begin() as connection:
                # The current Supabase schema intentionally has no session
                # sequence. Serialize allocation and continue after the largest
                # business ID already present instead of requiring DDL.
                if self.engine.dialect.name == "postgresql":
                    connection.execute(
                        text("SELECT pg_advisory_xact_lock(hashtext(current_schema() || :lock_key))"),
                        {"lock_key": ":sc2026-session-id"},
                    )
                if self.engine.dialect.name == "postgresql":
                    latest = connection.execute(text(
                        "SELECT MAX(CAST(substring(session_id from 2) AS INTEGER)) "
                        "FROM conversation_sessions WHERE session_id ~ '^S[0-9]+$'"
                    )).scalar_one_or_none()
                    next_number = int(latest or 0) + 1
                else:
                    ids = connection.execute(text(
                        "SELECT session_id FROM conversation_sessions WHERE session_id LIKE 'S%'"
                    )).scalars().all()
                    numbers = [int(match.group(1)) for value in ids
                               if (match := re.fullmatch(r"S(\d+)", str(value)))]
                    next_number = max(numbers, default=0) + 1
                session_id = f"S{next_number:06d}"
                columns = ["session_id", "customer_id", "channel"]
                params: Dict[str, Any] = {
                    "session_id": session_id,
                    "channel": channel or "web_chat",
                }
                if call_date and "call_date" in session_columns:
                    columns.append("call_date")
                    params["call_date"] = call_date
                if "status" in session_columns:
                    columns.append("status")
                    params["status"] = "active"
                values = ", ".join("NULL" if name == "customer_id" else f":{name}" for name in columns)
                inserted = connection.execute(
                    text(
                        f"INSERT INTO conversation_sessions ({', '.join(columns)}) "
                        f"VALUES ({values}) "
                        "ON CONFLICT(session_id) DO NOTHING"
                    ),
                    params,
                ).rowcount
            if inserted == 1:
                return session_id
        raise RuntimeError("Could not allocate a unique conversation session ID.")

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        columns = self._optional_columns("conversation_sessions")
        wanted = (
            "session_id", "customer_id", "channel", "call_date", "status",
            "outcome", "call_brief_json", "started_at", "ended_at",
        )
        select = ", ".join(
            name if name in columns or name == "session_id" else f"NULL AS {name}"
            for name in wanted
        )
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    f"SELECT {select} FROM conversation_sessions "
                    "WHERE session_id = :session_id"
                ),
                {"session_id": session_id},
            ).mappings().first()
        if row is None:
            return None
        session = dict(row)
        session["call_brief_json"] = _decode_json(row["call_brief_json"])
        return session

    def get_turn(self, session_id: str, turn_id: str) -> Optional[Dict[str, Any]]:
        """Tìm lượt theo mã chuẩn ``S######-T###`` hoặc idempotency key của client."""
        columns = self._optional_columns("turns")
        if not columns:
            return None
        match = "turn_id = :turn_id"
        if "client_retry_key" in columns:
            match = f"({match} OR client_retry_key = :turn_id)"
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    f"SELECT {self._turn_select(columns)} FROM turns "
                    f"WHERE session_id = :session_id AND {match}"
                ),
                {"turn_id": str(turn_id), "session_id": session_id},
            ).mappings().first()
        if row is None:
            return None
        turn = dict(row)
        turn["trace_json"] = _decode_json(row["trace_json"]) or {}
        return turn

    def list_turns(
        self, session_id: str, *, limit: int = 20, after_turn_number: int = 0
    ) -> List[Dict[str, Any]]:
        columns = self._optional_columns("turns")
        if not columns:
            return []
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    f"SELECT {self._turn_select(columns)} FROM turns "
                    "WHERE session_id = :session_id AND turn_number > :after "
                    "ORDER BY turn_number LIMIT :limit"
                ),
                {
                    "session_id": session_id,
                    "after": int(after_turn_number),
                    "limit": _bounded_limit(limit),
                },
            ).mappings().all()
        turns = []
        for row in rows:
            turn = dict(row)
            turn["trace_json"] = _decode_json(row["trace_json"]) or {}
            turns.append(turn)
        return turns


    @staticmethod
    def _turn_select(columns: set[str]) -> str:
        wanted = (
            "turn_id", "session_id", "turn_number", "input_masked",
            "assistant_output_masked", "trace_json", "ttft_ms",
            "total_latency_ms", "created_at",
        )
        return ", ".join(
            name if name in columns else f"NULL AS {name}" for name in wanted
        )

    def list_memory_events(
        self,
        *,
        customer_id: Optional[str] = None,
        session_id: Optional[str] = None,
        layer: Optional[str] = None,
        turn_number: Optional[int] = None,
        before: Optional[Tuple[str, str]] = None,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """Dòng thời gian bộ nhớ, mới nhất trước, lọc theo khách và/hoặc phiên.

        ``before`` là con trỏ ``(occurred_at, event_id)`` của phần tử cuối trang trước.
        """
        if not customer_id and not session_id:
            raise ValueError("customer_id or session_id is required.")
        clauses, fact_clauses, params = [], [], {}
        if customer_id:
            clauses.append("s.customer_id = :customer_id")
            fact_clauses.append("f.customer_id = :customer_id")
            params["customer_id"] = customer_id
        if session_id:
            clauses.append("s.session_id = :session_id")
            fact_clauses.append("t.session_id = :session_id")
            params["session_id"] = session_id
        where = " AND ".join(clauses)
        events: List[Dict[str, Any]] = []
        with self.engine.connect() as connection:
            # shortcut: gộp bốn nguồn rồi sắp xếp trong Python; đủ cho dữ liệu
            # theo một khách, chuyển sang UNION ALL + keyset khi lịch sử lớn.
            if layer in (None, "working"):
                for row in connection.execute(
                    text(
                        "SELECT t.turn_id, t.session_id, t.turn_number, t.created_at, "
                        "t.input_masked FROM turns t JOIN conversation_sessions s "
                        f"ON s.session_id = t.session_id WHERE {where}"
                    ),
                    params,
                ).mappings():
                    events.append({
                        "event_id": str(row["turn_id"]),
                        "occurred_at": iso(row["created_at"]),
                        "layer": "working",
                        "kind": "turn_saved",
                        "session_id": row["session_id"],
                        "turn_number": row["turn_number"],
                        "summary": (row["input_masked"] or "")[:300],
                    })
            if layer in (None, "profile"):
                rows = connection.execute(
                    text(
                        "SELECT v.version_id, v.fact_id, v.value, v.source_kind, "
                        "v.recorded_at, f.profile_key, t.session_id, t.turn_number "
                        "FROM profile_fact_versions v "
                        "JOIN profile_facts f ON f.fact_id = v.fact_id "
                        "LEFT JOIN turns t ON t.turn_id = v.source_turn_id "
                        "WHERE v.accepted = :accepted AND "
                        + " AND ".join(fact_clauses)
                        + " ORDER BY v.fact_id, v.recorded_at"
                    ),
                    {**params, "accepted": True},
                ).mappings().all()
                previous: Dict[str, Any] = {}
                for row in rows:
                    value = _decode_json(row["value"])
                    fact_id = str(row["fact_id"])
                    has_previous = fact_id in previous
                    events.append({
                        "event_id": str(row["version_id"]),
                        "occurred_at": iso(row["recorded_at"]),
                        "layer": "profile",
                        "kind": "fact_superseded" if has_previous else "fact_set",
                        "session_id": row["session_id"],
                        "turn_number": row["turn_number"],
                        "key": row["profile_key"],
                        "value": mask_value(value),
                        "previous_value": mask_value(previous.get(fact_id)),
                        "conflict": _conflicts(previous.get(fact_id), value),
                        "source_kind": row["source_kind"],
                        "summary": f"{row['profile_key']}",
                    })
                    previous[fact_id] = value
            if layer in (None, "episodic"):
                for row in connection.execute(
                    text(
                        "SELECT e.episode_id, e.session_id, e.summary_masked, e.generated_at "
                        "FROM episodes e JOIN conversation_sessions s "
                        f"ON s.session_id = e.session_id WHERE {where}"
                    ),
                    params,
                ).mappings():
                    events.append({
                        "event_id": str(row["episode_id"]),
                        "occurred_at": iso(row["generated_at"]),
                        "layer": "episodic",
                        "kind": "episode_written",
                        "session_id": row["session_id"],
                        "turn_number": None,
                        "summary": (row["summary_masked"] or "")[:300],
                    })
            if layer in (None, "system"):
                for row in connection.execute(
                    text(
                        "SELECT c.tool_call_id, c.tool_name, c.result_masked, c.created_at, "
                        "t.session_id, t.turn_number FROM tool_calls c "
                        "JOIN turns t ON t.turn_id = c.turn_id "
                        "JOIN conversation_sessions s ON s.session_id = t.session_id "
                        f"WHERE c.status = 'success' AND c.tool_name IN "
                        "('order.create', 'schedule.callback', 'handoff.transfer') "
                        f"AND {where}"
                    ),
                    params,
                ).mappings():
                    result = _decode_json(row["result_masked"]) or {}
                    events.append({
                        "event_id": str(row["tool_call_id"]),
                        "occurred_at": iso(row["created_at"]),
                        "layer": "system",
                        "kind": MEMORY_EVENT_KINDS[row["tool_name"]],
                        "session_id": row["session_id"],
                        "turn_number": row["turn_number"],
                        "value": result,
                        "summary": _system_event_summary(row["tool_name"], result),
                    })
        if turn_number is not None:
            events = [event for event in events if event.get("turn_number") == turn_number]
        events.sort(key=lambda event: (event["occurred_at"] or "", event["event_id"]), reverse=True)
        if before is not None:
            events = [
                event for event in events
                if (event["occurred_at"] or "", event["event_id"]) < tuple(before)
            ]
        return events[: _bounded_limit(limit, default=20)]

    @timed("get_session_events")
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
            if not self._optional_columns("working_events"):
                return []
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
        turn_columns = self._optional_columns("turns")
        event_columns = self._optional_columns("working_events")
        session_columns = self._optional_columns("conversation_sessions")
        with self.engine.begin() as connection:
            source_table = "turns" if turn_columns else "working_events"
            source_id = "turn_id" if turn_columns else "event_id"
            conflicting_event = None
            if "customer_id" in (turn_columns if turn_columns else event_columns):
                conflicting_event = connection.execute(text(
                    f"SELECT {source_id} FROM {source_table} WHERE session_id = :session_id "
                    "AND customer_id IS NOT NULL AND customer_id <> :customer_id LIMIT 1"
                ), {"session_id": session_id, "customer_id": customer_id}).first()
            if conflicting_event:
                raise SessionOwnershipError(
                    "Session contains a working event assigned to a different customer."
                )
            session_updates = ["customer_id = :customer_id"]
            if "updated_at" in session_columns:
                session_updates.append("updated_at = :updated_at")
            result = connection.execute(
                text(
                    "UPDATE conversation_sessions SET " + ", ".join(session_updates) +
                    " WHERE session_id = :session_id AND "
                    "(customer_id IS NULL OR customer_id = :customer_id)"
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
                    raise SessionOwnershipError(
                        "Session is already associated with a different customer."
                    )
                if existing is None:
                    raise SessionNotFoundError("Cannot assign a customer to a missing session.")
            if turn_columns:
                if "customer_id" in turn_columns:
                    connection.execute(text(
                        "UPDATE turns SET customer_id = :customer_id WHERE session_id = :session_id "
                        "AND (customer_id IS NULL OR customer_id = :customer_id)"
                    ), {"customer_id": customer_id, "session_id": session_id})
                if "trace_json" in turn_columns:
                    # graph_runner khôi phục danh tính giữa các lượt từ trace_json.identity.
                    for row in connection.execute(
                        text("SELECT turn_id, trace_json FROM turns WHERE session_id = :session_id"),
                        {"session_id": session_id},
                    ).mappings().all():
                        trace = _decode_json(row["trace_json"]) or {}
                        trace.setdefault("identity", {})["customer_id"] = customer_id
                        self._write_turn_payload(connection, row["turn_id"], trace)
                return
            if not event_columns:
                return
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

    @timed("save_call_brief")
    def save_call_brief(
        self,
        session_id: str,
        customer_id: Optional[str],
        call_brief: Dict[str, Any],
        updated_at: Optional[str] = None,
    ) -> int:
        """Persist one session's latest brief and atomically advance revision."""
        timestamp = updated_at or datetime.now(timezone.utc).isoformat()
        columns = self._optional_columns("conversation_sessions")
        if "call_brief_revision" not in columns:
            # Target schema: revision nằm trong call_brief_json, không có cột riêng.
            self.ensure_session(session_id=session_id, customer_id=customer_id)
            brief_expr = "CAST(:brief AS JSONB)" if self.engine.dialect.name == "postgresql" else ":brief"
            with self.engine.begin() as connection:
                _lock_session(connection, session_id)
                row = connection.execute(
                    text(
                        "SELECT customer_id, call_brief_json FROM conversation_sessions "
                        "WHERE session_id = :session_id"
                    ),
                    {"session_id": session_id},
                ).mappings().one()
                owner = row["customer_id"]
                if owner and customer_id and owner != customer_id:
                    raise SessionOwnershipError(
                        "Call Brief was not saved because the session belongs "
                        "to a different customer."
                    )
                previous = _decode_json(row["call_brief_json"]) or {}
                revision = int(previous.get("call_brief_revision") or 0) + 1
                connection.execute(
                    text(
                        f"UPDATE conversation_sessions SET call_brief_json = {brief_expr}, "
                        "customer_id = COALESCE(customer_id, :customer_id) "
                        "WHERE session_id = :session_id"
                    ),
                    {
                        "brief": _dumps_json({
                            **call_brief,
                            "call_brief_revision": revision,
                            "call_brief_updated_at": timestamp,
                        }),
                        "session_id": session_id,
                        "customer_id": customer_id,
                    },
                )
            return revision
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
        episode_columns = self._optional_columns("episodes")
        if episode_columns:
            session_columns = self._optional_columns("conversation_sessions")
            with self.engine.begin() as connection:
                owner = connection.execute(text(
                    "SELECT customer_id FROM conversation_sessions WHERE session_id = :sid"
                ), {"sid": session_id}).mappings().first()
                if owner is None:
                    raise SessionNotFoundError("Cannot finalize a missing conversation session.")
                if owner["customer_id"] and customer_id and owner["customer_id"] != customer_id:
                    raise SessionOwnershipError("Cannot finalize a session for a different customer.")
                summary = mask_text(str(payload.get("summary") or "Session completed."))
                context = mask_value({key: value for key, value in payload.items()
                                      if key != "summary"})
                cast_json = "CAST(:context AS JSONB)" if self.engine.dialect.name == "postgresql" else ":context"
                from vectoriis.common.identifiers import next_episode_id
                episode_id = (next_episode_id(self.engine, connection)
                              if self.engine.dialect.name == "postgresql"
                              else _next_text_id(connection, "episodes", "episode_id", "EP", 6))
                from vectoriis.agent.nodes.persistence_nodes import episode_quote_columns
                quote = episode_quote_columns(payload)
                insert_columns = ["episode_id", "session_id", "customer_id", "summary_masked", "useful_context"]
                insert_values = [":episode_id", ":session_id", ":customer_id", ":summary", cast_json]
                updates = [
                    "customer_id = COALESCE(excluded.customer_id, episodes.customer_id)",
                    "summary_masked = excluded.summary_masked",
                    "useful_context = excluded.useful_context",
                ]
                params = {
                    "episode_id": episode_id,
                    "session_id": session_id,
                    "customer_id": customer_id,
                    "summary": summary,
                    "context": _dumps_json(context),
                }
                for name in ("product_advised", "price_quoted_vnd", "promo_code"):
                    if name in episode_columns:
                        insert_columns.append(name)
                        insert_values.append(f":{name}")
                        updates.append(f"{name} = excluded.{name}")
                        params[name] = quote[name]
                connection.execute(text(
                    f"INSERT INTO episodes ({', '.join(insert_columns)}) "
                    f"VALUES ({', '.join(insert_values)}) "
                    "ON CONFLICT(session_id) DO UPDATE SET "
                    + ", ".join(updates)
                ), params)
                lifecycle = {"status": "ended", "ended_at": ended_at, "outcome": payload.get("outcome")}
                assignments = []
                lifecycle_values = {**lifecycle, "session_id": session_id}
                if customer_id and "customer_id" in session_columns:
                    assignments.append("customer_id = COALESCE(customer_id, :customer_id)")
                    lifecycle_values["customer_id"] = customer_id
                for name, value in lifecycle.items():
                    if name == "ended_at" and name in session_columns:
                        # Kết thúc lại phiên (idempotent) giữ thời điểm kết thúc đầu tiên.
                        assignments.append("ended_at = COALESCE(ended_at, :ended_at)")
                    elif name in session_columns:
                        assignments.append(f"{name} = :{name}")
                if assignments:
                    connection.execute(text("UPDATE conversation_sessions SET " + ", ".join(assignments) +
                                            " WHERE session_id = :session_id"),
                                       lifecycle_values)
            return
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

        session_columns = self._optional_columns("conversation_sessions")
        with self.engine.begin() as connection:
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
                raise SessionNotFoundError("Cannot finalize a missing conversation session.")
            owner_id = session_owner["customer_id"]
            if owner_id and customer_id and owner_id != customer_id:
                raise SessionOwnershipError("Cannot finalize a session for a different customer.")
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

    def session_has_customer_turns(self, session_id: str) -> bool:
        """True khi phiên đã có ít nhất một lượt (tin nhắn phía khách)."""
        if not session_id:
            return False
        if self._optional_columns("turns"):
            with self.engine.connect() as connection:
                row = connection.execute(
                    text("SELECT 1 FROM turns WHERE session_id = :session_id LIMIT 1"),
                    {"session_id": session_id},
                ).first()
            return row is not None
        return bool(self.get_session_events(session_id, limit=1))

    def list_idle_open_sessions(self, *, idle_seconds: int) -> List[Dict[str, Any]]:
        """Phiên còn mở và không hoạt động quá ``idle_seconds`` (theo turn cuối hoặc started_at)."""
        if idle_seconds <= 0:
            return []
        columns = self._optional_columns("conversation_sessions")
        has_turns = bool(self._optional_columns("turns"))
        fields = ["s.session_id", "s.customer_id"]
        fields.append("s.started_at" if "started_at" in columns else "NULL AS started_at")
        if "channel" in columns:
            fields.append("s.channel")
        where = ["1=1"]
        if "status" in columns:
            where.append("COALESCE(s.status, 'active') = 'active'")
        if "ended_at" in columns:
            where.append("s.ended_at IS NULL")
        last_turn = (
            "(SELECT MAX(t.created_at) FROM turns t WHERE t.session_id = s.session_id)"
            if has_turns
            else "NULL"
        )
        query = (
            f"SELECT {', '.join(fields)}, {last_turn} AS last_turn_at "
            f"FROM conversation_sessions s WHERE {' AND '.join(where)}"
        )
        with self.engine.connect() as connection:
            rows = connection.execute(text(query)).mappings().all()
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=idle_seconds)
        idle: List[Dict[str, Any]] = []
        for row in rows:
            activity = row.get("last_turn_at") or row.get("started_at")
            parsed = _as_utc_datetime(activity)
            if parsed is None or parsed > cutoff:
                continue
            idle.append(
                {
                    "session_id": row["session_id"],
                    "customer_id": row.get("customer_id"),
                    "channel": row.get("channel"),
                    "last_activity_at": parsed.isoformat(),
                    "has_customer_turns": row.get("last_turn_at") is not None,
                }
            )
        return idle

    def delete_session(self, session_id: str) -> bool:
        """Xóa hẳn phiên. Xóa con trước để tương thích schema RESTRICT lẫn CASCADE."""
        if not session_id or not session_id.strip():
            raise ValueError("session_id is required to delete a conversation session.")
        with self.engine.begin() as connection:
            if self._optional_columns("working_events"):
                connection.execute(
                    text("DELETE FROM working_events WHERE session_id = :session_id"),
                    {"session_id": session_id},
                )
            if self._optional_columns("episodic_memory"):
                connection.execute(
                    text("DELETE FROM episodic_memory WHERE session_id = :session_id"),
                    {"session_id": session_id},
                )
            if self._optional_columns("episodes"):
                connection.execute(
                    text("DELETE FROM episodes WHERE session_id = :session_id"),
                    {"session_id": session_id},
                )
            if self._optional_columns("turns"):
                connection.execute(
                    text("DELETE FROM turns WHERE session_id = :session_id"),
                    {"session_id": session_id},
                )
            result = connection.execute(
                text("DELETE FROM conversation_sessions WHERE session_id = :session_id"),
                {"session_id": session_id},
            )
            return int(result.rowcount or 0) > 0

    def finalize_empty_session(
        self,
        *,
        session_id: str,
        customer_id: Optional[str],
        ended_at: str,
    ) -> None:
        """Giữ API cũ: phiên trống được xóa hẳn, không để lại row ``ended``."""
        del customer_id, ended_at
        if self.session_has_customer_turns(session_id):
            raise RuntimeError(
                "Session has customer turns and cannot be discarded as empty."
            )
        if not self.delete_session(session_id):
            raise RuntimeError(
                "Empty session could not be discarded: it is missing or already removed."
            )

    def get_recent_episodes(
        self,
        customer_id: str,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        from vectoriis.eval.context import cross_session_memory_enabled
        if not cross_session_memory_enabled():
            return []
        if self._optional_columns("episodes"):
            from vectoriis.eval.context import scope
            current = scope.get()
            params = {"customer_id": customer_id, "limit": _bounded_limit(limit)}
            date_filter = ""
            if current:
                date_filter = " AND s.call_date <= :call_date AND s.session_id <> :current_session"
                params.update(call_date=current.call_date, current_session=current.session_id)
            episode_columns = self._optional_columns("episodes")
            quote_names = [
                name for name in ("product_advised", "price_quoted_vnd", "promo_code")
                if name in episode_columns
            ]
            quote_sql = "".join(f", e.{name}" for name in quote_names)
            with self.engine.connect() as connection:
                rows = connection.execute(text(
                    "SELECT e.session_id, e.customer_id, e.summary_masked, e.useful_context, "
                    "e.generated_at, s.ended_at, s.call_date, s.channel" + quote_sql + " "
                    "FROM episodes e LEFT JOIN conversation_sessions s USING (session_id) "
                    "WHERE e.customer_id = :customer_id" + date_filter + " "
                    "ORDER BY e.generated_at DESC LIMIT :limit"
                ), params).mappings().all()
            loaded = []
            for row in rows:
                item = {**(_decode_json(row["useful_context"]) or {}),
                        "session_id": row["session_id"], "customer_id": row["customer_id"],
                        "summary": row["summary_masked"], "generated_at": row["generated_at"],
                        "ended_at": row["call_date"] if current else row["ended_at"], "channel": row["channel"]}
                for name in quote_names:
                    if row[name] is not None:
                        item[name] = row[name]
                loaded.append(item)
            return loaded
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
        from vectoriis.eval.context import cross_session_memory_enabled
        if not cross_session_memory_enabled():
            return {}
        columns = _table_columns(self.engine, "profile_facts")
        if "current_value" in columns:
            from vectoriis.agent.runtime import current_turn
            runtime = current_turn.get()
            as_of = runtime.call_date if runtime else datetime.now(timezone.utc).date().isoformat()
            expiry_filter = " AND (pf.valid_until IS NULL OR CAST(pf.valid_until AS DATE) >= CAST(:as_of AS DATE))" if "valid_until" in columns else ""
            with self.engine.connect() as connection:
                rows = connection.execute(text(
                    "SELECT pf.fact_id, pf.profile_key, pf.current_value, pf.status, pf.updated_at, "
                    "(SELECT source_turn_id FROM profile_fact_versions fv WHERE fv.fact_id = pf.fact_id "
                    "AND fv.accepted = TRUE ORDER BY recorded_at DESC LIMIT 1) AS source_turn_id, "
                    "(SELECT t.session_id FROM profile_fact_versions fv LEFT JOIN turns t "
                    "ON t.turn_id = fv.source_turn_id WHERE fv.fact_id = pf.fact_id "
                    "AND fv.accepted = TRUE ORDER BY fv.recorded_at DESC LIMIT 1) AS source_session_id, "
                    "(SELECT source_kind FROM profile_fact_versions fv WHERE fv.fact_id = pf.fact_id "
                    "AND fv.accepted = TRUE ORDER BY recorded_at DESC LIMIT 1) AS source_kind, "
                    "(SELECT recorded_at FROM profile_fact_versions fv WHERE fv.fact_id = pf.fact_id "
                    "AND fv.accepted = TRUE ORDER BY recorded_at DESC LIMIT 1) AS recorded_at "
                    "FROM profile_facts pf WHERE pf.customer_id = :customer_id "
                    "AND COALESCE(pf.status, 'active') = 'active'" + expiry_filter
                ), {"customer_id": customer_id, "as_of": as_of}).mappings().all()
            return {row["profile_key"]: {
                "value": _decode_json(row["current_value"]),
                "source_session_id": row.get("source_session_id"),
                "source_event_id": row.get("source_turn_id"),
                "source_kind": row.get("source_kind"),
                "confidence": None,
                "updated_at": row.get("recorded_at") or row.get("updated_at"),
            } for row in rows}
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
        if self._optional_columns("episodes"):
            with self.engine.connect() as connection:
                row = connection.execute(text(
                    "SELECT e.episode_id, e.session_id, e.customer_id, e.summary_masked, "
                    "e.useful_context, e.generated_at, s.ended_at, s.channel "
                    "FROM episodes e LEFT JOIN conversation_sessions s USING (session_id) "
                    "WHERE e.session_id = :session_id"
                ), {"session_id": session_id}).mappings().first()
            if row is None:
                return None
            return {**(_decode_json(row["useful_context"]) or {}),
                    "episode_id": row["episode_id"], "session_id": row["session_id"],
                    "customer_id": row["customer_id"], "summary": row["summary_masked"],
                    "generated_at": row["generated_at"], "ended_at": row["ended_at"],
                    "channel": row["channel"]}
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
    ) -> List[str]:
        """UPSERT current profile facts and return the new version ids."""
        is_sqlite = self.engine.dialect.name == "sqlite"
        columns = _table_columns(self.engine, "profile_facts")
        version_columns = self._optional_columns("profile_fact_versions")
        has_turn_table = bool(self._optional_columns("turns"))
        with self.engine.begin() as connection:
            session_owner = connection.execute(
                text(
                    "SELECT customer_id FROM conversation_sessions "
                    "WHERE session_id = :session_id"
                ),
                {"session_id": session_id},
            ).mappings().first()
            if session_owner is None:
                raise SessionNotFoundError("Cannot save profile facts for a missing session.")
            if session_owner["customer_id"] != customer_id:
                raise SessionOwnershipError("Profile fact customer does not own the source session.")
            if "current_value" in columns:
                from vectoriis.common.identifiers import next_profile_fact_id
                if not version_columns:
                    raise RuntimeError("profile_fact_versions table is required by the current schema.")
                version_ids: List[str] = []
                for fact in facts:
                    key = fact["key"]
                    if self.engine.dialect.name == "postgresql":
                        connection.execute(text(
                            "SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || ':' || :fact_key, 0))"
                        ), {"fact_key": f"profile:{customer_id}:{key}"})
                    value_json = _dumps_json(None if fact.get("op") == "delete" else fact["value"])
                    existing = connection.execute(text(
                        "SELECT fact_id, current_value, status FROM profile_facts "
                        "WHERE customer_id = :customer_id AND profile_key = :profile_key"
                    ), {"customer_id": customer_id, "profile_key": key}).mappings().first()
                    fact_id = existing["fact_id"] if existing else None
                    # Lưu lại cùng giá trị đang active không tạo version mới (timeline không báo đổi ý giả).
                    unchanged = bool(
                        existing
                        and fact.get("op") != "delete"
                        and existing["status"] in (None, "active")
                        and _decode_json(existing["current_value"]) == fact["value"]
                    )
                    if fact_id is None:
                        fact_id = (next_profile_fact_id(self.engine, connection)
                                   if not is_sqlite else
                                   _next_text_id(connection, "profile_facts", "fact_id", "PF", 6))
                        value_sql = "CAST(:value AS JSONB)" if not is_sqlite else ":value"
                        connection.execute(text(
                            "INSERT INTO profile_facts (fact_id, customer_id, profile_key, current_value, status, updated_at) "
                            f"VALUES (:fact_id, :customer_id, :profile_key, {value_sql}, 'active', :updated_at)"
                        ), {"fact_id": fact_id, "customer_id": customer_id,
                            "profile_key": key, "value": value_json, "updated_at": updated_at})
                    else:
                        value_sql = "CAST(:value AS JSONB)" if not is_sqlite else ":value"
                        connection.execute(text(
                            "UPDATE profile_facts SET current_value = " + value_sql +
                            ", status = 'active', updated_at = :updated_at WHERE fact_id = :fact_id"
                        ), {"value": value_json, "updated_at": updated_at, "fact_id": fact_id})
                    if fact.get("op") == "delete":
                        connection.execute(text("UPDATE profile_facts SET status='deleted' WHERE fact_id=:id"), {"id": fact_id})
                    if "valid_until" in columns and fact.get("valid_until"):
                        connection.execute(text("UPDATE profile_facts SET valid_until=:expiry WHERE fact_id=:id"), {"expiry": fact["valid_until"], "id": fact_id})
                    if unchanged:
                        continue
                    source_turn_id = fact.get("source_event_id", source_event_id)
                    if source_turn_id and has_turn_table:
                        source_turn = connection.execute(text(
                            "SELECT customer_id FROM turns WHERE turn_id = :turn_id AND session_id = :session_id"
                        ), {"turn_id": source_turn_id, "session_id": session_id}).mappings().first()
                        if source_turn is None or source_turn.get("customer_id") not in (None, customer_id):
                            raise RuntimeError("Profile fact source turn does not belong to the session/customer.")
                    prior_versions = connection.execute(text(
                        "SELECT version_id FROM profile_fact_versions WHERE fact_id = :fact_id"
                    ), {"fact_id": fact_id}).scalars().all()
                    version_numbers = [int(match.group(1)) for value in prior_versions
                                       if (match := re.search(r"-V(\d+)$", str(value)))]
                    version_id = f"{fact_id}-V{max(version_numbers, default=0) + 1:03d}"
                    version_value_sql = "CAST(:value AS JSONB)" if not is_sqlite else ":value"
                    recorded_sql = "CAST(:recorded_at AS TIMESTAMPTZ)" if not is_sqlite else ":recorded_at"
                    connection.execute(text(
                        "INSERT INTO profile_fact_versions (version_id, fact_id, source_turn_id, value, source_kind, accepted, recorded_at) "
                        f"VALUES (:version_id, :fact_id, :source_turn_id, {version_value_sql}, :source_kind, TRUE, {recorded_sql})"
                    ), {"version_id": version_id, "fact_id": fact_id,
                        "source_turn_id": source_turn_id, "value": value_json,
                        "source_kind": fact.get("source_kind") or source_kind,
                        "recorded_at": updated_at})
                    version_ids.append(version_id)
                return version_ids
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
        return []

    def get_profile_fact_history(
        self, customer_id: str, profile_key: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Read accepted and rejected versions retained by the target schema."""
        if self._optional_columns("profile_fact_versions"):
            params: Dict[str, Any] = {"customer_id": customer_id}
            key_filter = ""
            if profile_key:
                key_filter = " AND pf.profile_key = :profile_key"
                params["profile_key"] = profile_key
            with self.engine.connect() as connection:
                rows = connection.execute(text(
                    "SELECT pf.profile_key, v.version_id, v.value, v.source_kind, v.accepted, "
                    "v.source_turn_id, v.recorded_at "
                    "FROM profile_fact_versions v JOIN profile_facts pf ON pf.fact_id = v.fact_id "
                    "WHERE pf.customer_id = :customer_id" + key_filter +
                    " ORDER BY v.recorded_at, v.version_id"
                ), params).mappings().all()
            history, current = [], {}
            for row in rows:
                key, value, accepted = row["profile_key"], _decode_json(row["value"]), bool(row["accepted"])
                # Both versions stay; the newer one is flagged so it can be confirmed with the customer.
                history.append({**dict(row), "accepted": accepted, "value": value,
                                "source_turn_id": str(row["source_turn_id"]) if row["source_turn_id"] else None,
                                "previous_value": current.get(key),
                                "conflict": accepted and _conflicts(current.get(key), value)})
                if accepted:
                    current[key] = value
            return history
        raise RuntimeError(
            "profile_fact_versions is not available in the simplified schema; "
            "current profile values are in profile_facts."
        )

    def committed_facts_for_session(self, session_id: str) -> List[Dict[str, Any]]:
        with self.engine.connect() as connection:
            rows = connection.execute(text(
                "SELECT pf.profile_key, pf.customer_id, v.value, v.fact_id, v.version_id, t.turn_number "
                "FROM profile_fact_versions v JOIN profile_facts pf ON pf.fact_id=v.fact_id "
                "JOIN turns t ON t.turn_id=v.source_turn_id WHERE t.session_id=:session_id AND v.accepted=TRUE "
                "ORDER BY t.turn_number, v.version_id"
            ), {"session_id": session_id}).mappings().all()
        return [{"key": row["profile_key"], "value": _decode_json(row["value"]),
                 "customer_id": row["customer_id"], "turn": row["turn_number"],
                 "op": "delete" if _decode_json(row["value"]) is None else "set" if str(row["version_id"]).endswith("-V001") else "supersede"}
                for row in rows]

    def apply_due_privacy_deletions(self, on: str) -> int:
        """Anonymize customers whose recorded deletion deadline has passed. A fresh request stays pending."""
        columns = self._optional_columns("profile_facts")
        if "profile_key" not in columns or "current_value" not in columns:
            return 0
        moment = _shop_time(on)
        applied = 0
        with self.engine.begin() as connection:
            rows = connection.execute(text(
                "SELECT fact_id, customer_id, current_value FROM profile_facts "
                "WHERE profile_key = 'privacy_deletion' AND status = 'active'"
            )).mappings().all()
            for row in rows:
                value = _decode_json(row["current_value"]) or {}
                if not isinstance(value, dict) or value.get("status") != "pending" or not value.get("deadline"):
                    continue
                if _shop_time(str(value["deadline"])) > moment:
                    continue
                self._anonymize_deleted_customer(connection, str(row["customer_id"]))
                completed = {**value, "status": "completed"}
                value_sql = ":value" if connection.dialect.name == "sqlite" else "CAST(:value AS JSONB)"
                connection.execute(text(
                    f"UPDATE profile_facts SET current_value = {value_sql}, status = 'deleted', updated_at = :updated_at "
                    "WHERE fact_id = :fact_id"
                ), {"value": _dumps_json(completed), "updated_at": datetime.now(timezone.utc).isoformat(), "fact_id": row["fact_id"]})
                connection.execute(text(
                    "UPDATE profile_facts SET status = 'deleted' WHERE customer_id = :customer_id AND fact_id <> :fact_id"
                ), {"customer_id": row["customer_id"], "fact_id": row["fact_id"]})
                applied += 1
        return applied

    def _anonymize_deleted_customer(self, connection, customer_id: str) -> None:
        def columns_of(table: str) -> set[str]:
            if connection.dialect.name == "sqlite":
                rows = connection.execute(text(f"PRAGMA table_info({table})")).fetchall()
                return {row[1] for row in rows}
            try:
                return _table_columns(connection, table)
            except Exception:
                return set()

        try:
            customer_columns = columns_of("customers")
        except Exception:
            customer_columns = set()
        assignments = [
            f"{name} = NULL" for name in ("phone", "name", "honorific", "zalo_id", "fb_id", "address_line")
            if name in customer_columns
        ]
        if "status" in customer_columns:
            assignments.append("status = 'deleted'")
        if assignments:
            connection.execute(text(
                f"UPDATE customers SET {', '.join(assignments)} WHERE customer_id = :customer_id"
            ), {"customer_id": customer_id})
        for table in ("episodes", "episodic_memory"):
            try:
                episode_columns = columns_of(table)
            except Exception:
                continue
            if "customer_id" in episode_columns:
                connection.execute(text(f"DELETE FROM {table} WHERE customer_id = :customer_id"), {"customer_id": customer_id})
        try:
            order_columns = columns_of("orders")
        except Exception:
            order_columns = set()
        if "phone" in order_columns and "customer_id" in order_columns:
            connection.execute(text(
                "UPDATE orders SET phone = NULL WHERE customer_id = :customer_id"
            ), {"customer_id": customer_id})

    def close(self) -> None:
        self.engine.dispose()


def _system_event_summary(tool_name: str, result: Dict[str, Any]) -> str:
    if not isinstance(result, dict):
        return tool_name
    if tool_name == "order.create":
        return f"Tạo đơn {result.get('order_id') or ''}".strip()
    if tool_name == "schedule.callback":
        when = result.get("scheduled_at") or result.get("callback_at") or ""
        return f"Hẹn gọi lại {when}".strip()
    return f"Chuyển máy {result.get('ticket_id') or ''}".strip()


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
