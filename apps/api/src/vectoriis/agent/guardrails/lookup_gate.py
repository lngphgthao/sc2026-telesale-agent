"""Match customer questions to completed reads in the current graph turn."""
import re
from uuid import uuid4

from langchain_core.messages import AIMessage, RemoveMessage, ToolMessage

from vectoriis.agent.runtime import json_result
from vectoriis.agent.tool_execution import catalog_products, norm
from vectoriis.modules.knowledge.gaps.store import RESTRICTED, TOPICS

TOOLS = {
    "policy": "policy.lookup",
    "price": "pricing.get_quote",
    "stock": "inventory.check",
    "order": "order.status",
}


def lookup_questions(items, customer_text):
    """Accept only quoted spans of the actual message and supported read intents."""
    questions = []
    if not isinstance(items, list):
        return questions
    for item in items:
        if not isinstance(item, dict):
            continue
        query, kind = item.get("query"), item.get("kind")
        if not isinstance(query, str) or not query.strip() or query.strip() not in customer_text:
            continue
        if not isinstance(kind, str) or kind not in TOOLS or RESTRICTED.search(query):
            continue
        if kind == "order" and not _asks_about_order(customer_text):
            continue
        topic = item.get("topic")
        question = {"query": query.strip(), "kind": kind,
                    "topic": topic if isinstance(topic, str) and topic in TOPICS else "faq"}
        if question not in questions:
            questions.append(question)
    return questions


def _asks_about_order(text):
    return bool(re.search(
        r"\b(?:don|van don|giao hang|nhan hang|dat hang|tracking|ship)\b|hang.*(?:den|toi)|bao gio.*(?:giao|den|toi)|"
        r"giao\s+(?:den|toi|ve|o)\s+dau|"
        r"\bconfirm\b|xac nhan (?:giup|cho|lai|xem)|da (?:dat|len don|chot) (?:chua|roi)", norm(text)))


def clarification(question, state=None):
    if question["kind"] == "order":
        if state is not None:
            from vectoriis.agent.tool_execution import _created_order
            orders = (state.get("call_brief") or {}).get("orders")
            if not orders and not _created_order(state) and not _asks_about_order(_latest_customer_text(state)):
                return ""
        return "Mình cho em xin mã đơn hàng cần kiểm tra nhé."
    return "Mình cho em xin tên mẫu hoặc mã sản phẩm cần kiểm tra nhé."


def missing_lookup_identifier(name, args, state):
    """Do not let the planner guess a target for an identified business question."""
    kind = next((kind for kind, tool in TOOLS.items() if tool == name and kind != "policy"), None)
    questions = [q for q in state.get("lookup_questions") or [] if q["kind"] == kind]
    if not questions:
        return False
    targets = [lookup_args(q, state) for q in questions]
    if kind in {"price", "stock"} and not any(targets):
        # No product in the question or the message ("có máy nào phù hợp không"): the product this
        # conversation is about, or a candidate this turn's catalog.search returned, is a valid target.
        targets = [{"sku": sku} for sku in sorted(_untargeted_skus(state))] or targets
    if any(target and all(_same_target(key, args.get(key), value) for key, value in target.items())
           for target in targets):
        return False
    if kind in {"price", "stock"}:
        # The product matcher read the name in the whole message (speech transcripts spell it
        # "ax bốn mươi"): quoting that product is not a guess.
        from vectoriis.agent.nodes.prefetch import _latest_customer_text as normalized_text, named_product
        named = named_product(normalized_text(state))
        if named and _same_target("sku", args.get("sku"), named):
            return False
    return True


def _same_target(key, given, expected):
    """A variant SKU (SKU-SN-CAS-41-DEN) answers a question resolved to its parent (SKU-SN-CAS)."""
    if key == "sku" and isinstance(given, str) and isinstance(expected, str):
        return given == expected or given.startswith(expected + "-")
    return given == expected


def _latest_customer_text(state):
    for message in reversed(state.get("messages") or []):
        if getattr(message, "type", None) == "human" and isinstance(message.content, str):
            return message.content
    return ""


def _conversation_product(state):
    """The one product this conversation is about: selected now, or the only one advised before."""
    context = state.get("current_call_context") or {}
    for key in ("selected_sku", "interested_sku", "product_sku"):
        if isinstance(context.get(key), str) and context[key]:
            return context[key]
    advised = {item.get("sku") for item in (state.get("call_brief") or {}).get("products_advised") or []
               if isinstance(item, dict) and item.get("sku")}
    return advised.pop() if len(advised) == 1 else None


def _shortlist_skus(state):
    """SKUs returned by catalog.search since the latest customer message."""
    messages = state.get("messages") or []
    start = next((i for i in range(len(messages) - 1, -1, -1) if getattr(messages[i], "type", None) == "human"), -1)
    skus = set()
    for message in messages[start + 1:]:
        if isinstance(message, ToolMessage) and message.name == "catalog.search":
            result = json_result(message)
            for item in (result.get("items") or []) if isinstance(result, dict) else []:
                if isinstance(item, dict) and isinstance(item.get("sku"), str):
                    skus.add(item["sku"])
    return skus


def _untargeted_skus(state):
    """Valid targets for a price/stock question that names no product."""
    skus = _shortlist_skus(state)
    product = _conversation_product(state)
    if product:
        skus.add(product)
    return skus


