"""Execute LLM-selected tools with validation, bounded parallel reads and replay safety."""
from __future__ import annotations

import json
import os
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

from langchain_core.messages import ToolMessage

from vectoriis.agent.runtime import current_turn, invocation_key, json_result
from vectoriis.agent.timing import timed, timing_span

READ_TOOLS = {"crm.get_customer", "catalog.search", "pricing.get_quote", "pricing.quote_order", "inventory.check", "order.status", "memory.read", "policy.lookup"}
WRITE_TOOLS = {"order.create", "order.update", "schedule.callback", "handoff.transfer", "privacy.request_deletion"}


def norm(text):
    text = unicodedata.normalize("NFKD", str(text)).casefold().replace("đ", "d")
    return "".join(c for c in text if not unicodedata.combining(c))


_CATALOG_PRODUCTS = None
def catalog_products():
    global _CATALOG_PRODUCTS
    if _CATALOG_PRODUCTS is None:
        from vectoriis.paths import REPO_ROOT
        from pathlib import Path
        path = REPO_ROOT / "reference" / "catalog" / "products.json"
        try:
            with path.open(encoding="utf-8") as handle:
                _CATALOG_PRODUCTS = json.load(handle).get("products") or []
        except (OSError, ValueError):
            _CATALOG_PRODUCTS = []
    return _CATALOG_PRODUCTS


_GROUP_LABELS = {"me-be": "Mẹ và bé", "gia-dung": "Gia dụng", "thoi-trang": "Thời trang"}
_EXTRA_KINDS = re.compile(r"^(?:tui tru sua|mang loc thay the|bo loi loc thay the|tat the thao)\b")
_SHOP_CATALOG = None


def shop_catalog():
    """Product groups and kinds the shop sells, from the catalog file (no prices or stock).

    Lets the assistant answer "shop bán những gì / có dòng nào cho mẹ và bé" without a tool call.
    """
    global _SHOP_CATALOG
    if _SHOP_CATALOG is None:
        from vectoriis.agent.nodes.prefetch import _KIND_ANY, _fold
        groups = {}
        for item in catalog_products():
            name = str(item.get("name") or "")
            if not name or "NGỪNG BÁN" in name:
                continue
            folded = _fold(name)
            match = _KIND_ANY.match(folded) or _EXTRA_KINDS.match(folded)
            if not match:
                continue
            kind = " ".join(name.split()[:len(match.group(0).split())])
            top = str(item.get("category") or "").split("/")[0]
            kinds = groups.setdefault(_GROUP_LABELS.get(top, top), [])
            if kind not in kinds:
                kinds.append(kind)
        _SHOP_CATALOG = [{"group": group, "kinds": kinds} for group, kinds in groups.items()]
    return _SHOP_CATALOG


def named_catalog_product(text):
    spoken = norm(text)
    matches = [item for item in catalog_products() if item.get("name") and norm(item["name"]) in spoken]
    return matches[0] if len(matches) == 1 else None


def _quote_for(state, sku):
    from vectoriis.agent.evidence import collect_evidence
    if not sku:
        return None
    return next((entry["result"] for entry in reversed(collect_evidence(state))
                 if entry["name"] == "pricing.get_quote" and not entry["result"].get("error") and entry["result"].get("sku") == sku), None)


def _order_quote_missing(args, state):
    """order.create for one SKU needs a current pricing.get_quote of that SKU (or its parent).

    Without it the planner writes a null price, a historical price, or a price the customer
    asked for ("giá khuyến mãi hôm trước"). Lines come from pricing.quote_order and are
    checked by the tool itself.
    """
    from vectoriis.agent.evidence import collect_evidence
    if args.get("lines"):
        return None
    sku = str(args.get("sku") or "").strip()
    if not sku:
        return None
    for entry in collect_evidence(state):
        result = entry.get("result") or {}
        if entry["name"] != "pricing.get_quote" or result.get("error"):
            continue
        quoted = str(result.get("sku") or (entry.get("args") or {}).get("sku") or "")
        if quoted and (quoted == sku or sku.startswith(quoted + "-")):
            return None
    return _error(
        "quote_required", sku=sku,
        detail=("No current quote for this SKU in this call. Call pricing.get_quote and inventory.check "
                "for it, then call order.create with the quote final_price_vnd. A price the customer "
                "remembers or a historical price is not a quote. If the current price differs from the "
                "price the customer asked for, tell them the current price and ask them to confirm "
                "before order.create."))


