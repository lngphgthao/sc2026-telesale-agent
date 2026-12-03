"""Deterministic work before the planner, so the LLM spends fewer (sequential) steps.

1. Prefetch: when the product is known (the customer named it, the call context selected it,
   or a returning customer's previous session advised it), run ``pricing.get_quote`` and
   ``inventory.check`` for it in parallel and put the results in the turn's tool trace.
   The planner then answers price/stock in 0–1 steps instead of 2–3.
2. Order executor: when the customer clearly says "lên đơn / chốt / lấy luôn" for that one
   product, the quote is current, stock is available and no order exists yet, call
   ``order.create`` directly. The planner only writes the confirmation sentence.

Every call goes through ``invoke_checked`` (identity gate, quote gate, idempotency, cache),
exactly like a planner tool call. Anything ambiguous is left to the planner.
"""
from __future__ import annotations

import json
import os
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from vectoriis.agent import focus
from vectoriis.agent.runtime import current_turn, json_result

_KINDS = (
    r"may loc khong khi|may loc nuoc(?: ro| uf)?|quat (?:dung|thap)(?: dc inverter)?|noi chien khong dau|"
    r"giay (?:chay bo|sneaker|trekking)|ao (?:khoac gio|phao long vu)|may hut sua dien doi|xe day(?: gap gon| 2 chieu)?|"
    r"may ham sua|may tiet trung say kho|binh sua|ghe ngoi o to cho be"
)
_KIND_PREFIX = re.compile(rf"^(?:{_KINDS}|combo)\s+")
_KIND_ANY = re.compile(rf"\b(?:{_KINDS})\b")
_SHOPPING = re.compile(
    r"\bgia\b|bao nhieu|con hang|het hang|khuyen mai|\bgiam\b|uu dai|qua tang|\blay\b|\bdat\b|\bchot\b|len don|\bmua\b|"
    r"dong y|\bok\b|tu van|\bhoi\b|cai do|hom truoc|lan truoc"
)
_ORDER = re.compile(
    r"len don|chot (?:don|luon|nhe|nha|di)|dat (?:hang|luon|cho|di|nhe|nha|giup|mua)|em dat|"
    r"lay (?:luon|cai do|dung cai|cai nay|nhe|nha|di|1 cai|mot cai)|mua luon|ok (?:em )?(?:len|dat|lay)|"
    r"chot luon|lay nhe"
)
_NOT_ORDER = re.compile(
    r"chua (?:lay|mua|dat|chot|quyet)|khong (?:lay|mua|dat|chot)|(?:de|cho) .{0,20}(?:suy nghi|hoi|xem|tinh|ban)|"
    r"\bneu\b|\bhay la\b|\bhoac\b|so sanh|doi (?:size|mau|sang)|tra hang|\bdoi\b.{0,15}\bdon\b"
)
_QTY = re.compile(r"\b(?:[2-9]|1\d|hai|ba|bon|nam|sau)\s*(?:cai|chiec|doi|bo|may|hop)\b")
_PAYMENT = (
    (re.compile(r"chuyen khoan|\bck\b|\bbank\b|ngan hang"), "bank"),
    (re.compile(r"\bmomo\b"), "momo"),
    (re.compile(r"zalo ?pay"), "zalopay"),
    (re.compile(r"\bcod\b|khi nhan hang|nhan hang (?:roi )?tra|thu ho|tien mat"), "COD"),
)
_ADDRESS = re.compile(
    r"(?:giao|gui|ship|chuyen)\s*(?:hang\s*)?(?:ve|den|toi|cho)\s+(?:dia chi\s+)?(?P<addr>.+?)"
    r"(?:\s*[,.;]\s*(?:thanh toan|tra tien|nhe|nha|nghe|a\b|em\b|cod)|\s+(?:nhe|nha|nghe)\b|[.;!?]|$)",
)


def _fold(text: Any) -> str:
    from vectoriis.eval.trace_extractors import _norm
    return _norm(text)


def _latest_customer_text(state: Dict[str, Any]) -> str:
    context = state.get("current_call_context") or {}
    text = context.get("normalized_text") or context.get("original_text")
    if text:
        return str(text)
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage):
            content = message.content
            return content if isinstance(content, str) else str(content)
    return ""


