"""Persist working-memory events and completed-session summaries."""

from __future__ import annotations

import ast
import json
import logging
from contextvars import copy_context
from threading import Lock, Thread
from datetime import date, datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage, messages_to_dict

from src.graph.state import AgentState
from src.memory.profile.profile_store import get_profile_store
from src.memory.working.postgres_store import (
    PostgresMemoryStore,
    close_postgres_memory_store,
    get_postgres_memory_store,
)
from src.memory.ids import new_turn_id

logger = logging.getLogger(__name__)

_store: Optional[PostgresMemoryStore] = None


def get_working_memory_store() -> PostgresMemoryStore:
    """Return the process-wide PostgreSQL event and episode store."""
    global _store
    if _store is None:
        _store = get_postgres_memory_store()
    return _store


def close_working_memory_store() -> None:
    """Close the shared SQLAlchemy engine during application shutdown."""
    global _store
    _store = None
    close_postgres_memory_store()


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump(mode="json"))
    return str(value)


def _parse_tool_result(content: Any) -> Any:
    if isinstance(content, (dict, list)):
        return _json_safe(content)
    if not isinstance(content, str):
        return _json_safe(content)
    try:
        return _json_safe(json.loads(content))
    except json.JSONDecodeError:
        try:
            return _json_safe(ast.literal_eval(content))
        except (ValueError, SyntaxError):
            return content


def _current_turn_messages(messages: List[BaseMessage]) -> List[BaseMessage]:
    latest_user_index = next(
        (
            index
            for index in range(len(messages) - 1, -1, -1)
            if isinstance(messages[index], HumanMessage)
        ),
        0,
    )
    return messages[latest_user_index:]


def _tool_calls(messages: List[BaseMessage]) -> List[Dict[str, Any]]:
    calls = []
    for message in messages:
        if not isinstance(message, AIMessage):
            continue
        calls.extend(
            {
                "id": call.get("id"),
                "name": call.get("name"),
                "args": _json_safe(call.get("args", {})),
            }
            for call in message.tool_calls
        )
    return calls


def _tool_results(messages: List[BaseMessage]) -> List[Dict[str, Any]]:
    return [
        {
            "name": message.name,
            "tool_call_id": message.tool_call_id,
            "result": _parse_tool_result(message.content),
        }
        for message in messages
        if isinstance(message, ToolMessage)
    ]


def _identity_snapshot(state: AgentState) -> Dict[str, Any]:
    customer_info = state.get("customer_info") or {}
    fields = ("phone", "name", "honorific", "channel", "zalo_id", "fb_id", "identities")
    identity = {key: customer_info[key] for key in fields if key in customer_info}
    identity["customer_id"] = state.get("customer_id")
    identity["identity_attempts"] = int(state.get("identity_attempts") or 0)
    identity["needs_identity"] = bool(state.get("needs_identity"))
    identity["missing_identity_fields"] = list(state.get("missing_identity_fields") or [])
    if state.get("pending_need"):
        identity["pending_need"] = state.get("pending_need")
    return _json_safe(identity)