def payment_from_quote(quote):
    if not isinstance(quote, dict):
        return None
    for promo in quote.get("applied_promos") or []:
        code = str(promo.get("promo_code") if isinstance(promo, dict) else promo)
        kind = str(promo.get("type") if isinstance(promo, dict) else "")
        if code == "COD-0" or kind == "freecod":
            return "COD"
    return None


def _catalog_product(sku):
    return next((item for item in catalog_products() if item.get("sku") == sku), None)


def promo_code_from_quote(quote):
    if not isinstance(quote, dict):
        return None
    for promo in quote.get("applied_promos") or []:
        code = promo.get("promo_code") if isinstance(promo, dict) else promo
        if code:
            return str(code)
    return None


def _bind_variant(args, state):
    """A parent SKU ordered although size and colour are known: order that variant, at its price.

    Returns the parent's quote so payment and promo code still come from it."""
    from vectoriis.agent.variants import known_variant, matching_variant
    sku = args.get("sku")
    product = None if args.get("lines") else _catalog_product(sku)
    if not product or not product.get("variants"):
        return None
    context = state.get("current_call_context") or {}
    brief = state.get("call_brief") or {}
    texts = [str(message.content) for message in state.get("messages") or []
             if getattr(message, "type", "") == "human"]
    variant = matching_variant(product, known_variant(texts, context.get("slots") or {},
                                                     brief.get("profile_facts") or {}))
    if not variant:
        return None
    quote = _quote_for(state, sku)
    final = (quote or {}).get("final_price_vnd")
    if isinstance(final, (int, float)) and args.get("price_vnd") in (None, 0, final):
        args["price_vnd"] = int(final) + int(variant.get("price_delta_vnd") or 0)
    args["sku"] = variant["variant_sku"]
    return quote


def _complete_order_args(args, state):
    context = state.get("current_call_context") or {}
    if not args.get("sku"):
        args["sku"] = context.get("selected_sku") or context.get("interested_sku")
    parent_quote = _bind_variant(args, state)
    quote = parent_quote or _quote_for(state, args.get("sku"))
    if quote and not args.get("price_vnd") and isinstance(quote.get("final_price_vnd"), (int, float)):
        args["price_vnd"] = int(quote["final_price_vnd"])
    if not args.get("payment"):
        slot = (context.get("slots") or {}).get("payment") or {}
        args["payment"] = payment_from_quote(quote) or (slot.get("value") if slot.get("status") == "active" else None)
        if not args.get("payment"):
            args.pop("payment", None)
    if not args.get("promo_code"):
        code = promo_code_from_quote(quote)
        if code:
            args["promo_code"] = code
    if not args.get("address"):
        address = (context.get("slots") or {}).get("address") or {}
        if address.get("status") == "active" and not address.get("requires_delivery_confirmation") and address.get("value"):
            args["address"] = address["value"]
    if not args.get("customer_id") and state.get("customer_id"):
        args["customer_id"] = state["customer_id"]
    return args


def _error(code, **details):
    return {"status": "blocked", "error": code, **details}


def _created_order(state: dict) -> dict | None:
    """Đơn đã tạo trong hội thoại này. Lượt sau không được insert thêm một đơn."""
    from langchain_core.messages import ToolMessage
    found = None
    for message in state.get("messages") or []:
        if not isinstance(message, ToolMessage) or message.name != "order.create":
            continue
        payload = json_result(message)
        if isinstance(payload, dict) and payload.get("order_id") and payload.get("status") == "created" and not payload.get("error"):
            found = payload
    return found


