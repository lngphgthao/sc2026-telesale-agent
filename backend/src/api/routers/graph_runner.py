"""Prepare API turns with persisted session context and invoke the graph."""

from __future__ import annotations

import ast
import json
import logging
import uuid
from typing import Any, Callable, Dict, List, Optional

from langchain_core.messages import HumanMessage, ToolMessage, messages_from_dict

from src.graph.builder import graph
from src.graph.trace import GraphTrace, new_run_id
from src.memory.working.postgres_store import (
    SessionEndedError,
    SessionNotFoundError,
    SessionOwnershipError,
    get_postgres_memory_store,
)

logger = logging.getLogger(__name__)

# Node trả lời trực tiếp cho khách (không qua output_guardrail).
_DIRECT_REPLY_NODES = {"request_identity", "handoff_to_human"}

CHANNEL_ALIASES = {
    "chat": "web_chat",
    "call": "hotline",
    "facebook": "chat_fanpage",
    "zalo": "zalo_oa",
}


def normalize_channel(channel: Optional[str]) -> str:
    normalized = CHANNEL_ALIASES.get(channel or "web_chat", channel or "web_chat")
    if normalized not in {"hotline", "chat_fanpage", "zalo_oa", "web_chat", "other"}:
        return "other"
    return normalized


def requested_customer(customer_id: Optional[str]) -> Optional[str]:
    return customer_id if customer_id and customer_id != "anonymous" else None


def check_session_open(store, session_id: Optional[str], customer_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """Từ chối lượt mới cho phiên đã kết thúc hoặc thuộc khách khác (trước khi stream)."""
    if not session_id:
        return None
    session = store.get_session(session_id)
    if session is None:
        return None
    if session.get("status") == "ended":
        raise SessionEndedError("Session has already ended.")
    owner = session.get("customer_id")
    wanted = requested_customer(customer_id)
    if owner and wanted and owner != wanted:
        raise SessionOwnershipError("Session is already associated with a different customer.")
    return session


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            str(part["text"]) for part in content if isinstance(part, dict) and "text" in part
        )
    return str(content or "")


def _last_ai_text(messages: List[Any]) -> Optional[str]:
    for message in reversed(messages or []):
        if getattr(message, "type", None) == "ai" and not getattr(message, "tool_calls", None):
            text = _content_text(getattr(message, "content", ""))
            if text.strip():
                return text
    return None


def _tool_message_status(message: ToolMessage) -> str:
    if getattr(message, "status", "success") == "error":
        return "error"
    content = message.content
    if isinstance(content, str):
        try:
            content = json.loads(content)
        except json.JSONDecodeError:
            try:
                content = ast.literal_eval(content)
            except (ValueError, SyntaxError):
                return "success"
    if isinstance(content, dict) and (
        content.get("error") or content.get("status") in {"error", "system_error", "invalid_input"}
    ):
        return "error"
    return "success"


def replay_turn(stored_turn: Dict[str, Any]) -> Dict[str, Any]:
    """Dựng lại phản hồi của lượt đã hoàn tất từ ``trace_json`` (không chạy lại graph)."""
    trace = stored_turn.get("trace_json") or {}
    status = trace.get("status") or {}
    state = {
        "messages": messages_from_dict(trace.get("messages") or []),
        "session_id": stored_turn.get("session_id"),
        "turn_id": trace.get("client_turn_id"),
        "turn_number": stored_turn.get("turn_number"),
        "is_handoff": status.get("is_handoff"),
        "handoff_reason": status.get("handoff_reason"),
        "input_valid": status.get("input_valid"),
        "call_brief": trace.get("call_brief"),
    }
    response = response_from_graph(state)
    response["latency"] = {
        "ttft_ms": stored_turn.get("ttft_ms"),
        "total_ms": stored_turn.get("total_latency_ms"),
    }
    return response


