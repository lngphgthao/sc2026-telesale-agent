"""Build trace evidence from one completed application-service invocation."""
from __future__ import annotations

import re
import time

from vectoriis.agent.timing import timed
from vectoriis.eval.context import scope
from vectoriis.eval.trace_export import prepare_trace, sensitive_values, mask_known, mask as mask_text
from vectoriis.eval.trace_extractors import extract_claims, extract_facts_used, extract_questions
from vectoriis.eval.service import digest


def _agent_flags() -> dict:
    """Which experimental agents ran: a run's diagnostics must say what was measured."""
    from vectoriis.agent import planners, qa_agent
    return {"specialized_planners": planners.enabled(), "qa_agent": qa_agent.enabled()}


def memory_writes_from_calls(calls, source: str) -> list:
    """Facts this turn's memory.write accepted or queued. Not the later profile commit."""
    writes = []
    for call in calls or []:
        if call.get("name") != "memory.write":
            continue
        result = call.get("result") if isinstance(call.get("result"), dict) else {}
        if result.get("status") not in {"accepted", "queued_for_session_commit"}:
            continue
        args = call.get("args") or {}
        key = args.get("key") or result.get("key")
        if not isinstance(key, str) or not key.strip():
            continue
        if "value" in args:
            value = args["value"]
        elif "value" in result:
            value = result["value"]
        else:
            continue
        op = args.get("op") or result.get("op") or "set"
        if op not in {"set", "supersede", "delete"}:
            op = "set"
        writes.append({
            "key": key,
            "value": value,
            "op": op,
            "customer_id": result.get("customer_id") or args.get("customer_id"),
            "source": source,
        })
    return writes


def tool_failures(calls):
    failures = []
    for call in calls:
        result = call.get("result")
        if not isinstance(result, dict):
            continue
        code = str(result.get("error") or result.get("error_code") or "")
        status = result.get("status")
        if not code and status not in {"error", "rejected", "unavailable", "system_error", "blocked"}:
            continue
        infrastructure = status == "system_error" or bool(re.search(r"database_|service_unavailable|supabase_unavailable|timeout|connection|tool_execution_failed|not migrated|verification_unavailable", code, re.I))
        failures.append({"tool": call["name"], "code": code or status,
                         "category": "infrastructure" if infrastructure else "business"})
    return failures


