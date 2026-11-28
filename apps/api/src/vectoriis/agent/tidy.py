"""Deterministic clean-up of a drafted reply, before it is reviewed.

Each rule removes or rewrites one kind of sentence seen in real runs although the prompt forbids
it. Editing the sentence costs nothing; rejecting the whole reply cost a repair round and often
ended in a template.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict

from langchain_core.messages import AIMessage, HumanMessage

_ACK = "Dạ, em đã ghi nhận thông tin mình vừa chia sẻ ạ."
# "em sẽ báo lại", "em xin phép gọi lại", "kiểm tra rồi báo chị ngay": a contact nobody scheduled.
_PROMISE = re.compile(
    r"\b(?:em|shop|bên em)\s+(?:sẽ|xin phép)\s+(?:\w+\s+){0,2}?(?:gọi lại|gọi cho|báo ngay|báo lại|liên hệ|nhắn)|"
    r"\brồi\s+(?:em\s+)?báo(?:\s+lại)?\s+(?:cho\s+)?(?:anh|chị|cô|chú|bác|mình)\b|"
    r"\bem\s+(?:sẽ\s+)?báo\s+ngay\b", re.I)
# "anh gọi lại em sẽ báo giá": the customer makes the contact, so nothing is promised.
_CUSTOMER_CALLS = re.compile(r"\b(?:anh|chị|cô|chú|bác|mình)\s+(?:cứ\s+)?(?:gọi|nhắn)\b[^.?!]*\bem\b", re.I)
_SOLICIT = re.compile(r"muốn em (?:làm gì|hỗ trợ (?:thêm )?(?:điều|việc|gì))|hỗ trợ thêm điều gì|"
                      r"(?:hỏi|cần) thêm (?:về )?(?:điều gì|điểm nào|gì không)", re.I)
_ASKS_TIME = re.compile(r"(?:mấy giờ|ngày giờ|giờ nào|lúc nào)[^.?!]*(?:gọi|rảnh|tiện|hẹn)", re.I)
_ASKS_ADDRESS = re.compile(r"\b(?:xin|cho em|cho em biết)\b[^.?!]*địa chỉ", re.I)
_STOCK_COUNT = re.compile(r"\b(còn)\s+(?:lại\s+)?\d+\s+(?:đôi|chiếc|cái|máy|bộ|hộp|sản phẩm)\b", re.I)


def _texts(state: Dict[str, Any], kind) -> list[str]:
    return [str(m.content) for m in state.get("messages") or [] if isinstance(m, kind)]


def _contact_scheduled(state: Dict[str, Any]) -> bool:
    from vectoriis.agent.guardrails.claim_check import _tool_calls
    return any(
        isinstance(c["result"], dict) and not c["result"].get("error") and (
            c["name"] == "schedule.callback" and c["result"].get("callback_id")
            or c["name"] == "handoff.transfer" and c["result"].get("ticket_id"))
        for c in _tool_calls(state, all_turns=True))


def _customer_is_buying(state: Dict[str, Any]) -> bool:
    from vectoriis.agent.router import _NOT_BUYING, _ORDER
    from vectoriis.agent.tool_execution import _created_order
    if _created_order(state) or (state.get("call_brief") or {}).get("orders"):
        return True
    said = unicodedata.normalize("NFC", " . ".join(_texts(state, HumanMessage)).lower())
    return bool(_ORDER.search(_NOT_BUYING.sub("", said)) or re.search(r"\b(?:lấy|mua|đặt|đổi|trả)\b", said))


def _surcharge_note(reply: str, state: Dict[str, Any]) -> str:
    """A sized product quoted before the size is known: say which sizes cost more."""
    from vectoriis.agent.guardrails.claim_check import _tool_calls
    from vectoriis.agent.tool_execution import catalog_products
    from vectoriis.agent.variants import known_variant
    if re.search(r"phụ thu|cộng thêm|cao hơn", reply, re.I):
        return ""
    context = state.get("current_call_context") or {}
    profile = (state.get("call_brief") or {}).get("profile_facts") or {}
    if known_variant(_texts(state, HumanMessage), context.get("slots") or {}, profile).get("size"):
        return ""
    products = {p.get("sku"): p for p in catalog_products()}
    for call in _tool_calls(state):
        product = products.get(str(call["args"].get("sku") or ""))
        price = (call["result"] or {}).get("final_price_vnd") if isinstance(call["result"], dict) else None
        if call["name"] != "pricing.get_quote" or not product or not isinstance(price, int):
            continue
        extra = {}
        for variant in product.get("variants") or []:
            if variant.get("price_delta_vnd"):
                extra.setdefault(int(variant["price_delta_vnd"]), set()).add(str(variant.get("size")))
        if extra and f"{price:,}".replace(",", ".") in reply:
            delta, sizes = min(extra.items())
            amount = f"{delta:,}".replace(",", ".")
            return f"Riêng size {', '.join(sorted(sizes))} cộng thêm {amount} đồng ạ."
    return ""


def tidy_reply(reply: str, state: Dict[str, Any]) -> str:
    scheduled = _contact_scheduled(state)
    asked_time = any(_ASKS_TIME.search(text) for text in _texts({"messages": (state.get("messages") or [])[:-1]}, AIMessage))
    latest = (_texts(state, HumanMessage) or [""])[-1]
    gave_time = re.search(r"\b\d{1,2}\s*(?:giờ|h)\b|sáng|chiều|tối|mai|thứ", latest, re.I)
    buying = _customer_is_buying(state)

    def keep(sentence: str) -> bool:
        if _SOLICIT.search(sentence):
            return False
        if not scheduled and "?" not in sentence and _PROMISE.search(sentence) and not _CUSTOMER_CALLS.search(sentence):
            return False
        if asked_time and not gave_time and _ASKS_TIME.search(sentence):
            return False
        return not (not buying and _ASKS_ADDRESS.search(sentence))

    parts = re.split(r"(?<=[.!?])\s+|\n+", reply.strip())
    kept = [part for part in parts if part and keep(part)]
    result = " ".join(kept) if kept else _ACK
    result = _STOCK_COUNT.sub(r"\1 hàng", result)
    note = _surcharge_note(result, state)
    if note:
        result = f"{result} {note}"
    # An unchanged reply keeps its own line breaks.
    return reply if result == " ".join(part for part in parts if part) else result