_VARIANT_ACTIONS = {"exchange_size", "exchange_product", "update_variant"}


def open_order_gaps(state: dict) -> dict | None:
    """The order created in this conversation and what it still lacks before it can ship.

    Replayed from this conversation's order.create / order.update calls, so the planner is told
    every turn instead of having to remember an address it never asked for.
    """
    from langchain_core.messages import AIMessage, ToolMessage
    calls, order = {}, None
    for message in state.get("messages") or []:
        if isinstance(message, AIMessage):
            calls.update({call["id"]: call for call in message.tool_calls or []})
            continue
        if not isinstance(message, ToolMessage) or message.name not in {"order.create", "order.update"}:
            continue
        result = json_result(message)
        args = (calls.get(message.tool_call_id) or {}).get("args") or {}
        if not isinstance(result, dict) or result.get("error"):
            continue
        if message.name == "order.create" and result.get("order_id") and result.get("status") == "created":
            order = {"order_id": result["order_id"], "sku": str(args.get("sku") or result.get("sku") or ""),
                     "address": args.get("address") or result.get("address")}
        elif (order and message.name == "order.update" and args.get("order_id") == order["order_id"]
              and result.get("status") in {"updated", "pickup_scheduled", "pending_inspection"}):
            if args.get("action") == "update_address" and args.get("address"):
                order["address"] = args["address"]
            elif args.get("action") in _VARIANT_ACTIONS and args.get("new_variant_sku"):
                order["sku"] = str(args["new_variant_sku"])
    if not order:
        return None
    missing = []
    parent = next((p for p in catalog_products() if p.get("sku") == order["sku"]), None)
    if parent and parent.get("variants"):
        missing.append("size_color")   # still the parent sku: no variant chosen yet
    if not order["address"]:
        missing.append("address")
    return {"order_id": order["order_id"], "missing": missing}


def prepare_args(tool, args, state):
    runtime = current_turn.get()
    args = runtime.vault.decode(args) if runtime else dict(args)
    def contains_dsml(value):
        if isinstance(value, str):
            return "dsml" in value.casefold() and ("<" in value or "｜" in value)
        if isinstance(value, dict):
            return any(contains_dsml(item) for item in value.values())
        if isinstance(value, (list, tuple)):
            return any(contains_dsml(item) for item in value)
        return False

    if contains_dsml(args):
        raise ValueError("Malformed DSML in tool arguments. Resend one tool call with separate JSON fields; do not include tool-call markup in any value.")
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
            from vectoriis.modules.commerce.repository import catalog_categories
            categories = catalog_categories()
            actual = next((item for item in categories if norm(item) == norm(args["category"])), None)
            if actual:
                args["category"] = actual
            elif args.get("query"):
                args["category"] = None
            else:
                args["query"], args["category"] = args["category"], None
    if tool.name == "order.create":
        args = _complete_order_args(args, state)
    if "customer_phone" in fields and identity.get("phone") and args.get("customer_phone") != identity["phone"]:
        raise ValueError("The tool phone does not match the resolved customer")
    schema = getattr(tool, "args_schema", None)
    if tool.name == "pricing.get_quote" and not args.get("qty"):
        args["qty"] = 1
    if schema:
        args = schema.model_validate(args).model_dump()
        # JSON-schema enum hints on string fields also need enforcement at the
        # execution boundary; direct legacy tool callers keep their error result.
        for key, specification in schema.model_json_schema().get("properties", {}).items():
            choices = specification.get("enum")
            if choices and key in args and args[key] not in choices:
                raise ValueError(f"{key} must be one of: {', '.join(map(str, choices))}")
    return args


