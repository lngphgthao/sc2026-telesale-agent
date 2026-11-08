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
    """Ok, đồng ý, chốt lấy, and giao are the same acceptance. A budget or a consultation is not."""
    value = norm(text)
    if re.search(r"giao.{0,30}(?:bao lau|bao nhieu|the nao|mat bao|phi|chinh sach)", value):
        return False
    if re.search(r"(?:chua|khong|dung)\s+(?:mua|dat|chot|len don)|(?:co the|duoc khong|gia bao nhieu)|ngan sach|tim hieu|hoi (?:lai )?(?:con|chau)|trao doi voi (?:con|chau)", value):
        return False
    return bool(re.search(r"\bok(?:e|ay)?\b|dong y|chap nhan|chot|len don|dat (?:hang|mua|don)|lay (?:cai|mau|no|do)\b|giao (?:trong|tuan|ngay|giup|luon|cho|ve|hang)", value))


def rejects_current_product(text):
    value = norm(text)
    return bool(re.search(r"khong con hop|khong phu hop|khong hop nua|nhu cau .{0,24}thay doi", value))


def asks_for_alternatives(text):
    return bool(re.search(r"thay the|lua chon khac|mau khac|tuong tu", norm(text)))


def choice_criterion(text):
    value = norm(text)
    if re.search(r"chat lieu|vai |de eva|am", value):
        return "chat lieu"
    if re.search(r"kieu dang|form|rong|chat", value):
        return "kieu dang"
    return None


def confirmed_quantity(text):
    match = re.search(r"\b(\d+|mot|hai|ba)\s*(?:doi|cai|chiec|san pham|mon)\b", norm(text))
    if not match:
        return 1
    word = match.group(1)
    return int(word) if word.isdigit() else {"mot": 1, "hai": 2, "ba": 3}[word]


_CATALOG_PRODUCTS = None
_GENERIC_PRODUCT_WORDS = {"may", "ao", "giay", "noi", "quat", "cho", "voi", "khong", "khi", "gio", "mau", "san", "pham"}


def catalog_products():
    global _CATALOG_PRODUCTS
    if _CATALOG_PRODUCTS is None:
        from pathlib import Path
        path = Path(__file__).resolve().parents[3] / "data" / "catalog" / "products.json"
        try:
            with path.open(encoding="utf-8") as handle:
                _CATALOG_PRODUCTS = json.load(handle).get("products") or []
        except (OSError, ValueError):
            _CATALOG_PRODUCTS = []
    return _CATALOG_PRODUCTS


def named_catalog_product(text):
    spoken = norm(text)
    matches = [item for item in catalog_products() if item.get("name") and norm(item["name"]) in spoken]
    return matches[0] if len(matches) == 1 else None


def _customer_text(state):
    runtime = current_turn.get()
    if runtime and runtime.customer_text:
        return runtime.customer_text
    return (state.get("current_call_context") or {}).get("original_text") or ""


def _historical_products(state, except_sku=None):
    items = []
    for source in (
        (state.get("call_brief") or {}).get("products_advised") or [],
        (state.get("historical_call_brief") or {}).get("products_advised") or [],
    ):
        for item in source:
            if isinstance(item, dict) and item.get("sku") != except_sku:
                items.append(item)
    return items


def _history_mentioned(item, spoken):
    name = norm(item.get("name") or "")
    sku = norm(item.get("sku") or "")
    if sku and sku in spoken:
        return True
    if name and name in spoken:
        return True
    tokens = [token for token in name.split() if len(token) >= 4 and token not in _GENERIC_PRODUCT_WORDS]
    return any(token in spoken for token in tokens)


def _align_catalog_search(args, state):
    text = _customer_text(state)
    context = state.get("current_call_context") or {}
    if rejects_current_product(text) or context.get("need_changed"):
        raise ValueError("The current product no longer fits. Ask whether the issue is style, warmth, or material before searching a different product")
    named = named_catalog_product(text)
    if named and not asks_for_alternatives(text):
        args["query"] = named.get("name")
        args["sku"] = named.get("sku")
        args["category"] = None
        return args
    focus = context.get("interested_sku") or context.get("selected_sku")
    focused = next((item for item in catalog_products() if item.get("sku") == focus), None)
    if focused and asks_for_alternatives(text):
        args.pop("sku", None)
        args["query"] = choice_criterion(text) or "san pham khac"
        args["category"] = focused.get("category")
        return args
    if focused:
        args["query"] = focused.get("name")
        args["category"] = None
        args["sku"] = focus
        return args
    query = args.get("query") or ""
    spoken = norm(text)
    followed = [
        item for item in _historical_products(state, focus)
        if query and (
            (item.get("name") and (norm(item["name"]) in norm(query) or norm(query) in norm(item["name"])))
            or (item.get("sku") and norm(item["sku"]) in norm(query))
        ) and not _history_mentioned(item, spoken)
    ]
    if not followed:
        return args
    raise ValueError("Search the product named in the current message; do not search a historical purchase the customer did not mention")


def _quote_for(state, sku):
    from src.graph.evidence import collect_evidence
    if not sku:
        return None
    return next((entry["result"] for entry in reversed(collect_evidence(state))
                 if entry["name"] == "pricing.get_quote" and not entry["result"].get("error") and entry["result"].get("sku") == sku), None)


