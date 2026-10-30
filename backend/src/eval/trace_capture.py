"""Build trace evidence from one completed application-service invocation."""
from __future__ import annotations

from src.eval.context import scope
from src.eval.trace_export import prepare_trace, sensitive_values
from src.eval.trace_extractors import extract_claims, extract_facts_used, extract_questions
from src.eval.service import digest


def capture_turn(state: dict, metadata: dict, started_ns: int | None, ended_ns: int, brief_latency_ms=None, customer_text: str | None = None) -> tuple[dict, dict]:
    from src.api.routers.graph_runner import response_from_graph
    from src.graph.nodes.persistence_nodes import _current_turn_messages, _tool_calls, _tool_results
    from src.memory.working.postgres_store import get_postgres_memory_store
    required = ("run_id", "config", "scenario_id", "call", "turn")
    if any(not metadata.get(key) for key in required):
        raise ValueError("Evaluation metadata is incomplete")
    if started_ns is None:
        raise ValueError("Request monotonic start timestamp is missing")
    messages = _current_turn_messages(state.get("messages", []))
    if customer_text is None:
        customer_text = next((str(message.content) for message in messages if getattr(message, "type", None) == "human"), "")
    reply = response_from_graph(state)["reply"]
    current = scope.get()
    from src.graph.runtime import current_turn
    runtime = current_turn.get()
    if current or runtime:
        calls = [dict(item) for item in (current.executed_tools if current else runtime.executed_tools)]
        if state.get("session_ended") and (not state.get("finalized") or state.get("persistence_warning")):
            raise ValueError("Session finalization/profile commit is incomplete")
    else:
        results = {item.get("tool_call_id"): item.get("result") for item in _tool_results(messages)}
        calls = [{"name": call.get("name"), "args": call.get("args") or {},
                  "result": results.get(call.get("id"))} for call in _tool_calls(messages)]
    brief = state.get("call_brief") or {}
    if current and brief.get("memory_status") in {"partial", "error"}:
        raise ValueError("Call Brief or authoritative memory reads are incomplete")
    writes = []
    if state.get("session_ended"):
        for fact in get_postgres_memory_store().committed_facts_for_session(state["session_id"]):
            writes.append({key: fact[key] for key in ("key", "value", "customer_id", "op")})
            writes[-1]["source"] = f"{metadata['call']}#turn{fact['turn']}"
    total_ms = max(0, (ended_ns - started_ns) // 1_000_000)
    from src.graph.evidence import reusable_evidence
    reused = [entry for entry in reusable_evidence(state) if entry["source_turn_id"] != state.get("turn_id")]
    extraction_calls = calls + [{"name": entry["name"], "args": entry["args"], "result": entry["result"]} for entry in reused]
    ttft_ms = max(0, ((runtime.first_answer_ns if runtime and runtime.first_answer_ns else ended_ns) - started_ns) // 1_000_000)
    row = {
        **{key: metadata[key] for key in required},
        "customer_text": customer_text, "agent_text": reply,
        "questions": extract_questions(reply), "claims": extract_claims(reply, extraction_calls),
        "facts_used": extract_facts_used(reply, extraction_calls, {"facts_available_for_trace": state.get("facts_available_for_trace") or {}}),
        "tool_calls": calls, "memory_writes": writes,
        "latency": {"ttft_ms": int(ttft_ms), "total_ms": int(total_ms)},
        "customer_input_mode": metadata.get("customer_input_mode", "clean"),
    }
    if metadata["call"] in {"call_2", "call_3"} and metadata["turn"] == 1:
        row["call_brief_latency_ms"] = brief_latency_ms if brief_latency_ms is not None else state.get("call_brief_latency_ms")
    pii = state.get("customer_info") or {}
    known_pii = sensitive_values([pii, brief, calls, current.identity_metadata if current else {}])
    known_pii.update(term for term in (pii.get("name"), brief.get("customer_name"), state.get("customer_id")) if term)
    row = prepare_trace(row, memory_expected=bool(metadata.get("memory_expectation")),
                        pii_values=sorted(known_pii, key=len, reverse=True))
    sources = brief.get("memory_sources") or {}
    stored_names = []
    if current:
        from sqlalchemy import text
        with get_postgres_memory_store().engine.connect() as connection:
            stored_names = list(connection.execute(text(
                "SELECT tool_name FROM tool_calls WHERE turn_id=:id"
            ), {"id": state["turn_id"]}).scalars())
    evidence = {
        "graph_completed": True, "session_id": state.get("session_id"),
        "response_mode": "verified_segments" if runtime and runtime.on_segment and state.get("controlled_answer") else "buffered",
        "cache_hits": runtime.cache_hits if runtime else 0,
        "planner_steps": runtime.planner_steps if runtime else None,
        "phase_latency_ms": runtime.phases if runtime else {},
        "provider_events": runtime.provider_events if runtime else [],
        "database_metrics": runtime.database_metrics if runtime else {},
        "database_metrics_scope": "request_through_trace_verification",
        "completion_status": "incomplete" if runtime and (runtime.incomplete_reason or runtime.infrastructure_errors) else "completed",
        "error_code": runtime.incomplete_reason if runtime else None,
        "reused_tool_evidence": reused,
        "finalized": bool(state.get("finalized")),
        "prior_episode_session_ids": sources.get("episodes") or [],
        "profile_source_session_ids": sorted({item.get("session_id") for item in (sources.get("profile_facts") or {}).values() if item.get("session_id")}),
        "profile_fact_keys": sorted((sources.get("profile_facts") or {}).keys()),
        "current_session_turn_ids": sources.get("working_events") or [],
        "executed_tool_count": len(calls), "committed_fact_count": len(writes),
        "models_observed": sorted({str((getattr(message, "response_metadata", {}) or {}).get("model_name"))
                                   for message in messages if (getattr(message, "response_metadata", {}) or {}).get("model_name")}),
        "memory_mode": current.config if current else "full",
        "call_brief_status": brief.get("memory_status") if brief else "not_built",
        "customer_fingerprint": digest(state.get("customer_id")),
        "customer_input_sha256": digest(customer_text), "response_text_sha256": digest(reply),
        "tool_calls_sha256": digest(row["tool_calls"]),
        "tools_match_database": sorted(stored_names) == sorted(item["name"] for item in calls) if current else None,
        "infrastructure_errors": (runtime.infrastructure_errors if runtime else []) + (["identity_resolution"] if state.get("identity_status") == "system_error" else []) + [item["name"] for item in calls if isinstance(item.get("result"), dict) and
                                  (item["result"].get("status") in {"unavailable", "system_error"} or str(item["result"].get("error") or "").startswith(("database_write_failed", "service_unavailable")))],
    }
    if current and current.config == "baseline_no_memory" and (evidence["prior_episode_session_ids"] or evidence["profile_fact_keys"]):
        raise ValueError("Baseline loaded cross-session memory")
    from src.eval.trace_export import mask
    evidence["provider_events"] = mask(evidence["provider_events"])
    evidence["reused_tool_evidence"] = mask(evidence["reused_tool_evidence"])
    return row, evidence