def stored_human_text(stored_turn: Dict[str, Any]) -> Optional[str]:
    messages = messages_from_dict((stored_turn.get("trace_json") or {}).get("messages") or [])
    for message in messages:
        if isinstance(message, HumanMessage):
            return _content_text(message.content)
    return None


def _restore_identity_from_events(events) -> Dict[str, Any]:
    """Restore guest identity + ask attempts across stateless API turns.

    Iterates events in order (oldest → newest) so later events override earlier
    ones for mutable fields (attempts, missing_fields, pending_need).
    Identity contact fields (phone, name, honorific) use first-seen semantics
    so a phone captured in Turn 1 is not lost in Turn 2.
    """
    restored: Dict[str, Any] = {}
    attempts = 0
    restored_customer_id: Optional[str] = None
    # missing_fields and pending_need: latest-event wins (most up-to-date state).
    missing: list = []
    pending_need: Optional[str] = None
    for event in events or []:
        payload = event.get("payload", {}) if isinstance(event, dict) else {}
        identity = payload.get("identity", {}) if isinstance(payload, dict) else {}
        if not isinstance(identity, dict):
            continue
        # Contact fields: first-seen wins (preserve a phone/name from Turn 1).
        for key in ("phone", "name", "honorific", "zalo_id", "fb_id"):
            value = identity.get(key)
            if value and key not in restored:
                restored[key] = value
        # Customer ID: first resolved wins.
        if identity.get("customer_id") and not restored_customer_id:
            restored_customer_id = identity["customer_id"]
        # Attempts: highest seen across all events.
        attempts = max(attempts, int(identity.get("identity_attempts") or 0))
        # Missing fields / pending_need: latest event overrides earlier ones.
        if identity.get("missing_identity_fields") is not None:
            missing = list(identity["missing_identity_fields"])
        if identity.get("pending_need"):
            pending_need = identity["pending_need"]
    return {
        "customer_info_patch": restored,
        "identity_attempts": attempts,
        "customer_id": restored_customer_id,
        "missing_identity_fields": missing,
        "pending_need": pending_need,
    }


