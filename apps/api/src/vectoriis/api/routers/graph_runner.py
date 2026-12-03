"""Prepare API turns with persisted session context and invoke the graph."""

from __future__ import annotations

import os

import ast
import json
import logging
import time
from threading import Lock
from typing import Any, Callable, Dict, List, Optional

from langchain_core.messages import HumanMessage, ToolMessage, messages_from_dict

from vectoriis.agent.timing import current_timing, timed, timing_span
from vectoriis.agent.builder import chat_checkpoint_enabled, chat_graph, graph
from vectoriis.agent.trace import GraphTrace, new_run_id
from vectoriis.modules.memory.working.postgres_store import SessionEndedError, SessionNotFoundError, SessionOwnershipError, get_postgres_memory_store
from vectoriis.common.identifiers import is_valid_turn_id

CHANNEL_ALIASES = {
    "chat": "web_chat",
    "call": "hotline",
    "facebook": "chat_fanpage",
    "zalo": "zalo_oa",
}

logger = logging.getLogger(__name__)
_live_sessions: Dict[str, Dict[str, Any]] = {}
_live_lock = Lock()


def remember_live_session(session_id: str | None, state: Dict[str, Any] | None) -> None:
    """Keep the open call in this process when no checkpointer saves it."""
    if not session_id or not isinstance(state, dict) or not state.get("messages") or chat_checkpoint_enabled():
        return
    kept = dict(state)
    kept.pop("_execution_status", None)
    kept.pop("_eval_trace", None)
    kept.pop("_eval_evidence", None)
    kept["messages"] = list(state.get("messages") or [])
    with _live_lock:
        _live_sessions[session_id] = kept


def take_live_session(session_id: str | None) -> Dict[str, Any] | None:
    if not session_id:
        return None
    with _live_lock:
        item = _live_sessions.get(session_id)
    if not item:
        return None
    state = dict(item)
    state["messages"] = list(item.get("messages") or [])
    state["customer_info"] = dict(item.get("customer_info") or {})
    state["current_call_context"] = dict(item.get("current_call_context") or {})
    return state


def forget_live_session(session_id: str | None) -> None:
    """Bỏ live state (trong process và checkpoint) khi phiên bị đóng hoặc xóa."""
    if not session_id:
        return
    with _live_lock:
        _live_sessions.pop(session_id, None)
    if chat_checkpoint_enabled():
        try:
            graph.forget_thread(session_id)
        except Exception:
            logger.warning("Could not delete the checkpoint of session %s", session_id, exc_info=True)


def thread_config(config: Optional[Dict[str, Any]], session_id: str) -> Dict[str, Any]:
    """Run config with ``thread_id = session_id`` so the checkpointer keys the call by its session."""
    config = dict(config or {})
    config["configurable"] = {**(config.get("configurable") or {}), "thread_id": session_id}
    return config


def open_call_state(session_id: str | None) -> tuple[Dict[str, Any] | None, str]:
    """State of the call still open: ``(state, source)``, source ``checkpoint``, ``memory`` or ``events``.

    The checkpoint is the record when a checkpointer is installed: it survives a restart and is the
    same on every worker. ``events`` means the caller rebuilds history from the persisted turns."""
    if not session_id:
        return None, "events"
    if chat_checkpoint_enabled():
        try:
            snapshot = graph.get_state(thread_config(None, session_id))
            values = dict(getattr(snapshot, "values", None) or {})
        except Exception:
            logger.warning("Could not read the checkpoint of session %s", session_id, exc_info=True)
            values = {}
        if values.get("messages") and not values.get("session_ended"):
            values["messages"] = list(values["messages"])
            values["customer_info"] = dict(values.get("customer_info") or {})
            values["current_call_context"] = dict(values.get("current_call_context") or {})
            return values, "checkpoint"
        return None, "events"
    live = take_live_session(session_id)
    if live and live.get("messages"):
        return live, "memory"
    return None, "events"


def normalize_channel(channel: Optional[str]) -> str:
    normalized = CHANNEL_ALIASES.get(channel or "web_chat", channel or "web_chat")
    if normalized not in {"hotline", "chat_fanpage", "zalo_oa", "web_chat", "telegram", "other"}:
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
    missing: list = []
    pending_need: Optional[str] = None
    for event in events or []:
        payload = event.get("payload", {}) if isinstance(event, dict) else {}
        identity = payload.get("identity", {}) if isinstance(payload, dict) else {}
        if not isinstance(identity, dict):
            continue
        # The latest verified identity replaces a superseded contact or conflict.
        for key in ("phone", "name", "honorific", "zalo_id", "fb_id"):
            value = identity.get(key)
            if value:
                restored[key] = value
        if "customer_id" in identity:
            restored_customer_id = identity["customer_id"]
        attempts = int(identity.get("identity_attempts") or 0)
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


