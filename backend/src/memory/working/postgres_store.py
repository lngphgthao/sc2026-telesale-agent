"""SQLAlchemy persistence for turns, episodes, and profile facts (target schema).

Bảng dùng: ``conversation_sessions``, ``turns``, ``tool_calls``, ``episodes``,
``profile_facts``, ``profile_fact_versions``. DDL thuộc ``supabase/migrations``;
runtime không tạo bảng.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import os
from threading import RLock
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import MetaData, create_engine, text
from sqlalchemy.engine import Connection, Engine, make_url

from src.memory.ids import next_session_id
from src.memory.pii import mask_text, mask_value

DEFAULT_CALL_DATE = "2026-10-15"
_TURN_NAMESPACE = uuid.UUID("5d4a8f0e-6f2b-4c8e-9a51-0c2d7e1b9f3a")
_TOOL_ERROR_STATUSES = {"error", "system_error", "invalid_input"}

MEMORY_EVENT_KINDS = {
    "order.create": "order_created",
    "schedule.callback": "callback_scheduled",
    "handoff.transfer": "handoff_created",
}


class SessionNotFoundError(LookupError, RuntimeError):
    """Phiên hội thoại không tồn tại (vẫn là RuntimeError như các lỗi cũ)."""


class SessionOwnershipError(RuntimeError):
    """Phiên đã gắn với một khách hàng khác."""


class SessionEndedError(RuntimeError):
    """Phiên đã kết thúc, không nhận thêm lượt."""


def _json_default(obj: Any) -> Any:
    if isinstance(obj, uuid.UUID):
        return str(obj)
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if hasattr(obj, "model_dump") and callable(obj.model_dump):
        return obj.model_dump()
    return str(obj)


def _dumps_json(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), default=_json_default
    )


def _decode_json(value: Any) -> Any:
    if isinstance(value, str):
        return json.loads(value)
    return value


def iso(value: Any) -> Optional[str]:
    """Chuẩn hóa timestamp từ PostgreSQL (datetime) hoặc SQLite (text)."""
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _bounded_limit(limit: int, default: int = 10) -> int:
    return max(1, min(int(limit or default), 1000))


def turn_uuid(session_id: str, turn_id: str) -> str:
    """``turns.turn_id`` là UUID; mã lượt không phải UUID được ánh xạ ổn định."""
    try:
        return str(uuid.UUID(str(turn_id)))
    except ValueError:
        return str(uuid.uuid5(_TURN_NAMESPACE, f"{session_id}:{turn_id}"))


def _message_text(messages: Iterable[Any], message_type: str) -> Optional[str]:
    """Nội dung của message cuối cùng theo loại trong ``messages_to_dict``."""
    for message in reversed(list(messages or [])):
        if not isinstance(message, dict) or message.get("type") != message_type:
            continue
        content = (message.get("data") or {}).get("content")
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            joined = " ".join(
                str(part.get("text"))
                for part in content
                if isinstance(part, dict) and part.get("text")
            )
            if joined.strip():
                return joined
    return None


def _tool_call_status(result: Any) -> str:
    if isinstance(result, dict) and (
        result.get("error") or result.get("status") in _TOOL_ERROR_STATUSES
    ):
        return "error"
    return "success"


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


def _lock_session(connection: Connection, session_id: str) -> None:
    if connection.dialect.name == "postgresql":
        connection.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:session_id, 0))"),
            {"session_id": session_id},
        )


def _episode_from_row(row: Any) -> Dict[str, Any]:
    context = _decode_json(row.get("useful_context")) or {}
    episode = dict(context) if isinstance(context, dict) else {}
    episode.update(
        {
            "session_id": row["session_id"],
            "customer_id": row["customer_id"],
            "summary": row.get("summary_masked") or episode.get("summary") or "",
            "ended_at": row.get("ended_at") or row.get("generated_at"),
            "generated_at": row.get("generated_at"),
            "outcome": row.get("outcome") or episode.get("outcome") or "khac",
            "channel": row.get("channel") or episode.get("channel"),
        }
    )
    return episode


_EPISODE_SELECT = """
    SELECT e.episode_id, e.session_id, e.customer_id, e.summary_masked,
           e.useful_context, e.generated_at, s.outcome, s.channel, s.ended_at
    FROM episodes e
    LEFT JOIN conversation_sessions s ON s.session_id = e.session_id
