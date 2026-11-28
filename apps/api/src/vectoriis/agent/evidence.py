"""Session-local business evidence with explicit freshness and dependencies."""
from __future__ import annotations

import time
import os
from copy import deepcopy

from vectoriis.agent.runtime import current_turn, invocation_key, json_result

REUSABLE = {"catalog.search", "pricing.get_quote", "pricing.quote_order", "inventory.check", "policy.lookup"}


def dependencies(state):
    context = state.get("current_call_context") or {}
    slots = context.get("slots") or {}
    return invocation_key("conditions", {"selection": context.get("selected_sku"),
        **{key: slots.get(key) for key in ("quantity", "address", "payment", "region", "cart")}})


def _active_budget(state):
    slot = ((state.get("current_call_context") or {}).get("slots") or {}).get("budget_vnd") or {}
    if not isinstance(slot, dict) or slot.get("status") != "active":
        return None
    value = slot.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _search_matches_budget(name, args, budget):
    """A browse search is current only when its price cap is the stated budget."""
    if name != "catalog.search" or budget is None or (args or {}).get("sku"):
        return True
    cap = (args or {}).get("max_price_vnd")
    return isinstance(cap, (int, float)) and not isinstance(cap, bool) and int(cap) == budget


def evidence_key(name, args, state):
    values = {key: value for key, value in args.items() if value is not None and value is not False}
    if name == "pricing.get_quote":
        values.setdefault("qty", 1)
        phone = (state.get("customer_info") or {}).get("phone")
        if phone:
            values.setdefault("customer_phone", phone)
    return invocation_key(name, values)


def collect_evidence(state):
    runtime = current_turn.get()
    on = runtime.call_date if runtime else (state.get("customer_info") or {}).get("call_date") or (state.get("current_call_context") or {}).get("call_date")
    now = time.time()
    conditions = dependencies(state)
    budget = _active_budget(state)
    entries = {}
    for entry in state.get("tool_evidence") or []:
        if entry.get("name") == "policy.lookup":
            from vectoriis.modules.knowledge.gaps.store import GapStore
            if (entry.get("result") or {}).get("knowledge_gap_sha256") != GapStore().snapshot():
                continue
        if entry.get("session_id") != state.get("session_id") or entry.get("customer_id") != state.get("customer_id") or entry.get("on") != on:
            continue
        ttl = float(os.getenv("GRAPH_EVIDENCE_TTL_SECONDS", "300"))
        if now - entry.get("observed_at", 0) > ttl:
            continue
        if entry["name"] in {"pricing.get_quote", "pricing.quote_order", "inventory.check"} and entry.get("conditions") != conditions:
            continue
        if not _search_matches_budget(entry["name"], entry.get("args") or {}, budget):
            continue
        entries[evidence_key(entry["name"], entry["args"], state)] = entry

    calls = {}
    current = []
    messages = state.get("messages") or []
    latest = next((i for i in range(len(messages) - 1, -1, -1) if getattr(messages[i], "type", None) == "human"), 0)
    for message in messages[latest:]:
        for call in getattr(message, "tool_calls", []) or []:
            calls[call["id"]] = call
        if getattr(message, "type", None) == "tool":
            call = calls.get(message.tool_call_id, {})
            current.append({"name": message.name, "args": call.get("args") or {}, "result": json_result(message)})
    if runtime is None:
        for sku, tools in (state.get("call_brief") or {}).get("current_verifications", {}).items():
            for name, result in tools.items():
                current.append({"name": name, "args": {"sku": sku, "on": on}, "result": result})
    if runtime:
        current.extend({**item, "_observed": True} for item in runtime.executed_tools)
    for item in current:
        name, result = item.get("name"), item.get("result")
        if not isinstance(result, dict):
            continue
        args = deepcopy(item.get("args") or {})
        if name in REUSABLE:
            args["on"] = on
        if name == "pricing.get_quote":
            args.setdefault("qty", 1)
        if not _search_matches_budget(name, args, budget):
            continue
        key = evidence_key(name, args, state)
        if result.get("error") or result.get("status") in {"blocked", "unavailable", "system_error"}:
            # A failed refresh cannot revive an older successful result for this SKU.
            entries = {k: v for k, v in entries.items() if not (v["name"] == name and v["args"].get("sku") == args.get("sku"))}
            continue
        if key in entries and entries[key]["result"] == result and not item.get("_observed"):
            continue
        entries[key] = {"name": name, "args": args, "result": deepcopy(result), "on": on,
                        "session_id": state.get("session_id"), "customer_id": state.get("customer_id"),
                        "source_turn_id": state.get("turn_id"), "observed_at": now, "conditions": conditions}
    return list(entries.values())[-32:]


def reusable_evidence(state):
    return [entry for entry in collect_evidence(state) if entry["name"] in REUSABLE]


class MissingEvidence(ValueError):
    def __init__(self, message, tool, sku=None):
        super().__init__(message)
        self.details = {"code": "missing_evidence", "tool": tool, "sku": sku,
                        "action": "Return to plan_step; the LLM must choose the required verification tool"}