def invoke_customer_turn(
    *,
    customer_id: Optional[str],
    session_id: Optional[str],
    turn_id: Optional[str],
    message: str,
    channel: str,
    customer_info: Optional[Dict[str, Any]] = None,
    session_ended: bool = False,
    on_call_brief: Optional[Callable[[Dict[str, Any]], None]] = None,
    on_session_ready: Optional[Callable[[str], None]] = None,
    on_reply_ready: Optional[Callable[[str], None]] = None,
    on_tool_result: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Chạy một lượt. ``on_reply_ready`` nhận câu trả lời ngay khi nó đã qua
    output_guardrail (hoặc do node hỏi danh tính/chuyển máy tạo ra), trước các
    node ghi bộ nhớ; ``on_tool_result`` nhận ``{name, status, duration_ms}``.
    """
    memory_store = get_postgres_memory_store()
    requested_customer_id = requested_customer(customer_id)
    normalized_channel = normalize_channel(channel)
    active_session_id = session_id or memory_store.create_session(normalized_channel)

    try:
        effective_customer_id = memory_store.ensure_session(
            session_id=active_session_id,
            customer_id=requested_customer_id,
            channel=normalized_channel,
        )
    except SessionOwnershipError:
        raise
    except Exception as error:
        logger.exception(
            "Could not ensure conversation session %s before graph execution.",
            active_session_id,
        )
        raise RuntimeError(
            "Could not create or confirm the conversation session."
        ) from error
    if on_session_ready:
        on_session_ready(active_session_id)

    events = memory_store.get_session_events(
        active_session_id,
        customer_id=effective_customer_id,
        unassigned_only=not effective_customer_id,
        limit=20,
    )
    history = []
    if not getattr(graph, "checkpointer_enabled", False):
        for event in events:
            serialized_messages = event.get("payload", {}).get("messages", [])
            if serialized_messages:
                history.extend(messages_from_dict(serialized_messages))

    _restored = _restore_identity_from_events(events)
    # Phiên mở bằng POST /api/sessions đã có Call Brief: lấy tên/xưng hô từ đó cho
    # lượt đầu, để graph không hỏi lại tên (ưu tiên thấp hơn dữ liệu từ các lượt).
    session_brief_patch: Dict[str, Any] = {}
    if not events and session_id:
        stored_session = memory_store.get_session(active_session_id) or {}
        stored_brief = stored_session.get("call_brief_json") or {}
        for source, target in (
            ("customer_phone", "phone"),
            ("customer_name", "name"),
            ("honorific", "honorific"),
        ):
            if stored_brief.get(source):
                session_brief_patch[target] = stored_brief[source]

    initial_state = {
        "messages": [*history, HumanMessage(content=message)],
        "customer_id": effective_customer_id or _restored.get("customer_id"),
        "customer_info": {
            **session_brief_patch,
            **_restored.get("customer_info_patch", {}),
            **(customer_info or {}),
            "channel": normalized_channel,
        },
        "identity_attempts": _restored.get("identity_attempts", 0),
        "missing_identity_fields": _restored.get("missing_identity_fields", []),
        "pending_need": _restored.get("pending_need"),
        "session_id": active_session_id,
        "turn_id": turn_id or str(uuid.uuid4()),
        "session_ended": session_ended,
    }
    if getattr(graph, "checkpointer_enabled", False):
        stream_config = {"configurable": {"thread_id": active_session_id}}
    else:
        stream_config = None

    run_id = new_run_id()
    from src.graph.tool_observer import set_run_context
    set_run_context(run_id=run_id, session_id=active_session_id, turn_id=turn_id or "")

    trace = GraphTrace(run_id=run_id, session_id=active_session_id, turn_id=turn_id)
    trace.run_start(
        mode="api_turn",
        channel=normalized_channel,
        checkpointer=bool(getattr(graph, "checkpointer_enabled", False)),
        thread=active_session_id,
    )
    final_state: Optional[Dict[str, Any]] = None

    last_emitted_brief = None
    reply_sent = False
    try:
        for mode, payload in graph.stream(
            initial_state,
            stream_config,
            stream_mode=["values", "debug"],
        ):
            if mode == "values":
                final_state = payload
                current_brief = payload.get("call_brief")
                if (
                    on_call_brief
                    and isinstance(current_brief, dict)
                    and current_brief != last_emitted_brief
                ):
                    on_call_brief(current_brief)
                    last_emitted_brief = current_brief
            elif mode == "debug":
                trace.debug_event(payload)
                if not isinstance(payload, dict) or payload.get("type") != "task_result":
                    continue
                task = payload.get("payload") or {}
                result = task.get("result") if isinstance(task.get("result"), dict) else {}
                name = task.get("name")
                if name == "tools" and on_tool_result:
                    for item in result.get("messages") or []:
                        if isinstance(item, ToolMessage):
                            on_tool_result({
                                "name": item.name,
                                "status": _tool_message_status(item),
                                "duration_ms": None,
                            })
                if reply_sent or not on_reply_ready or task.get("error"):
                    continue
                reply_text = None
                if name in _DIRECT_REPLY_NODES:
                    reply_text = _last_ai_text(result.get("messages") or [])
                elif name == "output_guardrail" and result.get("output_valid") is True:
                    # Câu trả lời là message cuối do plan_step ghi ở bước ngay trước đó.
                    reply_text = _last_ai_text(((final_state or {}).get("messages") or [])[-1:])
                if reply_text:
                    on_reply_ready(reply_text)
                    reply_sent = True
    except Exception as error:
        trace.run_failed(error)
        raise
    trace.run_end(status="success")
    if final_state is None:
        # Parity with the previous invoke() behaviour on an empty stream.
        final_state = initial_state
    return final_state


def finalize_session(
    *,
    session_id: str,
    customer_id: Optional[str] = None,
    customer_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Finalize a session without fake messages or extra LLM calls.

    Reads persisted working events, builds the episode + profile commit via
    ``persist_call_node`` and returns the real persistence status so the
    frontend only reports success after the backend confirms it.
    """
    from src.graph.nodes.persistence_nodes import persist_call_node

    active_session_id = (session_id or "").strip()
    if not active_session_id:
        raise ValueError("session_id is required to finalize a session.")

    store = get_postgres_memory_store()
    session = store.get_session(active_session_id)
    if session is None:
        raise SessionNotFoundError("Session not found.")
    stored_customer_id = session.get("customer_id")
    requested_customer_id = requested_customer(customer_id)
    if (
        requested_customer_id
        and stored_customer_id
        and requested_customer_id != stored_customer_id
    ):
        raise SessionOwnershipError("The session is associated with a different customer.")
    restored_customer_id = requested_customer_id or stored_customer_id
    if restored_customer_id and not stored_customer_id:
        store.update_session_customer_id(active_session_id, restored_customer_id)
        stored_customer_id = restored_customer_id
    events = store.get_session_events(
        active_session_id,
        customer_id=restored_customer_id,
        limit=1000,
        unassigned_only=not restored_customer_id,
    )
    if not restored_customer_id and events:
        for event in reversed(events):
            candidate = event.get("customer_id")
            if candidate:
                restored_customer_id = candidate
                break
        if restored_customer_id and not stored_customer_id:
            store.update_session_customer_id(active_session_id, restored_customer_id)
            stored_customer_id = restored_customer_id
            events = store.get_session_events(
                active_session_id,
                customer_id=restored_customer_id,
                limit=1000,
            )

    trace = GraphTrace(
        run_id=new_run_id(),
        session_id=active_session_id,
        turn_id=None,
    )
    trace.run_start(mode="finalize", thread=active_session_id)

    state: Dict[str, Any] = {
        "messages": [],
        "session_id": active_session_id,
        "customer_id": restored_customer_id,
        "customer_info": dict(customer_info or {}),
        "session_ended": True,
    }
    result = persist_call_node(state) or {}
    episode = store.get_episode(active_session_id)
    if result.get("already_finalized"):
        finalize_status = "already_finalized"
    elif result.get("empty_session"):
        finalize_status = "empty_session"
    elif result.get("finalized"):
        finalize_status = "finalized"
    else:
        finalize_status = "failed"
    trace.finalize(
        status=finalize_status,
        working_events=result.get("working_events"),
        episode=episode is not None,
        already_finalized=bool(result.get("already_finalized")),
        empty_session=bool(result.get("empty_session")),
        profile_facts_written=result.get("profile_facts_written"),
        warning=result.get("persistence_warning"),
    )
    profile_facts: Dict[str, Any] = {}
    if restored_customer_id:
        try:
            from src.memory.profile.profile_store import get_profile_store

            profile_facts = get_profile_store().get_profile_facts(restored_customer_id)
            trace._emit(f"[memory] profile_read facts={len(profile_facts)} (read-only)")
        except Exception as error:
            trace._emit(
                f"[memory] profile_read failed error={type(error).__name__}",
                logging.WARNING,
            )
            logger.warning(
                "profile read-back failed for session %s: %s",
                active_session_id,
                error,
                exc_info=True,
            )
    trace.run_end(status="finalized")
    return {
        "session_id": active_session_id,
        "customer_id": restored_customer_id,
        "status": finalize_status,
        "finalized": bool(result.get("finalized", False)),
        "already_finalized": bool(result.get("already_finalized", False)),
        "empty_session": bool(result.get("empty_session", False)),
        "working_events": int(result.get("working_events", len(events or []))),
        "episode": episode,
        "episode_outcome": result.get("episode_outcome")
        or (episode or {}).get("outcome"),
        "profile_facts_written": result.get("profile_facts_written", []),
        "profile_facts": profile_facts,
        "persistence_warning": result.get("persistence_warning"),
    }


def response_from_graph(result: Dict[str, Any]) -> Dict[str, Any]:
    messages = result.get("messages", [])
    final_ai_message = next(
        (
            message
            for message in reversed(messages)
            if getattr(message, "type", None) == "ai"
            and getattr(message, "content", None)
        ),
        None,
    )
    if final_ai_message is None:
        if result.get("input_valid") is False:
            return {
                "reply": "Dạ em chưa thể xử lý nội dung này. Em sẽ chuyển yêu cầu để nhân viên hỗ trợ ạ.",
                "session_id": result.get("session_id"),
                "turn_id": result.get("turn_id"),
                "turn_number": result.get("turn_number"),
                "is_handoff": bool(result.get("is_handoff", False)),
                "handoff_reason": result.get("handoff_reason"),
                "call_brief": _public_call_brief(result.get("call_brief")),
            }
        raise RuntimeError("Graph completed without a customer-facing AI response.")

    content = final_ai_message.content
    if isinstance(content, str):
        reply = content
    elif isinstance(content, list):
        reply = " ".join(
            str(part["text"])
            for part in content
            if isinstance(part, dict) and "text" in part
        )
    else:
        reply = str(content)
    if not reply.strip():
        raise RuntimeError("Graph returned an empty customer-facing response.")

    return {
        "reply": reply,
        "session_id": result.get("session_id"),
        "turn_id": result.get("turn_id"),
        "turn_number": result.get("turn_number"),
        "is_handoff": bool(result.get("is_handoff", False)),
        "handoff_reason": result.get("handoff_reason"),
        "call_brief": _public_call_brief(result.get("call_brief")),
    }


def _public_call_brief(call_brief: Any) -> Optional[Dict[str, Any]]:
    """Expose only the conversation summary needed by the chat UI."""
    if not isinstance(call_brief, dict):
        return None
    recent_sessions = []
    for session in call_brief.get("recent_sessions") or []:
        if not isinstance(session, dict):
            continue
        recent_sessions.append(
            {
                "date": str(session.get("date") or "")[:32],
                "summary": str(session.get("summary") or "")[:300],
                "outcome": str(session.get("outcome") or "")[:80],
            }
        )
    memory_sources = call_brief.get("memory_sources") or {}
    profile_sources = memory_sources.get("profile_facts", {})
    has_history = bool(
        recent_sessions
        or call_brief.get("current_session_history")
        or profile_sources
    )
    # Giá đã báo trước đây cố ý không đưa ra: giá luôn phải tra lại bằng tool.
    products_advised = [
        {
            "sku": str(item["sku"])[:64],
            "promo_code": item.get("promo_code"),
            "promo_still_active": item.get("promo_still_active"),
        }
        for item in (call_brief.get("products_advised") or [])[:5]
        if isinstance(item, dict) and item.get("sku")
    ]
    latency_ms = call_brief.get("latency_ms")
    return {
        "status": call_brief.get("memory_status", "empty"),
        "has_history": has_history,
        "is_returning": bool(call_brief.get("is_returning")),
        "customer_name": call_brief.get("customer_name"),
        "honorific": call_brief.get("honorific"),
        "current_need": str(call_brief.get("current_need") or "")[:500],
        "recent_sessions": recent_sessions[:3],
        "products_advised": products_advised,
        "stale_warnings": [
            str(item)[:200]
            for item in (call_brief.get("stale_warnings") or [])[:5]
            if isinstance(item, str)
        ],
        "latency_ms": int(latency_ms) if isinstance(latency_ms, (int, float)) else None,
        "open_blockers": [
            str(item)[:200]
            for item in (call_brief.get("open_blockers") or [])[:5]
            if isinstance(item, str)
        ],
        "open_questions": [
            str(item)[:200]
            for item in (call_brief.get("open_questions") or [])[:5]
            if isinstance(item, str)
        ],
        "suggested_next_action": str(
            call_brief.get("suggested_next_action") or ""
        )[:300],
    }