def _products() -> List[Dict[str, Any]]:
    from vectoriis.agent.tool_execution import catalog_products
    return [item for item in catalog_products() if item.get("sku") and item.get("name") and "NGỪNG BÁN" not in item["name"]]


def _product(sku: str) -> Optional[Dict[str, Any]]:
    return next((item for item in _products() if item["sku"] == sku), None)


def _parent(sku: str) -> Optional[Dict[str, Any]]:
    return next((p for p in sorted(_products(), key=lambda p: len(p["sku"]), reverse=True)
                 if sku == p["sku"] or sku.startswith(p["sku"] + "-")), None)


def kind_conflict(sku: Optional[str], text: str) -> bool:
    """True when the customer names a product kind ("máy lọc không khí") that ``sku`` is not.

    A remembered product (last session's, or this call's interested/selected one) must not answer
    a question about another kind of product.
    """
    if not sku:
        return False
    # The first kind named is the one wanted: "mua máy lọc không khí mà sao lại đề xuất giày chạy bộ".
    asked = _KIND_ANY.search(_fold(text))
    product = _parent(sku)
    if not asked or not product:
        return False
    match = _KIND_ANY.match(_fold(product["name"]))
    if not match:
        return False
    kind, wanted = match.group(0), asked.group(0)
    return not (kind.startswith(wanted) or wanted.startswith(kind))


def named_product(text: str) -> Optional[str]:
    """The one catalog product the customer named ("AirPure Y", "Xiaomi Smart 4 Pro", full name)."""
    folded = f" {_fold(text)} "
    hits: List[Tuple[int, str]] = []
    for item in _products():
        full = _fold(item["name"])
        short = _KIND_PREFIX.sub("", full).strip()
        for term in {full, short}:
            if len(term) >= 4 and f" {term} " in folded:
                hits.append((len(term), item["sku"]))
    if not hits:
        return None
    hits.sort(reverse=True)
    best = hits[0][0]
    skus = {sku for length, sku in hits if length == best}
    return skus.pop() if len(skus) == 1 else None


def _first_turn(state: Dict[str, Any]) -> bool:
    return sum(isinstance(m, HumanMessage) for m in state.get("messages") or []) == 1


def _brief_product(state: Dict[str, Any]) -> Optional[str]:
    """Most recent product advised in the previous session of a returning customer."""
    brief = state.get("call_brief") or {}
    if not brief.get("is_returning"):
        return None
    for item in reversed(brief.get("products_advised") or []):
        sku = item.get("variant_sku") or item.get("sku") if isinstance(item, dict) else None
        if isinstance(sku, str) and sku.startswith("SKU-"):
            return sku
    return None


def target_sku(state: Dict[str, Any], text: str) -> Tuple[Optional[str], Optional[str]]:
    context = state.get("current_call_context") or {}
    named = named_product(text)
    if named:
        selected = context.get("selected_sku") or ""
        # Keep a selected variant of the named product (size/colour already chosen).
        if isinstance(selected, str) and selected.startswith(named + "-"):
            return selected, "selected"
        return named, "named"
    for key in ("selected_sku", "interested_sku"):
        if isinstance(context.get(key), str) and context[key] and not kind_conflict(context[key], text):
            return context[key], key
    sku = _brief_product(state)
    if sku and _first_turn(state) and not kind_conflict(sku, text) and focus.brief_product_applies(text):
        return sku, "brief"
    return None, None


def _run(calls: List[Dict[str, Any]], state: Dict[str, Any]) -> List[Any]:
    from vectoriis.agent.tool_execution import invoke_checked
    from vectoriis.integrations.mcp import planner_tools
    known = {tool.name: tool for tool in planner_tools()}
    results: List[Any] = [None] * len(calls)

    def run(index: int, call: Dict[str, Any]) -> None:
        tool = known.get(call["name"])
        results[index] = invoke_checked(tool, dict(call["args"]), state) if tool else {"error": "unknown_tool"}

    with ThreadPoolExecutor(max_workers=max(1, len(calls))) as pool:
        for future in [pool.submit(copy_context().run, run, i, c) for i, c in enumerate(calls)]:
            future.result()
    return results