@timed("capture_turn")
def capture_turn(state: dict, metadata: dict, started_ns: int | None, ended_ns: int, brief_latency_ms=None, customer_text: str | None = None) -> tuple[dict | None, dict]:
    from vectoriis.api.routers.graph_runner import response_from_graph
    from vectoriis.agent.nodes.persistence_nodes import _current_turn_messages, _tool_calls, _tool_results
    from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store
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
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    export_errors = []
    functional_issues = []
    from vectoriis.agent.tool_observer import _normalize_order_args

    if current or runtime:
        calls = [dict(item) for item in (current.executed_tools if current else runtime.executed_tools)]
        for call in calls:
            args = call.get("args")
            if isinstance(args, dict):
                _normalize_order_args(str(call.get("name") or ""), args)
        if state.get("session_ended") and (not state.get("finalized") or state.get("persistence_warning")):
            functional_issues.append("Session finalization/profile commit is incomplete")
    else:
        results = {item.get("tool_call_id"): item.get("result") for item in _tool_results(messages)}
        calls = [{"name": call.get("name"), "args": call.get("args") or {},
                  "result": results.get(call.get("id"))} for call in _tool_calls(messages)]
    brief = state.get("call_brief") or {}
    if current and brief.get("memory_status") in {"partial", "error"}:
        functional_issues.append("Call Brief or authoritative memory reads are incomplete")
    writes = memory_writes_from_calls(calls, f"{metadata['call']}#turn{metadata['turn']}")
    total_ms = max(0, (ended_ns - started_ns) // 1_000_000)
    from vectoriis.agent.evidence import reusable_evidence
    reused = [entry for entry in reusable_evidence(state) if entry["source_turn_id"] != state.get("turn_id")]
    extraction_calls = calls + [{"name": entry["name"], "args": entry["args"], "result": entry["result"]} for entry in reused]
    # TTFT is the opening line or the first model token, whichever comes first. The reply
    # itself stays buffered until review; its release time is total, not TTFT.
    token_ns = runtime.first_token_ns if runtime and runtime.first_token_ns else None
    if token_ns is None and runtime and runtime.first_answer_ns:
        token_ns = runtime.first_answer_ns
    if token_ns is None:
        token_ns = ended_ns
    if runtime and runtime.ack_ns:
        token_ns = min(token_ns, runtime.ack_ns)
    ttft_ms = max(0, (token_ns - started_ns) // 1_000_000)
    extraction_started = time.perf_counter_ns()
    fact_calls = calls or _tool_calls(messages)
    labels = {}
    for field, extractor, arguments in (
        ("questions", extract_questions, (reply,)),
        ("claims", extract_claims, (reply, extraction_calls)),
        ("facts_used", extract_facts_used, (reply, fact_calls, {"facts_available_for_trace": state.get("facts_available_for_trace") or {}})),
    ):
        try:
            labels[field] = extractor(*arguments)
        except Exception as error:
            labels[field] = None
            export_errors.append({"field": field, "type": type(error).__name__})
    extractor_ms = (time.perf_counter_ns() - extraction_started) / 1_000_000
    row = {
        **{key: metadata[key] for key in required},
        "customer_text": customer_text, "agent_text": reply,
        **labels,
        "tool_calls": calls, "memory_writes": writes,
        "latency": {"ttft_ms": int(ttft_ms), "total_ms": int(total_ms)},
        "customer_input_mode": metadata.get("customer_input_mode", "clean"),
    }
    if metadata["call"] in {"call_2", "call_3"} and metadata["turn"] == 1:
        row["call_brief_latency_ms"] = (brief_latency_ms if brief_latency_ms is not None else state.get("call_brief_latency_ms")) if brief else None
    pii = state.get("customer_info") or {}
    known_pii = sensitive_values([pii, brief, calls, current.identity_metadata if current else {}])
    known_pii.update(term for term in (pii.get("name"), brief.get("customer_name"), state.get("customer_id")) if term)
    execution_record = mask_known(row, known_pii)
    if not export_errors:
        try:
            row = prepare_trace(row, memory_expected=bool(metadata.get("memory_expectation")), pii_values=known_pii)
        except Exception as error:
            export_errors.append({"field": "schema_or_masking", "type": type(error).__name__})
    if export_errors:
        row = None
    sources = brief.get("memory_sources") or {}
    stored_names = []
    if current:
        from sqlalchemy import text
        try:
            with get_postgres_memory_store().engine.connect() as connection:
                stored_names = list(connection.execute(text(
                    "SELECT tool_name FROM tool_calls WHERE turn_id=:id"
                ), {"id": state["turn_id"]}).scalars())
        except Exception as error:
            stored_names = None
            export_errors.append({"field": "tool_database_verification", "type": type(error).__name__})
    from vectoriis.modules.knowledge.gaps.store import GapStore
    evidence = {
        "knowledge_gap_sha256": GapStore().snapshot(),
        "timing_protocol_version": 2,
        "reply_source": state.get("reply_source"),
        "output_review_passed": bool(state.get("output_valid")),
        "output_review_method": state.get("output_review_method"),
        "graph_completed": True, "session_id": state.get("session_id"),
        "identity_resolution": {"status": state.get("identity_status"),
                                "resolved": bool(state.get("customer_id")) and state.get("identity_status") == "resolved",
                                "different_caller_declared": bool(re.search(r"(?:không|ko|khong).{0,8}phải.{0,18}(?:người|nguoi).{0,20}(?:trước|truoc)", customer_text, re.I))},
        "response_mode": "buffered",
        "cache_hits": runtime.cache_hits if runtime else 0,
        "planner_steps": runtime.planner_steps if runtime else None,
        "repair_steps": runtime.repair_steps if runtime else None,
        "guardrail_feedback_history": list(runtime.guardrail_feedback_history) if runtime else [],
        "final_guardrail_feedback": state.get("guardrail_feedback"),
        "prefetch": dict(runtime.prefetch) if runtime else {},
        "router_decision": dict(runtime.router_decision) if runtime else {},
        "qa_agent": dict(runtime.qa_agent) if runtime else {},
        "agent_flags": _agent_flags(),
        "state_source": runtime.state_source if runtime else None,
        "ack_ms": max(0, (runtime.ack_ns - started_ns) // 1_000_000) if runtime and runtime.ack_ns else None,
        "ack_text": mask_text(runtime.ack_line) if runtime and runtime.ack_line else None,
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
        "executed_tool_count": len(calls), "committed_fact_count": len(writes) if writes is not None else None,
        "models_observed": sorted({str((getattr(message, "response_metadata", {}) or {}).get("model_name"))
                                   for message in messages if (getattr(message, "response_metadata", {}) or {}).get("model_name")}),
        "memory_mode": current.config if current else "full",
        "call_brief_status": brief.get("memory_status") if brief else "not_built",
        "call_brief_missing_reason": None if brief else "Identity unresolved or graph did not build a Call Brief",
        "functional_issues": functional_issues,
        "export_errors": export_errors,
        "extractor": {"version": "conservative-rules-v3", "metric_ready": False,
                      "status": "failed" if any(labels[k] is None for k in labels) else "requires_audit",
                      "postprocess_ms": extractor_ms,
                      "warnings": ["Question has no recognized slot"] if any(q["slot"] == "other" for q in labels.get("questions") or []) else []},
        "customer_fingerprint": digest(state["customer_id"]) if state.get("customer_id") else None,
        "customer_input_sha256": digest(customer_text), "response_text_sha256": digest(reply),
        "tool_calls_sha256": digest(row["tool_calls"]) if row else None,
        "tools_match_database": sorted(stored_names) == sorted(item["name"] for item in calls) if current and stored_names is not None else None,
        "tool_failures": tool_failures(calls),
        "infrastructure_errors": (runtime.infrastructure_errors if runtime else []) + (["identity_resolution"] if state.get("identity_status") == "system_error" else []) + [item["tool"] for item in tool_failures(calls) if item["category"] == "infrastructure"],
    }
    if current and current.config == "baseline_no_memory" and (evidence["prior_episode_session_ids"] or evidence["profile_fact_keys"]):
        evidence["functional_issues"].append("Baseline loaded cross-session memory")
    if row is None:
        evidence["execution_record"] = execution_record
    evidence["export_status"] = "failed" if row is None else "unverified" if export_errors else "completed"
    from vectoriis.eval.trace_export import mask
    evidence["provider_events"] = mask(evidence["provider_events"])
    evidence["reused_tool_evidence"] = mask(evidence["reused_tool_evidence"])
    return row, mask_known(evidence, known_pii)