def persist_turn_node(state: AgentState) -> Dict[str, Any]:
    """Append this turn's transcript, tool activity, identity, and status to PostgreSQL."""
    now = datetime.now(timezone.utc).isoformat()
    session_id = state.get("session_id")
    if not session_id:
        raise ValueError("session_id must be allocated before graph execution.")
    turn_id = state.get("turn_id") or new_turn_id()
    turn_messages = _current_turn_messages(state.get("messages", []))
    results = _tool_results(turn_messages)
    from src.graph.evidence import reusable_evidence
    evidence = reusable_evidence(state)
    tool_handoff = any(item["name"] == "handoff.transfer" for item in results)

    serialized_messages = messages_to_dict(turn_messages)
    for item in serialized_messages:
        data = item.get("data", {})
        data["response_metadata"] = {}
        data["additional_kwargs"] = {}
        if isinstance(data.get("content"), list):
            data["content"] = [block for block in data["content"]
                               if not isinstance(block, dict) or block.get("type") not in {"thinking", "reasoning"}]
    payload = {
        "messages": _json_safe(serialized_messages),
        "identity": _identity_snapshot(state),
        "tool_calls": _tool_calls(turn_messages),
        "tool_results": results,
        "call_brief": _json_safe(state.get("call_brief") or {}),
        "historical_call_brief": _json_safe(state.get("historical_call_brief") or {}),
        "facts_available_for_trace": _json_safe(state.get("facts_available_for_trace") or {}),
        "current_call_context": _json_safe(state.get("current_call_context") or {}),
        "tool_evidence": _json_safe(evidence),
        "handoff_state": _json_safe(state.get("handoff_state")),
        "created_at": now,
        "status": {
            "input_valid": state.get("input_valid"),
            "output_valid": state.get("output_valid"),
            "guardrail_feedback": state.get("guardrail_feedback"),
            "is_handoff": bool(state.get("is_handoff") or tool_handoff),
            "handoff_reason": state.get("handoff_reason"),
            "session_ended": bool(state.get("session_ended", False)),
            "session_outcome": state.get("session_outcome"),
        },
    }
    store = get_working_memory_store()
    turn_number = store.append_turn(
        session_id=session_id,
        turn_id=turn_id,
        customer_id=state.get("customer_id"),
        created_at=now,
        payload=payload,
        channel=(state.get("customer_info") or {}).get("channel") or "web_chat",
    )
    try:
        from src.knowledge_gap.capture import record_turn
        record_turn({**state, "turn_id": turn_id, "turn_number": turn_number}, payload)
    except Exception as error:
        # Feedback storage must not invalidate a completed customer turn.
        logger.warning("knowledge gap capture failed: %s", type(error).__name__)
    return {
        "session_id": session_id,
        "session_started_at": state.get("session_started_at") or now,
        "turn_id": turn_id,
        "turn_number": turn_number,
        "is_handoff": bool(state.get("is_handoff") or tool_handoff),
    }