def invoke_checked(tool, args: dict, state: dict) -> object:
    """Đo từng tool bằng tên cố định, kể cả lỗi nghiệp vụ và cache hit."""
    known = READ_TOOLS | WRITE_TOOLS | {"memory.write", "memory.close_episode"}
    name = tool.name if tool.name in known else "unknown"
    with timing_span(f"tool.{name}") as span:
        result = _invoke_checked(tool, args, state)
        if isinstance(result, dict) and (
            result.get("error")
            or result.get("status") in {"blocked", "error", "unavailable", "system_error", "forbidden", "rejected"}
        ):
            span["status"] = "error"
        return result


def _invoke_checked(tool, args: dict, state: dict) -> object:
    runtime = current_turn.get()
    if runtime:
        runtime.state = state
    try:
        args = prepare_args(tool, dict(args), state)
    except (ValueError, TypeError) as error:
        return _error("invalid_tool_arguments", detail=str(error), tool=tool.name)
    name = tool.name
    from vectoriis.agent.guardrails.lookup_gate import missing_lookup_identifier
    if missing_lookup_identifier(name, args, state):
        return _error("lookup_identifier_required", tool=name)
    if state.get("needs_identity") and name not in {"catalog.search", "inventory.check", "policy.lookup", "handoff.transfer"}:
        return _error("identity_required", missing=state.get("missing_identity_fields") or ["phone", "name"])
    from vectoriis.agent.guardrails.tool_gates import bind_policy_order, gate
    rejected = gate(name, args, state)
    if rejected:
        return rejected
    if name == "policy.lookup":
        args = bind_policy_order(args, state)
    if runtime and args.get("order_id") and name in {"order.status", "order.update", "policy.lookup"}:
        from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store
        from sqlalchemy import text
        try:
            with get_postgres_memory_store().engine.connect() as connection:
                owner = connection.execute(text("SELECT customer_id FROM orders WHERE order_id=:id"), {"id": args["order_id"]}).scalar_one_or_none()
        except Exception as error:
            return _error("order_ownership_verification_failed", tool=name, detail=type(error).__name__)
        if owner != state.get("customer_id"):
            return _error("order_identity_mismatch")
    if runtime and runtime.remaining() <= 0:
        return _error("turn_deadline_exceeded")
    if name == "schedule.callback" and not args.get("callback_at"):
        return json_result(_call_mcp(tool, args))
    if not runtime:
        return json_result(_call_mcp(tool, args))
    key = invocation_key(name, {"session_id": runtime.session_id}) if name == "handoff.transfer" else invocation_key(name, args)
    effect_turn_id = runtime.turn_id
    if name == "handoff.transfer" and "-T" in runtime.turn_id:
        effect_turn_id = runtime.turn_id.rsplit("-T", 1)[0] + "-T001"
    with runtime.key_lock(key):
        if name == "crm.get_customer":
            lookup = (state.get("current_call_context") or {}).get("_identity_lookup") or {}
            prior_args, prior_result = lookup.get("args") or {}, lookup.get("result") or {}
            if (prior_result.get("customer_id") == state.get("customer_id") and prior_result.get("found")
                    and any(args.get(field) for field in ("phone", "zalo_id", "fb_id", "email"))
                    and all(not value or value == prior_args.get(field) or field == "name" and value == prior_result.get("name") for field, value in args.items() if field != "on")):
                runtime.cache_hits += 1
                with timing_span("tool.cache_hit"):
                    return prior_result
        if name in READ_TOOLS and not (state.get("lookup_questions") and name in {
            "policy.lookup", "pricing.get_quote", "inventory.check", "order.status"
        }):
            from vectoriis.agent.evidence import reusable_evidence
            previous = next((entry for entry in reversed(reusable_evidence(state))
                             if entry["name"] == name and invocation_key(name, entry["args"]) == key), None)
            if previous is not None:
                runtime.cache_hits += 1
                with timing_span("tool.cache_hit"):
                    return previous["result"]
        cache = runtime.read_results if name in READ_TOOLS else runtime.write_results
        if key in cache:
            runtime.cache_hits += 1
            with timing_span("tool.cache_hit"):
                return cache[key]
        if len(runtime.executed_tools) >= 16:
            return _error("tool_budget_exceeded")
        effect = name in WRITE_TOOLS
        store = None
        if effect:
            from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store
            store = get_postgres_memory_store()
            if name == "order.create" and runtime.order_price_mismatch:
                return runtime.order_price_mismatch
            prior_order = _created_order(state) or runtime.created_order
            if name == "order.create" and prior_order:
                return {**prior_order, "status": "created", "error": None, "replayed": True}
            if name == "order.create":
                missing_quote = _order_quote_missing(args, state)
                if missing_quote:
                    return missing_quote
            cached = store.claim_tool_effect(effect_turn_id, key, name)
            if cached is not None:
                with timing_span("tool.replay"):
                    return cached
            if "idempotency_key" in getattr(tool.args_schema, "model_fields", {}):
                # Cùng tham số trong một session phải trúng một đơn, kể cả lượt đóng.
                scope = runtime.session_id or runtime.turn_id
                args["idempotency_key"] = "graph:" + scope + ":" + key
        try:
            result = json_result(_call_mcp(tool, args))
        except Exception as error:
            if store:
                store.finish_tool_effect(effect_turn_id, key, None, "indeterminate")
            return _error("tool_execution_failed", tool=name, detail=type(error).__name__, retryable=name in READ_TOOLS)
        if store:
            uncertain = isinstance(result, dict) and (result.get("status") == "system_error" or str(result.get("error") or "").startswith("database_write_failed"))
            store.finish_tool_effect(effect_turn_id, key, result, "indeterminate" if uncertain else "completed")
        if name == "order.create" and isinstance(result, dict):
            if result.get("order_id") and result.get("status") == "created" and not result.get("error"):
                runtime.created_order = result
            elif result.get("error") == "price_mismatch":
                runtime.order_price_mismatch = result
        cache[key] = result
        return result