"""


class PostgresMemoryStore:
    """Persist graph state and customer profile facts in the target schema."""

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

    # -- sessions ---------------------------------------------------------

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
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO conversation_sessions (
                        session_id, customer_id, channel, call_date, status
                    ) VALUES (
                        :session_id, :customer_id, :channel, :call_date, 'active'
                    )
                    ON CONFLICT(session_id) DO UPDATE SET
                        customer_id = COALESCE(
                            conversation_sessions.customer_id,
                            excluded.customer_id
                        )
                    """
                ),
                {
                    "session_id": session_id,
                    "customer_id": customer_id,
                    "channel": channel or "web_chat",
                    "call_date": call_date,
                },
            )
            stored_customer_id = connection.execute(
                text(
                    "SELECT customer_id FROM conversation_sessions "
                    "WHERE session_id = :session_id"
                ),
                {"session_id": session_id},
            ).scalar_one()
        if (
            customer_id is not None
            and stored_customer_id is not None
            and customer_id != stored_customer_id
        ):
            raise SessionOwnershipError(
                "Session is already associated with a different customer."
            )
        return stored_customer_id

    def create_session(
        self, channel: str = "web_chat", call_date: str = DEFAULT_CALL_DATE
    ) -> str:
        """Allocate and insert a fresh session in one transaction."""
        with self.engine.begin() as connection:
            session_id = next_session_id(self.engine, connection)
            connection.execute(
                text(
                    "INSERT INTO conversation_sessions "
                    "(session_id, customer_id, channel, call_date, status) "
                    "VALUES (:session_id, NULL, :channel, :call_date, 'active')"
                ),
                {
                    "session_id": session_id,
                    "channel": channel or "web_chat",
                    "call_date": call_date,
                },
            )
        return session_id

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT session_id, customer_id, channel, call_date, status,
                           outcome, call_brief_json, started_at, ended_at
                    FROM conversation_sessions WHERE session_id = :session_id
                    """
                ),
                {"session_id": session_id},
            ).mappings().first()
        if row is None:
            return None
        session = dict(row)
        session["call_brief_json"] = _decode_json(row["call_brief_json"])
        return session

    def get_session_customer_id(self, session_id: str) -> Optional[str]:
        session = self.get_session(session_id)
        return session["customer_id"] if session else None

    def update_session_customer_id(self, session_id: str, customer_id: str) -> None:
        """Gắn khách đã nhận diện cho phiên và backfill identity trong các lượt."""
        with self.engine.begin() as connection:
            _lock_session(connection, session_id)
            rows = connection.execute(
                text("SELECT turn_id, trace_json FROM turns WHERE session_id = :sid"),
                {"sid": session_id},
            ).mappings().all()
            traces = [(row["turn_id"], _decode_json(row["trace_json"]) or {}) for row in rows]
            if any(
                trace.get("customer_id") not in (None, customer_id)
                for _, trace in traces
            ):
                raise SessionOwnershipError(
                    "Session contains a turn assigned to a different customer."
                )
            result = connection.execute(
                text(
                    """
                    UPDATE conversation_sessions SET customer_id = :customer_id
                    WHERE session_id = :session_id
                      AND (customer_id IS NULL OR customer_id = :customer_id)
                    """
                ),
                {"customer_id": customer_id, "session_id": session_id},
            )
            if result.rowcount == 0:
                owner = connection.execute(
                    text(
                        "SELECT customer_id FROM conversation_sessions "
                        "WHERE session_id = :sid"
                    ),
                    {"sid": session_id},
                ).first()
                if owner is None:
                    raise SessionNotFoundError("Cannot assign a customer to a missing session.")
                raise SessionOwnershipError(
                    "Session is already associated with a different customer."
                )
            for row_turn_id, trace in traces:
                trace["customer_id"] = customer_id
                trace.setdefault("identity", {})["customer_id"] = customer_id
                connection.execute(
                    text("UPDATE turns SET trace_json = :trace WHERE turn_id = :turn_id"),
                    {"trace": _dumps_json(trace), "turn_id": str(row_turn_id)},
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
            _lock_session(connection, session_id)
            row = connection.execute(
                text(
                    "SELECT customer_id, call_brief_json FROM conversation_sessions "
                    "WHERE session_id = :session_id"
                ),
                {"session_id": session_id},
            ).mappings().first()
            if row is None:
                revision = 1
                connection.execute(
                    text(
                        "INSERT INTO conversation_sessions "
                        "(session_id, customer_id, call_date, status, call_brief_json) "
                        "VALUES (:sid, :cid, :call_date, 'active', :brief)"
                    ),
                    {
                        "sid": session_id,
                        "cid": customer_id,
                        "call_date": DEFAULT_CALL_DATE,
                        "brief": _dumps_json(
                            {**call_brief, "call_brief_revision": revision,
                             "call_brief_updated_at": timestamp}
                        ),
                    },
                )
                return revision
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
                    """
                    UPDATE conversation_sessions
                    SET call_brief_json = :brief,
                        customer_id = COALESCE(customer_id, :cid)
                    WHERE session_id = :sid
                    """
                ),
                {
                    "sid": session_id,
                    "cid": customer_id,
                    "brief": _dumps_json(
                        {**call_brief, "call_brief_revision": revision,
                         "call_brief_updated_at": timestamp}
                    ),
                },
            )
            return revision

    # -- turns --------------------------------------------------------------

    def append_turn(
        self,
        *,
        session_id: str,
        turn_id: str,
        customer_id: Optional[str],
        created_at: str,
        payload: Dict[str, Any],
        channel: str = "web_chat",
        event_id: Optional[str] = None,
    ) -> int:
        """Insert or idempotently update one turn and return its turn number.

        ``trace_json`` giữ payload working memory để dựng lại lịch sử phiên; các
        cột ``*_masked`` và ``tool_calls`` đã che PII để đọc qua API. Khóa của
        lượt suy ra từ ``turn_id``; ``event_id`` chỉ còn để tương thích chữ ký
        mà ``persist_turn_node`` đang gọi.
        """
        self.ensure_session(
            session_id=session_id, customer_id=customer_id, channel=channel
        )
        row_id = turn_uuid(session_id, turn_id)
        messages = payload.get("messages") or []
        with self.engine.begin() as connection:
            _lock_session(connection, session_id)
            existing = connection.execute(
                text(
                    "SELECT turn_number, trace_json FROM turns "
                    "WHERE turn_id = :turn_id AND session_id = :session_id"
                ),
                {"turn_id": row_id, "session_id": session_id},
            ).mappings().first()
            previous = _decode_json(existing["trace_json"]) if existing else {}
            effective_customer = customer_id or (previous or {}).get("customer_id")
            trace = {
                **payload,
                "client_turn_id": turn_id,
                "customer_id": effective_customer,
            }
            if effective_customer:
                trace.setdefault("identity", {}).setdefault("customer_id", effective_customer)
            values = {
                "turn_id": row_id,
                "session_id": session_id,
                "input_masked": mask_text(_message_text(messages, "human")),
                "normalized_input_masked": None,
                "assistant_output_masked": mask_text(_message_text(messages, "ai")),
                "trace_json": _dumps_json(trace),
                "created_at": created_at,
            }
            if existing:
                turn_number = int(existing["turn_number"])
                connection.execute(
                    text(
                        """
                        UPDATE turns SET input_masked = :input_masked,
                            normalized_input_masked = :normalized_input_masked,
                            assistant_output_masked = :assistant_output_masked,
                            trace_json = :trace_json
                        WHERE turn_id = :turn_id AND session_id = :session_id
                        """
                    ),
                    values,
                )
            else:
                latest = connection.execute(
                    text("SELECT MAX(turn_number) FROM turns WHERE session_id = :sid"),
                    {"sid": session_id},
                ).scalar()
                turn_number = int(latest or 0) + 1
                connection.execute(
                    text(
                        """
                        INSERT INTO turns (
                            turn_id, session_id, turn_number, input_masked,
                            normalized_input_masked, assistant_output_masked,
                            trace_json, created_at
                        ) VALUES (
                            :turn_id, :session_id, :turn_number, :input_masked,
                            :normalized_input_masked, :assistant_output_masked,
                            :trace_json, :created_at
                        )
                        """
                    ),
                    {**values, "turn_number": turn_number},
                )
            self._replace_tool_calls(connection, row_id, payload, created_at)
            return turn_number

    def _replace_tool_calls(
        self,
        connection: Connection,
        row_id: str,
        payload: Dict[str, Any],
        created_at: str,
    ) -> None:
        connection.execute(
            text("DELETE FROM tool_calls WHERE turn_id = :turn_id"), {"turn_id": row_id}
        )
        results = {
            item.get("tool_call_id"): item.get("result")
            for item in payload.get("tool_results") or []
            if isinstance(item, dict)
        }
        for call in payload.get("tool_calls") or []:
            if not isinstance(call, dict) or not call.get("name"):
                continue
            call_id = call.get("id")
            result = results.get(call_id)
            connection.execute(
                text(
                    """
                    INSERT INTO tool_calls (
                        tool_call_id, turn_id, tool_name, arguments_masked,
                        result_masked, status, duration_ms, created_at
                    ) VALUES (
                        :tool_call_id, :turn_id, :tool_name, :arguments_masked,
                        :result_masked, :status, :duration_ms, :created_at
                    )
                    """
                ),
                {
                    "tool_call_id": str(uuid.uuid4()),
                    "turn_id": row_id,
                    "tool_name": call["name"],
                    "arguments_masked": _dumps_json(mask_value(call.get("args") or {})),
                    "result_masked": _dumps_json(mask_value(result)),
                    "status": "pending" if call_id not in results else _tool_call_status(result),
                    "duration_ms": None,
                    "created_at": created_at,
                },
            )

    def update_turn_latency(
        self,
        session_id: str,
        turn_id: str,
        *,
        ttft_ms: int,
        total_ms: int,
        input_mode: Optional[str] = None,
    ) -> None:
        """Ghi latency đo ở ranh giới API (và ``input_mode`` vào trace) sau khi lượt xong."""
        row_id = turn_uuid(session_id, turn_id)
        with self.engine.begin() as connection:
            trace = connection.execute(
                text("SELECT trace_json FROM turns WHERE turn_id = :turn_id AND session_id = :sid"),
                {"turn_id": row_id, "sid": session_id},
            ).scalar()
            if trace is None:
                return
            trace = _decode_json(trace) or {}
            if input_mode:
                trace["input_mode"] = input_mode
            connection.execute(
                text(
                    "UPDATE turns SET ttft_ms = :ttft_ms, total_latency_ms = :total_ms, "
                    "trace_json = :trace WHERE turn_id = :turn_id AND session_id = :session_id"
                ),
                {
                    "ttft_ms": max(0, int(ttft_ms)),
                    "total_ms": max(0, int(total_ms)),
                    "trace": _dumps_json(trace),
                    "turn_id": row_id,
                    "session_id": session_id,
                },
            )

    def get_turn(self, session_id: str, turn_id: str) -> Optional[Dict[str, Any]]:
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT turn_id, session_id, turn_number, input_masked,
                           assistant_output_masked, trace_json, ttft_ms,
                           total_latency_ms, created_at
                    FROM turns WHERE turn_id = :turn_id AND session_id = :session_id
                    """
                ),
                {"turn_id": turn_uuid(session_id, turn_id), "session_id": session_id},
            ).mappings().first()
        if row is None:
            return None
        turn = dict(row)
        turn["trace_json"] = _decode_json(row["trace_json"]) or {}
        return turn

    def list_turns(
        self, session_id: str, *, limit: int = 20, after_turn_number: int = 0
    ) -> List[Dict[str, Any]]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT turn_id, turn_number, input_masked,
                           assistant_output_masked, trace_json, ttft_ms,
                           total_latency_ms, created_at
                    FROM turns
                    WHERE session_id = :session_id AND turn_number > :after
                    ORDER BY turn_number LIMIT :limit
                    """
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

    def get_session_events(
        self,
        session_id: str,
        customer_id: Optional[str] = None,
        limit: int = 20,
        unassigned_only: bool = False,
    ) -> List[Dict[str, Any]]:
        """Read a bounded tail of turns as working-memory events.

        When a customer is known, unassigned turns from before identity
        resolution remain visible, but turns assigned to another customer do
        not.
        """
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT turn_id, session_id, turn_number, created_at, trace_json
                    FROM turns WHERE session_id = :session_id
                    ORDER BY turn_number DESC LIMIT :limit
                    """
                ),
                {"session_id": session_id, "limit": _bounded_limit(limit, default=20)},
            ).mappings().all()
        events = []
        for row in reversed(rows):
            trace = _decode_json(row["trace_json"]) or {}
            owner = trace.get("customer_id")
            if customer_id and owner not in (None, customer_id):
                continue
            if not customer_id and unassigned_only and owner is not None:
                continue
            events.append(
                {
                    "event_id": str(row["turn_id"]),
                    "session_id": row["session_id"],
                    "turn_id": trace.get("client_turn_id") or str(row["turn_id"]),
                    "turn_number": row["turn_number"],
                    "customer_id": owner,
                    "created_at": row["created_at"],
                    "payload": trace,
                }
            )
        return events

    # -- episodes -----------------------------------------------------------

    def save_episode(
        self,
        *,
        session_id: str,
        customer_id: Optional[str],
        ended_at: str,
        payload: Dict[str, Any],
    ) -> None:
        """Upsert the session summary and end the session in one transaction."""
        context = {key: value for key, value in payload.items() if key != "summary"}
        with self.engine.begin() as connection:
            owner = connection.execute(
                text(
                    "SELECT customer_id FROM conversation_sessions "
                    "WHERE session_id = :sid"
                ),
                {"sid": session_id},
            ).mappings().first()
            if owner is None:
                raise SessionNotFoundError("Cannot finalize a missing conversation session.")
            owner_id = owner["customer_id"]
            if owner_id and customer_id and owner_id != customer_id:
                raise SessionOwnershipError(
                    "Cannot finalize a session for a different customer."
                )
            effective_customer = customer_id or owner_id
            connection.execute(
                text(
                    """
                    INSERT INTO episodes (
                        episode_id, session_id, customer_id, summary_masked,
                        useful_context, generated_at
                    ) VALUES (
                        :episode_id, :session_id, :customer_id, :summary,
                        :context, :generated_at
                    )
                    ON CONFLICT(session_id) DO UPDATE SET
                        customer_id = excluded.customer_id,
                        summary_masked = excluded.summary_masked,
                        useful_context = excluded.useful_context,
                        generated_at = excluded.generated_at
                    """
                ),
                {
                    "episode_id": str(uuid.uuid4()),
                    "session_id": session_id,
                    "customer_id": effective_customer,
                    "summary": mask_text(str(payload.get("summary") or "Session completed.")),
                    "context": _dumps_json(mask_value(context)),
                    "generated_at": ended_at,
                },
            )
            connection.execute(
                text(
                    """
                    UPDATE conversation_sessions
                    SET status = 'ended',
                        ended_at = COALESCE(ended_at, :ended_at),
                        outcome = :outcome,
                        customer_id = COALESCE(customer_id, :customer_id)
                    WHERE session_id = :session_id
                    """
                ),
                {
                    "ended_at": ended_at,
                    "outcome": payload.get("outcome"),
                    "customer_id": effective_customer,
                    "session_id": session_id,
                },
            )

    def finalize_empty_session(
        self,
        *,
        session_id: str,
        customer_id: Optional[str],
        ended_at: str,
    ) -> None:
        """Finalize a session with no turns without creating an empty episode."""
        with self.engine.begin() as connection:
            result = connection.execute(
                text(
                    """
                    UPDATE conversation_sessions
                    SET status = 'ended',
                        ended_at = COALESCE(ended_at, :ended_at),
                        customer_id = COALESCE(customer_id, :customer_id)
                    WHERE session_id = :session_id
                      AND (:customer_id IS NULL OR customer_id IS NULL
                           OR customer_id = :customer_id)
                    """
                ),
                {"ended_at": ended_at, "session_id": session_id, "customer_id": customer_id},
            )
            if result.rowcount == 0:
                raise RuntimeError(
                    "Empty session could not be finalized: it is missing or belongs "
                    "to a different customer."
                )

    def get_recent_episodes(self, customer_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    _EPISODE_SELECT
                    + " WHERE e.customer_id = :customer_id "
                    "ORDER BY e.generated_at DESC LIMIT :limit"
                ),
                {"customer_id": customer_id, "limit": _bounded_limit(limit)},
            ).mappings().all()
        return [_episode_from_row(row) for row in rows]

    def get_episode(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self.engine.connect() as connection:
            row = connection.execute(
                text(_EPISODE_SELECT + " WHERE e.session_id = :session_id"),
                {"session_id": session_id},
            ).mappings().first()
        return _episode_from_row(row) if row else None

    # -- profile facts --------------------------------------------------------

    def get_profile_facts_with_provenance(
        self, customer_id: str
    ) -> Dict[str, Dict[str, Any]]:
        """Return active profile facts with their latest accepted version."""
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT f.profile_key, f.current_value, f.status, f.valid_until,
                           f.updated_at, v.source_turn_id, v.source_kind,
                           v.recorded_at, t.session_id AS source_session_id
                    FROM profile_facts f
                    LEFT JOIN profile_fact_versions v
                        ON v.fact_id = f.fact_id AND v.accepted = :accepted
                    LEFT JOIN turns t ON t.turn_id = v.source_turn_id
                    WHERE f.customer_id = :customer_id
                      AND (f.status IS NULL OR f.status = 'active')
                    ORDER BY f.profile_key, v.recorded_at
                    """
                ),
                {"customer_id": customer_id, "accepted": True},
            ).mappings().all()
        facts: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            facts[row["profile_key"]] = {
                "value": _decode_json(row["current_value"]),
                "status": row["status"],
                "valid_until": row["valid_until"],
                "source_session_id": row["source_session_id"],
                "source_event_id": str(row["source_turn_id"]) if row["source_turn_id"] else None,
                "source_kind": row["source_kind"],
                "confidence": None,
                "updated_at": row["updated_at"],
            }
        return facts

    def get_profile_facts(self, customer_id: str) -> Dict[str, Any]:
        return {
            key: fact["value"]
            for key, fact in self.get_profile_facts_with_provenance(customer_id).items()
        }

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
        """Upsert current values and append an accepted version on each change."""
        with self.engine.begin() as connection:
            owner = connection.execute(
                text("SELECT customer_id FROM conversation_sessions WHERE session_id = :sid"),
                {"sid": session_id},
            ).mappings().first()
            if owner is None:
                raise SessionNotFoundError("Cannot save profile facts for a missing session.")
            if owner["customer_id"] != customer_id:
                raise SessionOwnershipError(
                    "Profile fact customer does not own the source session."
                )
            for fact in facts:
                key = fact["key"]
                value = fact["value"]
                source_turn = fact.get("source_event_id", source_event_id)
                if source_turn:
                    turn = connection.execute(
                        text(
                            "SELECT trace_json FROM turns "
                            "WHERE turn_id = :turn_id AND session_id = :sid"
                        ),
                        {"turn_id": str(source_turn), "sid": session_id},
                    ).mappings().first()
                    turn_owner = (_decode_json(turn["trace_json"]) or {}).get("customer_id") if turn else None
                    if turn is None or turn_owner not in (None, customer_id):
                        raise SessionOwnershipError(
                            "Profile fact turn does not belong to the source session/customer."
                        )
                existing = connection.execute(
                    text(
                        "SELECT fact_id, current_value, status FROM profile_facts "
                        "WHERE customer_id = :cid AND profile_key = :key"
                    ),
                    {"cid": customer_id, "key": key},
                ).mappings().first()
                value_json = _dumps_json(value)
                if existing is None:
                    fact_id = str(uuid.uuid4())
                    connection.execute(
                        text(
                            """
                            INSERT INTO profile_facts (
                                fact_id, customer_id, profile_key, current_value,
                                status, created_at, updated_at
                            ) VALUES (
                                :fact_id, :cid, :key, :value, 'active',
                                :updated_at, :updated_at
                            )
                            """
                        ),
                        {"fact_id": fact_id, "cid": customer_id, "key": key,
                         "value": value_json, "updated_at": updated_at},
                    )
                    changed = True
                else:
                    fact_id = str(existing["fact_id"])
                    changed = (
                        _decode_json(existing["current_value"]) != value
                        or existing["status"] not in (None, "active")
                    )
                    connection.execute(
                        text(
                            "UPDATE profile_facts SET current_value = :value, "
                            "status = 'active', updated_at = :updated_at "
                            "WHERE fact_id = :fact_id"
                        ),
                        {"value": value_json, "updated_at": updated_at, "fact_id": fact_id},
                    )
                if not changed:
                    continue
                connection.execute(
                    text(
                        """
                        INSERT INTO profile_fact_versions (
                            version_id, fact_id, source_turn_id, value,
                            source_kind, accepted, recorded_at
                        ) VALUES (
                            :version_id, :fact_id, :source_turn_id, :value,
                            :source_kind, :accepted, :recorded_at
                        )
                        """
                    ),
                    {
                        "version_id": str(uuid.uuid4()),
                        "fact_id": fact_id,
                        "source_turn_id": str(source_turn) if source_turn else None,
                        "value": value_json,
                        "source_kind": fact.get("source_kind") or source_kind,
                        "accepted": True,
                        "recorded_at": updated_at,
                    },
                )

    # -- memory timeline -------------------------------------------------------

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

    def close(self) -> None:
        self.engine.dispose()


def _system_event_summary(tool_name: str, result: Dict[str, Any]) -> str:
    if not isinstance(result, dict):
        return tool_name
    if tool_name == "order.create":
        return f"Tạo đơn {result.get('order_id') or ''}".strip()
    if tool_name == "schedule.callback":
        return f"Hẹn gọi lại {result.get('scheduled_at') or ''}".strip()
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