def _session_layer_facts(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Facts accepted by memory.write during this session, working and profile."""
    found: List[Dict[str, Any]] = []
    for event in events:
        payload = event.get("payload") or {}
        calls = {call.get("id"): call for call in payload.get("tool_calls") or []}
        for result in payload.get("tool_results") or []:
            if result.get("name") != "memory.write":
                continue
            output = result.get("result") if isinstance(result.get("result"), dict) else {}
            if output.get("status") not in {"accepted", "queued_for_session_commit"}:
                continue
            call = calls.get(result.get("tool_call_id")) or {}
            args = call.get("args") or {}
            key = args.get("key") or output.get("key")
            if not isinstance(key, str) or not key.strip():
                continue
            if "value" not in args and "value" not in output:
                continue
            found.append({
                "key": key,
                "value": args["value"] if "value" in args else output.get("value"),
                "layer": output.get("layer") or args.get("layer") or "profile",
            })
    return found


def _successful_profile_updates(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    updates: Dict[str, Dict[str, Any]] = {}
    for event in events:
        payload = event["payload"]
        event_session = event.get("session_id")
        event_date = str((payload.get("current_call_context") or {}).get("call_date") or payload.get("created_at") or "")[:10]
        for key, fact in (payload.get("current_call_context") or {}).get("slots", {}).items():
            if key not in {"room_area_m2", "budget_vnd", "has_children", "blocker", "size", "color", "address", "payment", "product_advised"} or fact.get("source_turn_id") != event.get("event_id"):
                continue
            if fact.get("requires_delivery_confirmation"):
                continue
            updates[key] = {"key": key, "value": fact.get("value"), "op": "delete" if fact.get("status") == "deleted" else "set",
                            "source_event_id": event.get("event_id"), "source_kind": "customer_stated"}
        presented = (payload.get("current_call_context") or {}).get("presented_products") or []
        if presented and isinstance(presented[-1], dict) and presented[-1].get("sku"):
            updates["product_advised"] = {
                "key": "product_advised",
                "value": presented[-1]["sku"],
                "source_event_id": event.get("event_id"),
                "source_kind": "customer_stated",
            }
        calls = {call.get("id"): call for call in payload.get("tool_calls", [])}
        for result in payload.get("tool_results", []):
            if result.get("name") != "memory.write":
                continue
            call = calls.get(result.get("tool_call_id"))
            output = result.get("result")
            if not call or not isinstance(output, dict):
                continue
            if output.get("status") not in {"success", "queued_for_session_commit"}:
                continue
            args = call.get("args") or {}
            layer = output.get("layer") or args.get("layer") or "profile"
            if layer != "profile" or (output.get("confirmation") or args.get("confirmation")) == "pending":
                continue
            key = args.get("key")
            if not (isinstance(key, str) and key.strip() and "value" in args):
                continue
            provenance = args.get("provenance_session_id")
            if provenance and event_session and provenance != event_session:
                continue
            on_date = args.get("on")
            if on_date and event_date and str(on_date) != event_date:
                continue
            updates[key] = {
                "key": key,
                "value": args["value"],
                "source_event_id": event.get("event_id"),
                "source_kind": "customer_stated",
            }
            if output.get("op"):
                updates[key]["op"] = output["op"]
            elif "op" in args:
                updates[key]["op"] = args["op"]
        ttl_days = {"budget_vnd": 30, "blocker": 30, "address": 90, "size": 180, "room_area_m2": 365}
        for key, fact in updates.items():
            if fact.get("source_event_id") == event.get("event_id") and key in ttl_days and event_date and fact.get("op") != "delete":
                fact["valid_until"] = (date.fromisoformat(event_date) + timedelta(days=ttl_days[key])).isoformat()
    return list(updates.values())


ADVISE_PROMPT = """
You decide which catalog products the shop assistant actually recommended for purchase.
Return only JSON: {"advised_skus": ["SKU-..."]}.
Include a SKU only when it is in candidates and the reply recommends that product to buy.
Do not include a SKU when the reply only says it is in stock or out of stock.
""".strip()


def _parse_advised(content: str, allowed: set[str]) -> set[str]:
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("advised products have no JSON object")
    payload = json.loads(content[start:end + 1])
    skus = payload.get("advised_skus")
    if not isinstance(skus, list):
        raise ValueError("advised products decision is incomplete")
    return {sku for sku in skus if isinstance(sku, str) and sku in allowed}


def advise_products(reply: str, candidates: List[Dict[str, Any]]) -> set[str]:
    """Ask DeepSeek which catalog SKUs were recommended. A model failure adds none."""
    allowed = {
        item["sku"]: item
        for item in candidates
        if isinstance(item, dict) and isinstance(item.get("sku"), str) and item["sku"]
    }
    if not allowed or not (reply or "").strip():
        return set()
    from langchain_core.messages import HumanMessage, SystemMessage
    from src.config import deepseek_llm
    if deepseek_llm is None:
        return set()
    payload = {
        "reply": reply,
        "candidates": [{"sku": sku, "name": item.get("name")} for sku, item in allowed.items()],
    }
    try:
        response = deepseek_llm.invoke([
            SystemMessage(content=ADVISE_PROMPT),
            HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
        ])
    except Exception:
        logger.warning("advised-product decision failed", exc_info=True)
        return set()
    content = getattr(response, "content", "")
    if isinstance(content, list):
        content = " ".join(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in content)
    try:
        return _parse_advised(str(content or ""), set(allowed))
    except (ValueError, TypeError, json.JSONDecodeError):
        logger.warning("advised-product decision was not a SKU list")
        return set()


def _episode_from_events(events: List[Dict[str, Any]], state: AgentState) -> Dict[str, Any]:
    products: Dict[str, Dict[str, Any]] = {}
    callbacks = []
    orders = []
    profile_updates = _successful_profile_updates(events)
    handoff = bool(state.get("is_handoff"))
    call_brief = state.get("call_brief") or {}
    presented_skus = {item.get("sku") for event in events for item in (event.get("payload", {}).get("current_call_context") or {}).get("presented_products", []) if item.get("sku")}
    spoken = " ".join(str(message.get("data", {}).get("content") or "") for event in events
                      for message in event.get("payload", {}).get("messages", []) if message.get("type") in {"ai", "assistant"})
    candidates = []
    seen = set()
    for event in events:
        for result in event.get("payload", {}).get("tool_results", []):
            if result.get("name") != "catalog.search" or not isinstance(result.get("result"), dict):
                continue
            for item in result["result"].get("items") or []:
                sku = item.get("sku") if isinstance(item, dict) else None
                if sku and sku not in seen and sku not in presented_skus:
                    seen.add(sku)
                    candidates.append({"sku": sku, "name": item.get("name")})
    advised = set(presented_skus)
    advised.update(advise_products(spoken, candidates))

    def price_was_spoken(amount):
        if not isinstance(amount, (int, float)) or isinstance(amount, bool):
            return False
        shown = f"{int(amount):,}".replace(",", ".")
        return shown in spoken or str(int(amount)) in spoken

    for event in events:
        payload = event["payload"]
        calls = {call.get("id"): call for call in payload.get("tool_calls", [])}
        for result in payload.get("tool_results", []):
            name = result.get("name")
            output = result.get("result")
            if not isinstance(output, dict):
                continue
            call = calls.get(result.get("tool_call_id"), {})
            args = call.get("args") or {}

            if name == "catalog.search":
                for item in output.get("items", []):
                    if not isinstance(item, dict):
                        continue
                    sku = item.get("sku")
                    if sku and sku in advised:
                        products.setdefault(
                            sku,
                            {"sku": sku, "name": item.get("name")},
                        )
            elif name == "pricing.get_quote":
                sku = args.get("sku")
                if sku and (sku in products or sku in advised):
                    product = products.setdefault(sku, {"sku": sku})
                    if price_was_spoken(output.get("final_price_vnd")):
                        product["price_quoted_vnd"] = output.get("final_price_vnd")
                    product["applied_promos"] = output.get("applied_promos", [])
            elif name == "inventory.check":
                sku = args.get("sku") or output.get("sku")
                if sku and (sku in products or sku in presented_skus or sku in spoken):
                    products.setdefault(sku, {"sku": sku})["in_stock"] = output.get(
                        "in_stock"
                    )
            elif name == "schedule.callback":
                callbacks.append(
                    {
                        "callback_at": args.get("callback_at"),
                        "note": args.get("note"),
                        "callback_id": output.get("callback_id"),
                    }
                )
            elif name == "order.create":
                orders.append(output)
            elif name == "handoff.transfer":
                handoff = True

    outcome = state.get("session_outcome")

    valid_outcomes = {
        "hen_goi_lai",
        "chot_don",
        "tu_choi",
        "chuyen_may",
        "khac",
    }

    if outcome not in valid_outcomes:
        if handoff:
            outcome = "chuyen_may"
        elif orders:
            outcome = "chot_don"
        elif callbacks:
            outcome = "hen_goi_lai"
        else:
            outcome = "khac"

    return {
        "current_need": call_brief.get("current_need"),
        "products_advised": list(products.values()),
        "open_blockers": call_brief.get("open_blockers", []),
        "open_questions": call_brief.get("open_questions", []),
        "orders": orders,
        "callbacks": callbacks,
        "outcome": outcome,
        "summary": (
            "Tư vấn sản phẩm: "
            + ", ".join(product["sku"] for product in products.values())
            + "."
            if products
            else f"Phiên kết thúc với kết quả: {outcome}."
        ),
        "handoff_reason": state.get("handoff_reason"),
        "profile_facts_written": [fact["key"] for fact in profile_updates],
        "next_actions": (
            [call_brief["suggested_next_action"]]
            if call_brief.get("suggested_next_action")
            else []
        ),
        "turn_count": len(events),
        "started_at": state.get("session_started_at"),
        "precomputed_parts": ["summary", "products_advised", "open_blockers", "open_questions", "next_actions"],
    }


_session_commits: Dict[str, Thread] = {}
_session_commits_lock = Lock()


def wait_for_session_commit(session_id: str | None, timeout: float = 60) -> bool:
    """Block until the episode write for this session finishes. True when it is done."""
    if not session_id:
        return False
    with _session_commits_lock:
        thread = _session_commits.get(session_id)
    if thread is None:
        return False
    thread.join(timeout)
    return not thread.is_alive()


def schedule_session_commit(state: AgentState) -> None:
    """Remember the brief now and write the episode after the answer clock."""
    from src.graph.nodes.input_nodes import remember_call_brief_snapshot
    session_id = state.get("session_id")
    remember_call_brief_snapshot(state.get("customer_id"), state.get("call_brief"))
    snapshot = {
        key: state.get(key)
        for key in (
            "session_ended", "session_id", "customer_id", "call_brief", "customer_info",
            "handoff_reason", "session_outcome", "session_started_at",
        )
    }
    snapshot["session_ended"] = True
    # The episode lives in the evaluation schema selected for this request.
    request_context = copy_context()

    def detached_commit():
        from src.graph.runtime import current_turn
        from src.graph.timing import current_timing, current_span
        current_turn.set(None)
        current_timing.set(None)
        current_span.set(None)
        persist_call_node(snapshot)

    def commit():
        try:
            request_context.run(detached_commit)
        except Exception:
            logger.exception("background session commit failed for %s", session_id)
        finally:
            with _session_commits_lock:
                if _session_commits.get(session_id) is thread:
                    _session_commits.pop(session_id, None)

    thread = Thread(target=commit, daemon=True, name=f"persist-{session_id}")
    if session_id:
        with _session_commits_lock:
            _session_commits[session_id] = thread
    thread.start()


def persist_call_node(state: AgentState) -> Dict[str, Any]:
    """Write completed-session episodic memory and explicit profile facts."""
    if not state.get("session_ended", False):
        return {}

    session_id = state.get("session_id")
    customer_id = state.get("customer_id")
    if not session_id:
        raise ValueError("session_id is required to persist a completed call.")

    store = get_working_memory_store()
    events = store.get_session_events(
        session_id,
        customer_id=customer_id,
        limit=1000,
        unassigned_only=not customer_id,
    )
    if not events:
        existing = store.get_episode(session_id)
        if existing is not None:
            logger.info("session %s already finalized; skip duplicate end.", session_id)
            return {"finalized": True, "already_finalized": True}
        # Empty sessions have lifecycle state but no content to summarize.
        ended_at = datetime.now(timezone.utc).isoformat()
        store.finalize_empty_session(
            session_id=session_id,
            customer_id=customer_id,
            ended_at=ended_at,
        )
        logger.info("session %s had no working events; finalized without an episode.", session_id)
        return {"finalized": True, "already_finalized": False, "empty_session": True}

    existing = store.get_episode(session_id)
    current_event_ids = {event.get("event_id") for event in events}
    if existing is not None:
        previous_ids = set(
            (existing.get("payload") or {}).get("event_ids")
            or existing.get("event_ids")
            or []
        )
        if previous_ids == current_event_ids:
            logger.info("session %s already finalized; skip duplicate end.", session_id)
            return {"finalized": True, "already_finalized": True}

    episode = _episode_from_events(events, state)
    episode["event_ids"] = sorted(current_event_ids)
    from src.graph.nodes.input_nodes import remember_call_brief_snapshot, snapshot_from_brief
    snapshot = snapshot_from_brief(state.get("call_brief"))
    if snapshot:
        episode["call_brief_snapshot"] = snapshot
        parts = list(episode.get("precomputed_parts") or [])
        if "call_brief_snapshot" not in parts:
            parts.append("call_brief_snapshot")
        episode["precomputed_parts"] = parts
    remember_call_brief_snapshot(customer_id, state.get("call_brief"))
    episode["channel"] = (state.get("customer_info") or {}).get("channel")
    ended_at = datetime.now(timezone.utc).isoformat()
    from src.mcp_servers import call_mcp_tool
    from src.tools.tool_repository import _episode_close_allowed
    from src.graph.runtime import current_turn
    runtime = current_turn.get()
    if runtime is not None:
        runtime.state = {**(runtime.state or {}), "session_ended": True}
    close_token = _episode_close_allowed.set(True)
    try:
        closed = call_mcp_tool("memory.close_episode", {
            "session_id": session_id,
            "summary": episode.get("summary") or "Session completed.",
            "outcome": episode.get("outcome"),
            "next_action": (episode.get("next_actions") or [None])[0],
        })
    except Exception:
        logger.warning("memory.close_episode was not reached for %s", session_id, exc_info=True)
        closed = None
    finally:
        _episode_close_allowed.reset(close_token)
    if isinstance(closed, dict) and closed.get("status") == "written" and closed.get("summary"):
        episode["summary"] = closed["summary"]
    store.save_episode(
        session_id=session_id,
        customer_id=customer_id,
        ended_at=ended_at,
        payload=episode,
    )
    try:
        from src.knowledge_gap.capture import record_outcome
        record_outcome(session_id, episode.get("outcome"))
    except Exception as error:
        logger.warning("knowledge gap outcome capture failed: %s", type(error).__name__)

    profile_updates = _successful_profile_updates(events)
    committed_keys: List[str] = []
    qdrant_warning: Optional[str] = None
    if customer_id and profile_updates:
        try:
            get_profile_store().add_profile_facts(
                customer_id=customer_id,
                facts=profile_updates,
                session_id=session_id,
            )
            committed_keys = [fact["key"] for fact in profile_updates]
        except Exception as error:
            # Postgres-first happens inside add_profile_facts; surface failure
            # so API can report persistence status honestly.
            qdrant_warning = f"{type(error).__name__}: {error}"
            logger.warning(
                "profile commit failed for session %s: %s",
                session_id,
                error,
                exc_info=True,
            )

    result: Dict[str, Any] = {
        "finalized": True,
        "already_finalized": False,
        "working_events": len(events),
        "episode_session_id": session_id,
        "episode_outcome": episode.get("outcome"),
        "profile_facts_written": committed_keys,
    }
    if qdrant_warning:
        result["persistence_warning"] = qdrant_warning
    return result