@timed("mcp.call")
def _call_mcp(tool, args: dict):
    """Registered shop tools go through their MCP server. A test double stays local."""
    from vectoriis.integrations.mcp import call_mcp_tool, registered_tool

    if registered_tool(tool.name) is tool:
        return call_mcp_tool(tool.name, args)
    return tool.invoke(args)


def validate_tool_calls_node(state):
    """Kiểm tra tên tool của planner hoặc đường có cấu trúc trước thực thi."""
    from vectoriis.integrations.mcp import planner_tools
    known = {tool.name: tool for tool in planner_tools()}
    issues = []
    for call in getattr(state.get("messages", [])[-1], "tool_calls", []) or []:
        if call["name"] not in known:
            issues.append({"id": call["id"], "error": "unknown_tool"})
    return {"tool_validation_errors": issues}


def slots_from_memory_writes(context: dict, calls: list, results: list, turn_id: str | None) -> dict:
    """Copy an accepted memory.write into the call slots. The brief stays unchanged."""
    slots = {
        key: dict(value) if isinstance(value, dict) else value
        for key, value in (context.get("slots") or {}).items()
    }
    for call, result in zip(calls, results):
        if call.get("name") != "memory.write" or not isinstance(result, dict):
            continue
        if result.get("status") not in {"accepted", "queued_for_session_commit"}:
            continue
        args = call.get("args") or {}
        key = args.get("key") or result.get("key")
        if not isinstance(key, str) or not key.strip():
            continue
        value = args["value"] if "value" in args else result.get("value")
        slots[key] = {
            "value": value,
            "status": "active",
            "source_turn_id": turn_id,
            "source_kind": "customer_stated",
        }
    return slots


SEARCH_FOLLOWUP_SKUS = 3


