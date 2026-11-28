"""Conservative gap candidates from actual persisted turns, never grading labels."""
from __future__ import annotations

import os
import re
import hashlib

from vectoriis.eval.trace_export import mask_known, sensitive_values
from .store import GapStore, RESTRICTED, TOPICS

ABSTAIN = re.compile(r"chưa (?:có|tìm (?:thấy|được)|nắm được|rõ)|không (?:có thông tin|tìm (?:thấy|được)|chắc)|thiếu (?:thông tin|dữ liệu)", re.I)


def record_turn(state, payload, store=None):
    if os.getenv("KNOWLEDGE_GAP_ENABLED", "true").lower() != "true":
        return None
    messages = payload.get("messages", [])
    human = [m.get("data", {}).get("content") for m in messages if m.get("type") == "human"]
    replies = [m.get("data", {}).get("content") for m in messages if m.get("type") == "ai" and not m.get("data", {}).get("tool_calls")]
    question, reply = human[-1] if human else "", replies[-1] if replies else ""
    if state.get("input_handled") or state.get("intake_action") not in (None, "proceed"):
        return None
    if "medical" in str(state.get("guardrail_feedback", "")).lower():
        return None
    if "lookup_questions" in state:
        gap_ids = []
        for entry in state.get("unanswered_lookup_questions") or []:
            item = entry["question"]
            query = item["query"]
            if RESTRICTED.search(query):
                continue
            lookups = entry["lookups"]
            topic = item["kind"]
            if topic == "policy":
                topic = lookups[-1]["args"]["topic"] if lookups else item["topic"]
            gap_ids.append(_record(state, payload, store, query, reply, topic, entry["kind"], lookups))
        return gap_ids or None
    if not isinstance(question, str) or not isinstance(reply, str) or not ABSTAIN.search(reply) or RESTRICTED.search(question):
        return None
    calls = {call.get("id"): call for call in payload.get("tool_calls", [])}
    policies = []
    for item in payload.get("tool_results", []):
        if item.get("name") == "policy.lookup":
            call = calls.get(item.get("tool_call_id"), {})
            args = call.get("args", {})
            if args.get("topic") in TOPICS:
                policies.append({"args": args, "result": item.get("result")})
    # Require an actual public knowledge lookup; identity/price/stock failures are not KB gaps.
    if not policies:
        return None
    results = [p["result"] for p in policies]
    technical = any(not isinstance(r, dict) or r.get("status") in {"error", "unavailable", "system_error"} for r in results)
    has_sections = any(isinstance(r, dict) and r.get("sections") for r in results)
    kind = "technical_error" if technical else "retrieval_review" if has_sections else "missing_knowledge"
    return _record(state, payload, store, question, reply, policies[-1]["args"]["topic"], kind, policies)


def _record(state, payload, store, question, reply, topic, kind, lookups):
    private = sensitive_values(payload.get("identity", {}))
    sanitize = lambda value: mask_known(value, private)
    from vectoriis.eval.context import scope
    from vectoriis.agent.runtime import current_turn
    current = scope.get()
    runtime = current_turn.get()
    metadata = runtime.eval_metadata if runtime else {}
    identity = payload.get("identity") or {}
    customer_id = identity.get("customer_id") or state.get("customer_id")
    observation = sanitize({"session_ref": state["session_id"], "turn_ref": state["turn_id"],
                            "question": question, "reply": reply, "lookups": lookups,
                            "kind": kind, "source": "evaluation_execution" if current else "conversation",
                            "at": payload.get("created_at"), "outcome": state.get("session_outcome")})
    # Keep call attribution without copying names or phone numbers into the gap ledger.
    observation["call_context"] = {
        "customer_ref": "KH-" + hashlib.sha256(str(customer_id).encode()).hexdigest()[:12].upper() if customer_id else None,
        "channel": sanitize(identity.get("channel")),
        "turn_number": state.get("turn_number"),
        **sanitize({key: metadata[key] for key in ("scenario_id", "run_id", "config", "call", "turn") if key in metadata}),
    }
    # Session/turn IDs are operational references, not customer identifiers.
    return (store or GapStore()).record(sanitize(question), topic, kind, observation)


def record_outcome(session_id, outcome, store=None):
    store = store or GapStore()
    if not store.exists():
        return
    for gap in store.list():
        if any(o["session_ref"] == session_id for o in gap["observations"]):
            store.feedback(gap["id"], "outcome", session_id, {"outcome": outcome})
