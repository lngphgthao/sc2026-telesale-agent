"""Execute LLM-selected tools with validation, bounded parallel reads and replay safety."""
from __future__ import annotations

import json
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

from langchain_core.messages import ToolMessage

from src.graph.runtime import current_turn, invocation_key, json_result

READ_TOOLS = {"crm.get_customer", "catalog.search", "pricing.get_quote", "inventory.check", "order.status", "memory.read", "policy.lookup"}
WRITE_TOOLS = {"order.create", "order.update", "schedule.callback", "handoff.transfer", "privacy.request_deletion"}


def norm(text):
    text = unicodedata.normalize("NFKD", str(text)).casefold().replace("đ", "d")
    return "".join(c for c in text if not unicodedata.combining(c))


def purchase_confirmed(text):
    value = norm(text)
    if re.search(r"(?:chua|khong|dung)\s+(?:mua|dat|chot|len don)|(?:co the|duoc khong|gia bao nhieu)", value):
        return False
    return bool(re.search(r"len don|chot don|dat (?:hang|mua|don)|mua .{0,45}(?:nhe|nha|di|cho)|dong y .{0,30}(?:mua|dat)|lam thu tuc|doi .{0,35}(?:cho|nhe|giup)|huy .{0,35}(?:don|giup)", value))


def _error(code, **details):
    return {"status": "blocked", "error": code, **details}


def prepare_args(tool, args, state):
    runtime = current_turn.get()
    args = runtime.vault.decode(args) if runtime else dict(args)
    fields = getattr(getattr(tool, "args_schema", None), "model_fields", {})
    identity = state.get("customer_info") or {}
    brief = state.get("call_brief") or {}
    on = (runtime.call_date if runtime else identity.get("call_date"))
    if "on" in fields and on:
        args["on"] = on
    if "customer_phone" in fields and not args.get("customer_phone"):
        args["customer_phone"] = identity.get("phone") or brief.get("customer_phone")
    if "customer_id" in fields and state.get("customer_id"):
        if args.get("customer_id") not in (None, state["customer_id"]):
            raise ValueError("customer_id conflicts with the resolved identity")
        args["customer_id"] = state["customer_id"]
    if "provenance_session_id" in fields:
        if args.get("provenance_session_id") not in (None, state.get("session_id")):
            raise ValueError("Memory provenance must belong to the current session")
        args["provenance_session_id"] = state.get("session_id")
    if tool.name == "catalog.search":
        if not any(args.get(key) for key in ("query", "sku", "category")):
            raise ValueError("catalog.search requires query, sku or category; filters alone are not a search target")
        if args.get("category"):
            from src.tools.policy_tools import catalog_categories
            categories = catalog_categories()
            actual = next((item for item in categories if norm(item) == norm(args["category"])), None)
            if actual:
                args["category"] = actual
            elif args.get("query"):
                args["category"] = None
            else:
                args["query"], args["category"] = args["category"], None
    if tool.name == "schedule.callback":
        relative = (state.get("current_call_context") or {}).get("relative_time") or {}
        if relative.get("needs_time_confirmation"):
            raise ValueError("The customer supplied a day/part of day but no exact time; ask for the time")
        if relative.get("datetime"):
            args["callback_at"] = relative["datetime"]
    if "customer_phone" in fields and identity.get("phone") and args.get("customer_phone") != identity["phone"]:
        raise ValueError("The tool phone does not match the resolved customer")
    schema = getattr(tool, "args_schema", None)
    if tool.name == "pricing.get_quote" and not args.get("qty"):
        args["qty"] = 1
    if schema:
        args = schema.model_validate(args).model_dump()
    return args