def search_followup(calls, results, state):
    """Quote and stock for the top catalog.search results, in the same step.

    The planner always needs both before it can recommend; asking it for them costs a whole
    planner round. Reads only; a failed read is left out and the planner can still call it."""
    if os.getenv("GRAPH_SEARCH_FOLLOWUP", "true").strip().lower() not in {"1", "true", "yes", "on"}:
        return []
    from vectoriis.agent.evidence import collect_evidence
    from vectoriis.agent.nodes import prefetch
    done = {(entry["name"], str((entry.get("result") or {}).get("sku") or (entry.get("args") or {}).get("sku")))
            for entry in collect_evidence(state)}
    done |= {(call["name"], str((call.get("args") or {}).get("sku"))) for call in calls}
    wanted = []
    for call, message in zip(calls, results):
        result = json_result(message)
        if call["name"] != "catalog.search" or not isinstance(result, dict) or result.get("error"):
            continue
        for item in (result.get("items") or [])[:SEARCH_FOLLOWUP_SKUS]:
            sku = str(item.get("sku") or "") if isinstance(item, dict) else ""
            if sku and sku not in wanted:
                wanted.append(sku)
    reads = [prefetch._call(name, {"sku": sku, "qty": 1} if name == "pricing.get_quote" else {"sku": sku})
             for sku in wanted for name in ("pricing.get_quote", "inventory.check") if (name, sku) not in done]
    if not reads:
        return []
    followup = prefetch._messages(reads, prefetch._run(reads, state))
    if followup:
        followup[0].additional_kwargs["server_followup"] = True
    return followup


def execute_tools_node(state):
    from vectoriis.integrations.mcp import planner_tools
    known = {tool.name: tool for tool in planner_tools()}
    calls = state["messages"][-1].tool_calls
    results = [None] * len(calls)

    def execute(index, call):
        tool = known.get(call["name"])
        result = invoke_checked(tool, call.get("args") or {}, state) if tool else _error("unknown_tool", tool=call["name"])
        results[index] = ToolMessage(content=json.dumps(result, ensure_ascii=False, default=str), name=call["name"], tool_call_id=call["id"])

    # Independent reads of one planner step (quote + stock for up to 3 SKUs) run together.
    with ThreadPoolExecutor(max_workers=6) as pool:
        pending = []
        for index, call in enumerate(calls):
            if call["name"] in READ_TOOLS:
                context = copy_context()
                pending.append(pool.submit(context.run, execute, index, call))
            else:
                for task in pending:
                    task.result()
                pending.clear()
                # A write sees the reads finished earlier in this batch (quote, stock), so
                # order.create can take its price from a quote proposed alongside it.
                finished = [message for message in results if message is not None]
                batch_state = {**state, "messages": list(state["messages"]) + finished} if finished else state
                tool = known.get(call["name"])
                result = invoke_checked(tool, call.get("args") or {}, batch_state) if tool else _error("unknown_tool", tool=call["name"])
                results[index] = ToolMessage(content=json.dumps(result, ensure_ascii=False, default=str), name=call["name"], tool_call_id=call["id"])
        for task in pending:
            task.result()
    results += search_followup(calls, results, state)
    from vectoriis.agent.evidence import reusable_evidence
    update = {"messages": results, "tool_evidence": reusable_evidence(state), "lookup_repair_pending": False}
    parsed = [json_result(message) for message in results]
    context = dict(state.get("current_call_context") or {})
    context["slots"] = slots_from_memory_writes(context, calls, parsed, state.get("turn_id"))
    from vectoriis.agent import focus
    searched = focus.search_focus(calls, parsed)
    if searched is not None:
        # The search shows what the customer is looking at: one product, or no single one yet.
        context = focus.with_focus(context, searched, "search")
    update["current_call_context"] = context
    for call, result in zip(calls, parsed):
        if call["name"] == "handoff.transfer" and result.get("status") in {"queued", "success"}:
            update["handoff_state"] = {**result, "session_id": state.get("session_id")}
    return update