@timed("invoke_customer_turn")
def invoke_customer_turn(**kwargs) -> Dict[str, Any]:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from vectoriis.agent.runtime import TurnRuntime, current_turn
    from vectoriis.agent.guardrails.privacy import install_log_filter
    info = dict(kwargs.get("customer_info") or {})
    info.pop("_call_brief_started_perf", None)
    # The BTC data has its own "today"; with the real date every promotion in it has expired.
    if not info.get("call_date") and os.getenv("BUSINESS_DATE", "").strip():
        info["call_date"] = os.getenv("BUSINESS_DATE").strip()
    call_date = str(info.get("call_date") or datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date().isoformat())
    on_reply = kwargs.pop("on_reply_ready", None)
    kwargs.pop("on_tool_result", None)
    on_ack = kwargs.pop("on_ack", None)
    on_status = kwargs.pop("on_status", None)
    runtime = TurnRuntime(session_id=kwargs.get("session_id") or "", turn_id=kwargs.get("turn_id") or "", call_date=call_date,
                          customer_text=kwargs["message"], started_ns=kwargs.get("request_started_ns") or time.perf_counter_ns(),
                          identity=info, on_segment=kwargs.pop("on_answer_segment", None) or on_reply)
    runtime.eval_metadata = kwargs.get("eval_metadata") or {}
    runtime.on_ack = on_ack
    runtime.on_status = on_status
    runtime.recognize_phone(info.get("phone"), runtime.started_ns)
    from vectoriis.agent.nodes.input_nodes import _extract_phone
    runtime.recognize_phone(_extract_phone(kwargs["message"]), runtime.started_ns)
    from vectoriis.agent.runtime import invocation_key
    runtime.request_fingerprint = invocation_key("chat", {key: kwargs.get(key) for key in ("customer_id", "message", "channel", "customer_info", "session_ended")})
    kwargs["customer_info"] = info
    token = current_turn.set(runtime)
    install_log_filter()
    from vectoriis.agent import ack
    opening = None if kwargs.get("session_ended") else ack.start(
        runtime, runtime.session_id, kwargs["message"], lambda: str(info.get("honorific") or ""))
    try:
        result = _invoke_customer_turn_impl(**kwargs)
        result["_execution_status"] = {"status": "incomplete" if runtime.incomplete_reason or runtime.infrastructure_errors else "completed",
                                       "error_code": runtime.incomplete_reason or next(iter(runtime.infrastructure_errors), None)}
        if runtime.execution_claimed:
            get_postgres_memory_store().finish_turn_execution(runtime.turn_id, response_from_graph(result))
        return result
    except Exception as error:
        from vectoriis.eval.trace_export import mask
        error.execution_diagnostics = mask({"code": getattr(error, "diagnostic", {}).get("code", "graph_execution_failed"),
            "message": runtime.vault.text(str(error)), "session_id": runtime.session_id, "turn_id": runtime.turn_id,
            "eval_metadata": runtime.eval_metadata, "provider_events": runtime.provider_events,
            "database_metrics": runtime.database_metrics})
        if runtime.execution_claimed:
            get_postgres_memory_store().finish_turn_execution(runtime.turn_id, None)
        raise
    finally:
        if opening:
            opening.cancel()
        runtime.close_acknowledgement()
        current_turn.reset(token)