def lookup_args(question, state, _widen=True):
    kind, query = question["kind"], question["query"]
    if kind == "policy":
        return {"topic": "faq", "query": query}
    if state.get("needs_identity") and kind in {"price", "order"}:
        return None
    if kind == "order":
        # Order ownership is checked again by the normal tool execution path.
        if not state.get("customer_id") or state.get("needs_identity"):
            return None
        ids = set(re.findall(r"\bOD\d+\b", query.upper()))
        if len(ids) == 1:
            return {"order_id": ids.pop()}
        # No order code in the question ("đơn của mình đến đâu rồi", "xác nhận đơn giúp mình"): the
        # customer's own orders, found by the phone prepare_args binds to the verified identity.
        phone = (state.get("customer_info") or {}).get("phone")
        return {"customer_phone": phone} if not ids and phone else None
    ids = set(re.findall(r"\bSKU-[A-Z0-9-]+\b", query.upper()))
    if len(ids) == 1:
        return {"sku": ids.pop()}
    if len(ids) > 1:
        return None
    spoken = norm(query)
    matches = []
    for product in catalog_products():
        brand = norm(product.get("brand") or "")
        name = norm(product.get("name") or "")
        name = name.partition(" — ")[0].replace("(", " ").replace(")", " ")
        name = " ".join(name.split())
        start = re.search(r"(?<!\w)" + re.escape(brand) + r"(?!\w)", name) if brand else None
        if not name or not product.get("sku"):
            continue
        model = name[start.start():] if start else name
        for alias in {name, model}:
            matches.extend((m.start(), m.end(), product["sku"])
                           for m in re.finditer(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", spoken))
    # A model mentioned inside a longer name is part of that mention (e.g. a combo).
    skus = {sku for start, end, sku in matches if not any(
        left <= start and end <= right and (left, right) != (start, end)
        for left, right, _ in matches
    )}
    if len(skus) > 1 and not re.search(r"mang loc|loi loc|loc thay|phu kien|combo", spoken):
        # "AirPure Pro" also names the accessory "Màng lọc thay thế AirPure Pro" (and a combo). When
        # the customer did not ask for an accessory or combo, the main product is meant.
        categories = {item.get("sku"): str(item.get("category") or "") for item in catalog_products()}
        main = {sku for sku in skus if not categories.get(sku, "").endswith(("phu-kien", "combo"))}
        skus = main or skus
    if len(skus) == 1:
        return {"sku": skus.pop()}
    if skus:
        return None
    # A product explicitly selected in the current conversation is valid for a reference
    # such as "máy này". An unrelated or ambiguous name needs clarification.
    if re.search(r"\b(?:máy|mẫu|sản phẩm|loại)\s+(?:này|đó|ấy)\b", query, re.I):
        sku = (state.get("current_call_context") or {}).get("selected_sku")
        if isinstance(sku, str) and sku:
            return {"sku": sku}
    if not _widen:
        return None
    # The span is often only the question ("giá hôm nay vẫn giữ nguyên đúng không") while the
    # product is named elsewhere in the same message ("cái AirPure Y hôm trước"), or was
    # advised on the previous call. Without this the gate rejects every pricing.get_quote.
    whole = _latest_customer_text(state)
    if whole and whole.strip() != query.strip():
        target = lookup_args({**question, "query": whole}, state, _widen=False)
        if target:
            return target
    return None


def matching_lookups(question, state):
    messages = state.get("messages", [])
    start = next((i for i in range(len(messages) - 1, -1, -1) if messages[i].type == "human"), -1)
    calls = {}
    for message in messages[start + 1:]:
        if isinstance(message, AIMessage):
            calls.update({call["id"]: call for call in message.tool_calls})
    kind = question["kind"]
    expected = lookup_args(question, state)
    # A recommendation question ("máy nào phù hợp") is answered by reads of this turn's candidates.
    candidates = _untargeted_skus(state) if expected is None and kind in {"price", "stock"} else set()
    matched = []
    for message in messages[start + 1:]:
        if not isinstance(message, ToolMessage):
            continue
        call = calls.get(message.tool_call_id)
        if not call or call["name"] != TOOLS[kind] or message.name != call["name"]:
            continue
        args = call["args"]
        if kind == "policy":
            query = args.get("query")
            same = isinstance(query, str) and norm(query).strip(" ?.!,") == norm(question["query"]).strip(" ?.!,")
            same = same and args.get("topic") in {question["topic"], "faq"}
        else:
            same = (expected and all(args.get(key) == value for key, value in expected.items())
                    or any(_same_target("sku", args.get("sku"), sku) for sku in candidates))
        if same:
            matched.append({"name": call["name"], "args": args, "result": json_result(message)})
    return matched


def lookup_outcome(lookups):
    if not lookups:
        return "lookup_missing"
    result = lookups[-1]["result"]
    if not isinstance(result, dict) or result.get("status") in {"error", "unavailable", "system_error", "blocked", "invalid_input"}:
        return "technical_error"
    if str(result.get("error") or "").startswith("database_lookup_failed"):
        return "technical_error"
    if lookups[-1]["name"] == "policy.lookup" and result.get("status") != "success":
        return "technical_error"
    return "missing_knowledge"


def repair_lookup(state, draft):
    """Queue one batch on the existing validated tool path before any output is emitted."""
    missing = []
    for question in state.get("lookup_questions") or []:
        if not matching_lookups(question, state):
            missing.append(question)
    if not missing:
        return {}
    if state.get("lookup_repair_used"):
        return {}
    calls = []
    seen = set()
    for question in missing:
        args = lookup_args(question, state)
        if args is not None:
            name = TOOLS[question["kind"]]
            key = name, tuple(args.items())
            if key not in seen:
                seen.add(key)
                calls.append({"name": name, "args": args, "id": uuid4().hex})
    if not calls:
        return {}
    messages = [RemoveMessage(id=draft.id)] if draft.id else []
    messages.append(AIMessage(content="", tool_calls=calls))
    return {"messages": messages, "lookup_repair_used": True, "lookup_repair_pending": True, "output_valid": False,
            "guardrail_feedback": "Required lookups are queued. Answer again using their results and ask for any missing product or order identifier."}