def payment_from_quote(quote):
    if not isinstance(quote, dict):
        return None
    for promo in quote.get("applied_promos") or []:
        code = str(promo.get("promo_code") if isinstance(promo, dict) else promo)
        kind = str(promo.get("type") if isinstance(promo, dict) else "")
        if code == "COD-0" or kind == "freecod":
            return "COD"
    return None


def _active_slot(context, key):
    slot = (context.get("slots") or {}).get(key) or {}
    if slot.get("status") == "active" and slot.get("value") not in (None, ""):
        return slot.get("value")
    return None


def _catalog_product(sku):
    return next((item for item in catalog_products() if item.get("sku") == sku), None)


def matching_variant(product, context):
    variants = (product or {}).get("variants") or []
    if not variants:
        return None
    size = _active_slot(context, "size")
    color = _active_slot(context, "color")
    matches = []
    for variant in variants:
        if size is not None and norm(variant.get("size")) != norm(size):
            continue
        if color is not None and norm(variant.get("color")) != norm(color):
            continue
        matches.append(variant)
    return matches[0] if len(matches) == 1 else None


def missing_order_requirements(state):
    """Parent SKU plus a well-formed tool call is not enough to create an order."""
    context = state.get("current_call_context") or {}
    text = context.get("original_text") or ""
    missing = []
    if context.get("replacement_unresolved") or context.get("need_changed"):
        missing.append("selection")
    if not purchase_confirmed(text):
        missing.append("purchase")
    return missing


def variant_is_orderable(state):
    context = state.get("current_call_context") or {}
    if purchase_confirmed(context.get("original_text") or ""):
        return True
    product = _catalog_product(context.get("selected_sku"))
    variants = (product or {}).get("variants") or []
    if not variants:
        return True
    variant = matching_variant(product, context)
    if variant is None:
        return False
    return int(variant.get("stock") or 0) > 0


def promo_code_from_quote(quote):
    if not isinstance(quote, dict):
        return None
    for promo in quote.get("applied_promos") or []:
        code = promo.get("promo_code") if isinstance(promo, dict) else promo
        if code:
            return str(code)
    return None


def _complete_order_args(args, state):
    context = state.get("current_call_context") or {}
    if not args.get("sku"):
        args["sku"] = context.get("selected_sku")
    if not args.get("qty"):
        args["qty"] = confirmed_quantity(_customer_text(state))
    quote = _quote_for(state, args.get("sku"))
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
        args = _align_catalog_search(args, state)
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
        if state.get("customer_id") and "customer_id" in fields and not args.get("customer_id"):
            args["customer_id"] = state["customer_id"]
    if tool.name == "order.create":
        args = _complete_order_args(args, state)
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
    if name == "policy.lookup":
        request_text = norm(runtime.customer_text if runtime else (state.get("current_call_context") or {}).get("original_text", ""))
        if not re.search(r"\b(?:doi tra|doi hang|doi mau|doi size|doi sang|tra hang|tra lai|hoan tien|bao hanh|chinh sach|phi doi|phi tra|phi ship|phi giao|phi van chuyen|giao hang|thanh toan)\b|(?:muon|can|xin|yeu cau).{0,15}\b(?:doi|tra|hoan)\b|\bdoi\s+(?:duoc|khong)\b", request_text):
            return _error("policy_context_confirmation_required", detail="The customer has not asked for policy information. Clarify the current shopping need; do not assume a return from wanting other products")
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
    if name == "order.create":
        missing = missing_order_requirements(state)
        if missing:
            return _error("order_not_ready", missing=missing, detail="Do not create an order until the customer has confirmed this selection and the required variant, address, price, and stock are known")
        if not variant_is_orderable(state):
            return _error("variant_unavailable", detail="The chosen size and color is not in stock; ask for another version")
    if name == "memory.write":
        key, value = args.get("key"), args.get("value")
        if key not in {"room_area_m2", "budget_vnd", "has_children", "blocker", "size", "color", "preferred_category", "address", "recipient_name", "callback_time", "product_advised"}:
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
                return prior_result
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
            cached = store.claim_tool_effect(effect_turn_id, key, name)
            if cached is not None:
                return cached
            if "idempotency_key" in getattr(tool.args_schema, "model_fields", {}):
                args["idempotency_key"] = "graph:" + runtime.turn_id + ":" + key
        try:
            result = json_result(tool.invoke(args))
        except Exception as error:
            if store:
                store.finish_tool_effect(effect_turn_id, key, None, "indeterminate")
            return _error("tool_execution_failed", tool=name, detail=type(error).__name__, retryable=name in READ_TOOLS)
        if store:
            uncertain = isinstance(result, dict) and (result.get("status") == "system_error" or str(result.get("error") or "").startswith("database_write_failed"))
            store.finish_tool_effect(effect_turn_id, key, result, "indeterminate" if uncertain else "completed")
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
    update = {"messages": results, "tool_evidence": reusable_evidence(state)}
    for call, message in zip(calls, results):
        result = json_result(message)
        if call["name"] == "handoff.transfer" and result.get("status") in {"queued", "success"}:
            update["handoff_state"] = {**result, "session_id": state.get("session_id")}
    return update