def _invoke_customer_turn_impl(
    *,
    customer_id: Optional[str],
    session_id: Optional[str],
    turn_id: Optional[str],
    message: str,
    retry_key: Optional[str] = None,
    channel: str,
    customer_info: Optional[Dict[str, Any]] = None,
    session_ended: bool = False,
    on_call_brief: Optional[Callable[[Dict[str, Any]], None]] = None,
    on_session_ready: Optional[Callable[[str], None]] = None,
    eval_metadata: Optional[Dict[str, Any]] = None,
    request_started_ns: Optional[int] = None,
    input_mode: Optional[str] = None,
) -> Dict[str, Any]:
    request_started_ns = request_started_ns if request_started_ns is not None else time.perf_counter_ns()
    memory_store = get_postgres_memory_store()
    requested_customer_id = (
        customer_id if customer_id and customer_id != "anonymous" else None
    )
    normalized_channel = normalize_channel(channel)
    active_session_id = session_id or memory_store.create_session(normalized_channel)

    try:
        effective_customer_id = memory_store.ensure_session(
            session_id=active_session_id,
            customer_id=requested_customer_id,
            channel=normalized_channel,
        )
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
    active_turn_id = (
        turn_id
        if turn_id and is_valid_turn_id(turn_id)
        else memory_store.allocate_turn_id(active_session_id, retry_key)
    )
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    if runtime:
        runtime.session_id, runtime.turn_id = active_session_id, active_turn_id
        from vectoriis.eval.context import scope
        from vectoriis.common.identifiers import is_canonical_turn_id
        if scope.get() is None and is_canonical_turn_id(active_turn_id) and hasattr(memory_store, "claim_turn_execution"):
            cached = memory_store.claim_turn_execution(active_turn_id, runtime.request_fingerprint)
            if cached is not None:
                from langchain_core.messages import AIMessage
                reply = cached.get("reply") or ""
                runtime.emit(reply)
                return {**cached, "messages": [AIMessage(content=reply)], "_replayed": True}
            runtime.execution_claimed = True

    live, state_source = open_call_state(active_session_id)
    if runtime:
        runtime.state_source = state_source
    if live:
        events = []
        history = []
    else:
        events = memory_store.get_session_events(
            active_session_id,
            customer_id=effective_customer_id,
            unassigned_only=not effective_customer_id,
            limit=20,
        )
        # Reservation creates the current turn row before execution; it is not history.
        events = [event for event in events if event.get("event_id", event.get("turn_id")) != active_turn_id]
        history = []
        for event in events:
            serialized_messages = event.get("payload", {}).get("messages", [])
            if serialized_messages:
                history.extend(messages_from_dict(serialized_messages))
    if runtime:
        runtime.session_events = events
    _restored = _restore_identity_from_events(events)

    if live:
        initial_state = {
            **live,
            "messages": [*(live.get("messages") or []), HumanMessage(content=message)],
            "customer_info": {
                **(live.get("customer_info") or {}),
                **(customer_info or {}),
                "channel": normalized_channel,
            },
            "customer_id": live.get("customer_id") or effective_customer_id or _restored.get("customer_id"),
            "session_id": active_session_id,
            "turn_id": active_turn_id,
            "session_ended": session_ended,
            "input_mode": input_mode,
            "retry_count": 0,
            "repair_only": False,
            "prefetched_skus": [],
            "input_handled": False,
            "guardrail_feedback": None,
            "output_valid": False,
            "answer_segments": [],
            "answer_block_errors": [],
            "output_review_method": None,
            "reply_source": None,
        }
    else:
        initial_state = {
        "messages": [*history, HumanMessage(content=message)],
        "customer_id": effective_customer_id or _restored.get("customer_id"),
        "customer_info": {
            **_restored.get("customer_info_patch", {}),
            **(customer_info or {}),
            "channel": normalized_channel,
        },
        "identity_attempts": _restored.get("identity_attempts", 0),
        "missing_identity_fields": _restored.get("missing_identity_fields", []),
        "pending_need": _restored.get("pending_need"),
        "session_id": active_session_id,
        "turn_id": active_turn_id,
        "session_ended": session_ended,
        "input_mode": input_mode,
        "call_brief": None,
        "facts_available_for_trace": events[-1].get("payload", {}).get("facts_available_for_trace", {}) if events else {},
        "finalized": False,
        "persistence_warning": None,
        "retry_count": 0,
        "repair_only": False,
        "prefetched_skus": [],
        "input_handled": False,
        "guardrail_feedback": None,
        "output_valid": False,
        "is_handoff": False,
        "handoff_reason": None,
        "answer_segments": [],
        "answer_block_errors": [],
        "output_review_method": None,
        "reply_source": None,
        "handoff_state": events[-1].get("payload", {}).get("handoff_state") if events else None,
        "tool_evidence": events[-1].get("payload", {}).get("tool_evidence", []) if events else [],
        "historical_call_brief": (events[-1].get("payload", {}).get("historical_call_brief") if events else None),
        "current_call_context": (events[-1].get("payload", {}).get("current_call_context", {}) if events else {}),
        }
    # The open call comes from its checkpoint (or process memory without a checkpointer). A session
    # with neither, such as one opened before the checkpointer existed, is rebuilt from its turns above.
    from vectoriis.integrations.langfuse.tracing import customer_turn_trace

    run_id = new_run_id()
    from vectoriis.agent.tool_observer import set_run_context
    set_run_context(run_id=run_id, session_id=active_session_id, turn_id=active_turn_id)

    trace = GraphTrace(run_id=run_id, session_id=active_session_id, turn_id=active_turn_id)
    trace.run_start(
        mode="api_turn",
        channel=normalized_channel,
        checkpointer=chat_checkpoint_enabled(),
        state_source=state_source,
        thread=active_session_id,
    )
    final_state: Optional[Dict[str, Any]] = None

    last_emitted_brief = None
    first_brief_latency = None
    with customer_turn_trace(
        session_id=active_session_id,
        user_id=initial_state.get("customer_id"),
        channel=normalized_channel,
        user_message=message,
        turn_id=active_turn_id,
    ) as traced:
        try:
            with timing_span("graph"):
                for mode, payload in chat_graph().stream(
                    initial_state,
                    thread_config(traced["config"], active_session_id),
                    stream_mode=["values", "debug"],
                    durability="exit",
                ):
                    if mode == "values":
                        final_state = payload
                        current_brief = payload.get("call_brief")
                        brief_ready = not runtime or runtime.brief_ready_ns is not None
                        if brief_ready and first_brief_latency is None and isinstance(current_brief, dict):
                            first_brief_latency = current_brief.get("latency_ms")
                        if (
                            on_call_brief
                            and brief_ready
                            and isinstance(current_brief, dict)
                            and current_brief != last_emitted_brief
                        ):
                            on_call_brief(current_brief)
                            last_emitted_brief = current_brief
                    elif mode == "debug":
                        if runtime:
                            node = (payload.get("payload") or {}).get("name")
                            if payload.get("type") == "task":
                                runtime.node_started[node] = time.perf_counter_ns()
                            elif payload.get("type") == "task_result" and node in runtime.node_started:
                                runtime.phases[node] = runtime.phases.get(node, 0) + int((time.perf_counter_ns() - runtime.node_started.pop(node)) // 1_000_000)
                        trace.debug_event(payload)
        except Exception as error:
            trace.run_failed(error)
            raise
        trace.run_end(status="success")
        if final_state is None:
            final_state = initial_state
        if final_state.get("reply_source") not in {"intake", "identity", "handoff", "fallback"} and not (final_state.get("reply_source") == "planner" and final_state.get("output_valid")):
            raise RuntimeError("Graph returned a reply without publication approval")
        traced["output"] = response_from_graph(final_state)["reply"]
    ended_ns = time.perf_counter_ns()
    graph_finished_ns = ended_ns
    if runtime and runtime.first_answer_ns is None:
        reply = response_from_graph(final_state)["reply"]
        runtime.emit(reply)
    if runtime and runtime.emitted_segments:
        if "".join(runtime.emitted_segments) != response_from_graph(final_state)["reply"]:
            raise RuntimeError("Published reply differs from the final transcript")
    if runtime and runtime.on_segment and runtime.last_answer_ns:
        ended_ns = runtime.last_answer_ns
    elif runtime and runtime.first_answer_ns:
        ended_ns = max(ended_ns, runtime.first_answer_ns)
    if runtime and not runtime.on_segment:
        runtime.last_answer_ns = ended_ns
        if runtime.first_answer_ns is None:
            runtime.first_answer_ns = ended_ns
    measured_first_ns = (
        runtime.first_token_ns if runtime and runtime.first_token_ns
        else runtime.first_answer_ns if runtime and runtime.first_answer_ns
        else ended_ns
    )
    if runtime and runtime.ack_ns:
        measured_first_ns = min(measured_first_ns, runtime.ack_ns)
    final_state["_latency"] = {"ttft_ms": int(max(0, (measured_first_ns - request_started_ns) // 1_000_000)),
                               "total_ms": int(max(0, (ended_ns - request_started_ns) // 1_000_000))}
    collector = current_timing.get()
    if collector:
        with collector.lock:
            collector.marks["graph_complete"] = graph_finished_ns
    remember_live_session(active_session_id, final_state)
    if final_state.get("session_ended") and not final_state.get("finalized"):
        from vectoriis.agent.nodes.persistence_nodes import schedule_session_commit
        schedule_session_commit(final_state)
        final_state["finalized"] = True
    if request_started_ns is not None:
        measured_total_ms = max(0, (ended_ns - request_started_ns) // 1_000_000)
        try:
            get_postgres_memory_store().update_turn_latency(
                str(final_state.get("turn_id") or active_turn_id),
                ttft_ms=int(max(0, (measured_first_ns - request_started_ns) // 1_000_000)),
                total_latency_ms=int(measured_total_ms),
                **({"input_mode": input_mode} if input_mode else {}),
            )
        except Exception:
            logger.warning("Could not persist turn latency for turn_id=%s", active_turn_id, exc_info=True)
    if eval_metadata is not None:
        from vectoriis.eval.context import scope
        try:
            from vectoriis.eval.trace_capture import capture_turn
            from vectoriis.eval.trace_export import append_trace
            row, evidence = capture_turn(final_state, eval_metadata, request_started_ns, ended_ns, first_brief_latency, customer_text=message)
            evidence["post_answer_graph_ms"] = max(0, (graph_finished_ns - ended_ns) // 1_000_000)
            if scope.get() is not None:
                final_state["_eval_trace"] = row
                final_state["_eval_evidence"] = evidence
            else:
                append_trace(row, memory_expected=bool(eval_metadata.get("memory_expectation")))
        except Exception as error:
            logger.exception("Evaluation trace export incomplete for turn_id=%s", active_turn_id)
            if scope.get() is not None:
                from vectoriis.eval.trace_export import mask_known, sensitive_values
                actual_calls = scope.get().executed_tools
                known_pii = sensitive_values([final_state.get("customer_info") or {}, final_state.get("call_brief") or {}, actual_calls])
                final_state["_eval_trace"] = None
                final_state["_eval_evidence"] = mask_known({
                    "graph_completed": True, "session_id": active_session_id, "finalized": bool(final_state.get("finalized")),
                    "completion_status": "incomplete" if runtime and runtime.incomplete_reason else "completed",
                    "export_status": "failed", "export_errors": [{"field": "exporter", "type": type(error).__name__}],
                    "execution_record": {"customer_text": message, "agent_text": response_from_graph(final_state)["reply"],
                                         "tool_calls": actual_calls, "latency": ({"ttft_ms": int(max(0, (measured_first_ns - request_started_ns) // 1_000_000)),
                                                                                 "total_ms": int(max(0, (ended_ns - request_started_ns) // 1_000_000))} if request_started_ns is not None else None)},
                }, known_pii)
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
    from vectoriis.agent.nodes.persistence_nodes import persist_call_node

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
            from vectoriis.modules.customers.profile_store import get_profile_store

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
        "status": finalize_status,
        "customer_id": restored_customer_id,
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
        "latency": result.get("_latency") or result.get("latency") or {},
        "session_id": result.get("session_id"),
        "turn_id": result.get("turn_id"),
        "turn_number": result.get("turn_number"),
        "is_handoff": bool(result.get("is_handoff", False)),
        "handoff_reason": result.get("handoff_reason"),
        "call_brief": _public_call_brief(result.get("call_brief")),
        "current_product_sku": _current_product_sku(result, reply),
    }


def _current_product_sku(result: Dict[str, Any], reply: str) -> Optional[str]:
    """Product the conversation is about after this turn, so the UI can follow the customer."""
    from vectoriis.agent.focus import display_focus
    try:
        return display_focus(result.get("current_call_context") or {}, reply)
    except Exception:  # a display hint must never fail a turn
        logger.debug("current product lookup failed", exc_info=True)
        return None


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
        or call_brief.get("products_advised")
    )
    products = []
    for item in call_brief.get("products_advised") or []:
        if not isinstance(item, dict) or not item.get("sku"):
            continue
        products.append(
            {
                "sku": str(item["sku"])[:64],
                "promo_code": item.get("promo_code"),
                "promo_still_active": item.get("promo_still_active"),
            }
        )
    return {
        "status": call_brief.get("memory_status", "empty"),
        "has_history": has_history,
        "is_returning": bool(recent_sessions or profile_sources),
        "customer_name": call_brief.get("customer_name"),
        "honorific": call_brief.get("honorific"),
        "current_need": str(call_brief.get("current_need") or "")[:500],
        "recent_sessions": recent_sessions[:3],
        "products_advised": products[:8],
        "stale_warnings": [
            str(item)[:200]
            for item in (call_brief.get("stale_warnings") or [])[:5]
            if isinstance(item, str)
        ],
        "latency_ms": call_brief.get("latency_ms"),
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