def _ok(result: Any) -> bool:
    return isinstance(result, dict) and not result.get("error") and result.get("status") not in {
        "blocked", "error", "unavailable", "system_error", "invalid_input", "rejected"}


def _messages(calls: List[Dict[str, Any]], results: List[Any]) -> List[Any]:
    kept = [(c, r) for c, r in zip(calls, results) if _ok(r)]
    if not kept:
        return []
    out: List[Any] = [AIMessage(content="", tool_calls=[{"name": c["name"], "args": c["args"], "id": c["id"], "type": "tool_call"} for c, _ in kept])]
    out += [ToolMessage(content=json.dumps(r, ensure_ascii=False, default=str), name=c["name"], tool_call_id=c["id"]) for c, r in kept]
    return out


def _call(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    return {"name": name, "args": args, "id": f"prefetch_{name.replace('.', '_')}_{uuid.uuid4().hex[:10]}"}


def _order_args(state: Dict[str, Any], sku: str, text: str, quote: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    folded = _fold(text)
    if "?" in text or not _ORDER.search(folded) or _NOT_ORDER.search(folded) or _QTY.search(folded):
        return None
    parent = _parent(sku)
    if parent is None:
        return None
    # A product sold by size/colour needs the exact variant; leave that choice to the planner.
    if sku == parent["sku"] and parent.get("variants"):
        return None
    if sku != parent["sku"] and not any(v.get("variant_sku") == sku for v in parent.get("variants") or []):
        return None
    from vectoriis.agent.tool_execution import _created_order
    if _created_order(state):
        return None
    final = quote.get("final_price_vnd")
    if not isinstance(final, int) or isinstance(final, bool):
        return None
    # The customer may still believe last session's price; the planner must tell them first.
    brief = state.get("call_brief") or {}
    for item in brief.get("products_advised") or []:
        if isinstance(item, dict) and item.get("sku") == sku and isinstance(item.get("price_quoted_vnd"), int) and item["price_quoted_vnd"] != final:
            return None
    args: Dict[str, Any] = {"sku": sku, "qty": 1, "price_vnd": final}
    for pattern, method in _PAYMENT:
        if pattern.search(folded):
            args["payment"] = method
            break
    original = (state.get("current_call_context") or {}).get("original_text") or text
    # Preserve character offsets when folding Vietnamese accents.
    import unicodedata
    address_text = "".join(
        "".join(c for c in unicodedata.normalize("NFD", char.lower().replace("đ", "d"))
                if unicodedata.category(c) != "Mn") for char in str(original))
    match = _ADDRESS.search(address_text)
    if match:
        start, end = match.span("addr")
        payment = re.search(r"\b(?:thanh toan|tra tien|cod|chuyen khoan|momo|zalo ?pay)\b", address_text[start:end])
        if payment:
            end = start + payment.start()
        address = str(original)[start:end].strip(" ,.;")
        if address:
            args["address"] = address
    return args


def _policy_reads(state: Dict[str, Any], sku: Optional[str]) -> List[Dict[str, Any]]:
    """policy.lookup calls that satisfy the intake's policy questions (same topic/query as repair).

    GRAPH_PREFETCH_POLICY=0 turns this off (lookup repair then covers missed questions).
    """
    if os.getenv("GRAPH_PREFETCH_POLICY", "1").strip() == "0":
        return []
    calls, seen = [], set()
    for question in state.get("lookup_questions") or []:
        if question.get("kind") != "policy" or not question.get("query"):
            continue
        args: Dict[str, Any] = {"topic": question.get("topic") or "faq", "query": question["query"]}
        if sku and args["topic"] in {"warranty", "spec_appliance", "spec_fashion", "promotions"}:
            args["sku"] = sku
        key = (args["topic"], args["query"])
        if key not in seen:
            seen.add(key)
            calls.append(_call("policy.lookup", args))
    return calls[:3]


_SUPERLATIVE = re.compile(
    r"\bre nhat\b|gia (?:thap|re) nhat|thap nhat|it tien nhat|\bdat nhat\b|\bmac nhat\b|gia cao nhat|cao nhat")
_MOST_EXPENSIVE = re.compile(r"\bdat nhat\b|\bmac nhat\b|cao nhat")
_SUPERLATIVE_TOP = 3


def _accented_kind(name: str) -> Optional[str]:
    """"Giày chạy bộ" from "Giày chạy bộ RunLite 1": the kind words of a product name, accents kept."""
    match = re.match(rf"(?:{_KINDS})", _fold(name))
    return " ".join(str(name).split()[:len(match.group(0).split())]) if match else None


def _last_search_kind(state: Optional[Dict[str, Any]]) -> Optional[str]:
    """The one kind of product the most recent catalog.search of the conversation returned."""
    for message in reversed((state or {}).get("messages") or []):
        if getattr(message, "type", None) != "tool" or getattr(message, "name", "") != "catalog.search":
            continue
        try:
            items = json.loads(message.content).get("items") or []
        except (TypeError, ValueError, AttributeError):
            continue
        kinds = {_accented_kind(str(item.get("name") or "")) for item in items if isinstance(item, dict)}
        kinds.discard(None)
        return kinds.pop() if len(kinds) == 1 else None
    return None


def _asked_kind(text: str, sku: Optional[str], state: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Kind of product a "cheapest / dearest" question is about.

    The kind the message names, the kind of a product it names, the kind the last catalog search was
    about, else the kind of the product in focus or the one kind of the products the assistant just
    talked about.
    """
    named = _KIND_ANY.search(_fold(text))
    if named:
        product = next((p for p in _products() if _fold(p["name"]).startswith(named.group(0))), None)
        if product:
            return _accented_kind(product["name"])
    mentioned = _parent(named_product(text)) if named_product(text) else None
    if mentioned:
        return _accented_kind(mentioned["name"])
    searched = _last_search_kind(state)
    if searched:
        return searched
    parent = _parent(sku) if sku else None
    if parent:
        return _accented_kind(parent["name"])
    if state:
        last = next((m for m in reversed(state.get("messages") or [])
                     if getattr(m, "type", None) == "ai" and not getattr(m, "tool_calls", None)
                     and isinstance(m.content, str) and m.content.strip()), None)
        kinds = {_accented_kind(_product(s)["name"]) for s in focus.products_named(last.content) if _product(s)} if last else set()
        kinds.discard(None)
        if len(kinds) == 1:
            return kinds.pop()
    return None


def superlative_messages(state: Dict[str, Any], text: str, sku: Optional[str]) -> List[Any]:
    """"Cái nào rẻ nhất?" is answered from a price-sorted search, never from the products already discussed.

    The planner tends to answer from the product in focus. The search ranks every match of the kind
    and the top ones are quoted, so the reply and the output review see the real cheapest product.
    """
    folded = _fold(text)
    if not _SUPERLATIVE.search(folded):
        return []
    kind = _asked_kind(text, sku, state)
    if not kind:
        return []
    sort = "price_desc" if _MOST_EXPENSIVE.search(folded) else "price_asc"
    search = _call("catalog.search", {"query": kind, "sort": sort})
    found = _run([search], state)[0]
    items = found.get("items") if _ok(found) and isinstance(found, dict) else None
    calls, results = [search], [found]
    for item in (items or [])[:_SUPERLATIVE_TOP]:
        if item.get("sku"):
            calls += [_call("pricing.get_quote", {"sku": item["sku"], "qty": 1}), _call("inventory.check", {"sku": item["sku"]})]
    if len(calls) > 1:
        results += _run(calls[1:], state)
    return _messages(calls, results)


def prefetch_node(state: Dict[str, Any]) -> Dict[str, Any]:
    update = _prefetch_core(state)
    if state.get("session_ended") or (state.get("needs_identity") and state.get("identity_status") != "resolved"):
        return update
    text = _latest_customer_text(state)
    context = update.get("current_call_context") or state.get("current_call_context") or {}
    extra = superlative_messages({**state, **update}, text, context.get("interested_sku")) if text.strip() else []
    if extra:
        from vectoriis.agent.evidence import reusable_evidence
        messages = list(update.get("messages") or []) + extra
        update["messages"] = messages
        update["tool_evidence"] = reusable_evidence({**state, **update, "messages": list(state.get("messages") or []) + messages})
    return update


def _prefetch_core(state: Dict[str, Any]) -> Dict[str, Any]:
    runtime = current_turn.get()
    if state.get("session_ended") or (state.get("needs_identity") and state.get("identity_status") != "resolved"):
        return {}
    text = _latest_customer_text(state)
    if not text.strip():
        return {}
    update: Dict[str, Any] = {}
    original = state.get("current_call_context") or {}
    # A focus that only came from the previous session ends once the customer moves on.
    context = focus.expire_brief_focus(dict(original), text)
    if context.get("interested_sku") and kind_conflict(context["interested_sku"], text):
        # The customer moved to another kind of product: the old topic is no longer the subject.
        context = focus.with_focus(context, None)
    if not context.get("interested_sku") and not named_product(text):
        # A search with several results clears the focus; the product the assistant then proposed
        # is what a follow-up ("size 42 không?", "giá bao nhiêu?") is about.
        proposed = focus.last_proposed(state)
        if proposed and not kind_conflict(proposed, text):
            context = focus.with_focus(context, proposed, "reply")
    state = {**state, "current_call_context": context}
    sku, source = target_sku(state, text)
    if source == "named":
        context = focus.with_focus(context, focus._parent_sku(sku), "named")
    elif sku and source == "brief" and not context.get("interested_sku"):
        # On a return call the previous product is the topic unless the customer names another.
        context = focus.with_focus(context, sku, "brief")
    if context != original:
        update["current_call_context"] = context
    # Policy questions the intake found are read now, with the exact arguments lookup repair would
    # use. Otherwise the planner answers with another topic/query, the reviewer marks the question
    # unanswered, and repair costs two more model calls (plan + review).
    policy_reads = _policy_reads(state, sku)
    if not sku or not (source in {"brief", "named", "selected", "selected_sku"} or _SHOPPING.search(_fold(text))):
        if runtime:
            runtime.prefetch.update({"sku": sku, "source": source, "skipped": True})
        if policy_reads:
            work_state = {**state, **update}
            results = _run(policy_reads, work_state)
            messages = _messages(policy_reads, results)
            if messages:
                from vectoriis.agent.evidence import reusable_evidence
                update["messages"] = messages
                update["tool_evidence"] = reusable_evidence({**work_state, "messages": list(state.get("messages") or []) + messages})
            if runtime:
                runtime.prefetch["policy_reads"] = len(policy_reads)
        return update
    reads = [_call("pricing.get_quote", {"sku": sku, "qty": 1}), _call("inventory.check", {"sku": sku})]
    product = _product(sku)
    if product and product.get("variants"):
        # Sized/coloured product: the planner needs the variant list to pick variant_sku. Reading
        # it here saves the catalog.search step the planner would otherwise spend.
        reads.append(_call("catalog.search", {"sku": sku}))
    reads += policy_reads
    work_state = {**state, **update}
    read_results = _run(reads, work_state)
    messages = _messages(reads, read_results)
    info: Dict[str, Any] = {"sku": sku, "source": source, "reads_ok": [c["name"] for c, r in zip(reads, read_results) if _ok(r)]}
    quote, stock = read_results[0], read_results[1]
    if _ok(quote) and _ok(stock) and stock.get("in_stock") is True:
        args = _order_args({**work_state, "messages": list(state.get("messages") or []) + messages}, sku, text, quote)
        if args:
            order = _call("order.create", args)
            batch_state = {**work_state, "messages": list(state.get("messages") or []) + messages}
            result = _run([order], batch_state)[0]
            info["order"] = {"attempted": True, "ok": _ok(result), "error": (result or {}).get("error") if isinstance(result, dict) else None}
            messages += _messages([order], [result])
    if runtime:
        runtime.prefetch.update(info)
    if messages:
        from vectoriis.agent.evidence import reusable_evidence
        update["messages"] = messages
        update["prefetched_skus"] = [sku]
        update["tool_evidence"] = reusable_evidence({**work_state, "messages": list(state.get("messages") or []) + messages})
    return update