def invoke_checked(tool, args, state):
    runtime = current_turn.get()
    if runtime:
        runtime.state = state
    try:
        args = prepare_args(tool, dict(args), state)
    except (ValueError, TypeError) as error:
        return _error("invalid_tool_arguments", detail=str(error), tool=tool.name)
    name = tool.name
    if state.get("needs_identity") and name not in {"catalog.search", "inventory.check", "policy.lookup", "handoff.transfer"}:
        return _error("identity_required", missing=state.get("missing_identity_fields") or ["phone", "name"])
    if runtime and args.get("order_id") and name in {"order.status", "order.update", "policy.lookup"}:
        from src.memory.working.postgres_store import get_postgres_memory_store
        from sqlalchemy import text
        with get_postgres_memory_store().engine.connect() as connection:
            owner = connection.execute(text("SELECT customer_id FROM orders WHERE order_id=:id"), {"id": args["order_id"]}).scalar_one_or_none()
        if owner != state.get("customer_id"):
            return _error("order_identity_mismatch")
    if name in {"order.create", "order.update"} and not purchase_confirmed(runtime.customer_text if runtime else (state.get("current_call_context") or {}).get("original_text", "")):
        return _error("customer_confirmation_required")
    if name == "order.create" and (state.get("current_call_context") or {}).get("selected_sku") != args.get("sku"):
        return _error("product_selection_required", detail="Ask which product the customer selected; do not infer a choice from several recommendations")
    if name == "memory.write":
        key, value = args.get("key"), args.get("value")
        if key not in {"room_area_m2", "budget_vnd", "has_children", "blocker", "size", "color", "preferred_category", "address", "recipient_name", "callback_time"}:
            return _error("unsupported_profile_slot", key=key)
        slots = (state.get("current_call_context") or {}).get("slots", {})
        slot = slots.get(key)
        evidence = norm((state.get("current_call_context") or {}).get("original_text", ""))
        if not (slot and slot.get("value") == value) and not (isinstance(value, str) and len(value.strip()) >= 3 and norm(value) in evidence):
            return _error("memory_requires_customer_evidence", key=key)
    if runtime and runtime.remaining() <= 0:
        return _error("turn_deadline_exceeded")
    if not runtime:
        return json_result(tool.invoke(args))
    key = invocation_key(name, args)
    with runtime.key_lock(key):
        if name in READ_TOOLS:
            from src.graph.evidence import reusable_evidence
            previous = next((entry for entry in reversed(reusable_evidence(state))
                             if entry["name"] == name and invocation_key(name, entry["args"]) == key), None)
            if previous is not None:
                runtime.cache_hits += 1
                return previous["result"]
        cache = runtime.read_results if name in READ_TOOLS else runtime.write_results
        if key in cache:
            runtime.cache_hits += 1
            return cache[key]
        if len(runtime.executed_tools) >= 16:
            return _error("tool_budget_exceeded")
        effect = name in WRITE_TOOLS
        store = None
        if effect:
            from src.memory.working.postgres_store import get_postgres_memory_store
            store = get_postgres_memory_store()
            cached = store.claim_tool_effect(runtime.turn_id, key, name)
            if cached is not None:
                return cached
            if "idempotency_key" in getattr(tool.args_schema, "model_fields", {}):
                args["idempotency_key"] = "graph:" + runtime.turn_id + ":" + key
        try:
            result = json_result(tool.invoke(args))
        except Exception as error:
            if store:
                store.finish_tool_effect(runtime.turn_id, key, None, "indeterminate")
            return _error("tool_execution_failed", tool=name, detail=type(error).__name__, retryable=name in READ_TOOLS)
        if store:
            uncertain = isinstance(result, dict) and (result.get("status") == "system_error" or str(result.get("error") or "").startswith("database_write_failed"))
            store.finish_tool_effect(runtime.turn_id, key, result, "indeterminate" if uncertain else "completed")
        cache[key] = result
        return result


def validate_tool_calls_node(state):
    """The LLM retains its tool choices; violations return ToolMessages to it."""
    from src.mcp_servers import graph_tools
    known = {tool.name: tool for tool in graph_tools()}
    issues = []
    for call in getattr(state.get("messages", [])[-1], "tool_calls", []) or []:
        if call["name"] not in known:
            issues.append({"id": call["id"], "error": "unknown_tool"})
    return {"tool_validation_errors": issues}


def execute_tools_node(state):
    from src.mcp_servers import graph_tools
    known = {tool.name: tool for tool in graph_tools()}
    calls = state["messages"][-1].tool_calls
    results = [None] * len(calls)

    def execute(index, call):
        tool = known.get(call["name"])
        result = invoke_checked(tool, call.get("args") or {}, state) if tool else _error("unknown_tool", tool=call["name"])
        results[index] = ToolMessage(content=json.dumps(result, ensure_ascii=False, default=str), name=call["name"], tool_call_id=call["id"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = []
        for index, call in enumerate(calls):
            if call["name"] in READ_TOOLS:
                context = copy_context()
                pending.append(pool.submit(context.run, execute, index, call))
            else:
                for task in pending:
                    task.result()
                pending.clear()
                execute(index, call)
        for task in pending:
            task.result()
    from src.graph.evidence import reusable_evidence
    return {"messages": results, "tool_evidence": reusable_evidence(state)}
