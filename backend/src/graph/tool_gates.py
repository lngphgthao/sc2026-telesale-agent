"""Deterministic gates that run before a tool executes (no model call).

A rejection comes back as a structured tool error, so the planner corrects the action inside the current
loop instead of a failed review sending the whole turn around again.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, Optional

_HUMAN_REQUEST = re.compile(
    r"(?:gặp|nói chuyện(?: với)?|chuyển (?:máy )?(?:cho|sang|qua)|cho (?:chị|anh|em|tôi|mình)? ?(?:gặp|nói))\s*(?:với\s*)?"
    r"(?:người|nhân viên|tư vấn viên|quản lý|tổng đài|bạn|một người)|\bgặp người\b|nhân viên thật",
    re.IGNORECASE,
)
# "nếu ổn thì chốt", "để chị nghĩ", "xem thử đã": the customer has not decided yet.
_CONDITIONAL = re.compile(
    r"\bnếu\b[^.?!]{0,60}\b(?:ổn|được|ok|oke|chịu|phù hợp|vừa|đúng|tốt|đảm bảo)\b"
    r"|\b(?:để|cho)\s+(?:chị|anh|em|tôi|mình|cô|chú|bác)?\s*(?:nghĩ|suy nghĩ|cân nhắc|xem lại|hỏi lại)\b"
    r"|\bchưa\s+(?:chốt|quyết|mua|đặt)\b|\bcân nhắc\b|\bhỏi\s+(?:lại\s+)?(?:chồng|vợ|gia đình|ba|mẹ)\b",
    re.IGNORECASE,
)


def _error(code: str, **extra: Any) -> Dict[str, Any]:
    return {"status": "rejected", "error": code, **extra}


def _customer_text(state) -> str:
    """The customer's latest message: the call context first, else the running turn."""
    text = (state.get("current_call_context") or {}).get("original_text")
    if not text:
        from src.graph.runtime import current_turn
        runtime = current_turn.get()
        text = getattr(runtime, "customer_text", "") if runtime else ""
    return str(text or "")


_HUMAN_REQUEST_FOLDED = re.compile(
    r"\b(?:gap|noi chuyen(?: voi)?|chuyen (?:may )?(?:cho|sang|qua)|cho (?:chi|anh|em|toi|minh|co|chu|bac)? ?(?:gap|noi))\s*(?:voi\s*)?"
    r"(?:nguoi|nhan vien|tu van vien|quan ly|tong dai|mot nguoi)\b|\bnhan vien that\b",
)


def _fold(text: str) -> str:
    import unicodedata
    folded = unicodedata.normalize("NFD", (text or "").lower().replace("đ", "d"))
    return " ".join("".join(ch for ch in folded if unicodedata.category(ch) != "Mn").split())


def asks_for_person(text: str) -> bool:
    """True only for an explicit request to talk to a person (with or without diacritics).

    Frustration ("gọi lần ba rồi"), urgency or "chốt luôn đi" is not a request for a person.
    """
    return bool(_HUMAN_REQUEST.search(text or "") or _HUMAN_REQUEST_FOLDED.search(_fold(text)))


def asks_for_handoff(text: str) -> bool:
    """True when the customer names illness/medicine/treatment or asks for a person."""
    from src.graph.nodes.input_nodes import _MEDICAL_INTENT
    return bool(_MEDICAL_INTENT.search(text.lower()) or asks_for_person(text))


def handoff_gate(args: Dict[str, Any], state) -> Optional[Dict[str, Any]]:
    """A medical handoff needs medical words (or an explicit request for a person) in the customer's message."""
    brief = args.get("brief") if isinstance(args.get("brief"), dict) else {}
    reason = str(brief.get("escalation_reason") or "")
    detail = str(brief.get("escalation_reason_detail") or "")
    if "y_te" not in reason and "medical" not in detail.lower():
        return None
    text = _customer_text(state)
    if not text:
        return None
    if asks_for_handoff(text):
        return None
    return _error("handoff_not_allowed", detail=(
        "The customer did not ask about illness, medicine or treatment, nor for a person. Answer from the "
        "catalog and policy evidence, or say the shop does not have that specification. Do not transfer."))


def order_consent_gate(args: Dict[str, Any], state) -> Optional[Dict[str, Any]]:
    """order.create needs an unconditional yes in the latest customer message."""
    text = _customer_text(state)
    if text and _CONDITIONAL.search(text):
        return _error("order_consent_not_given", detail=(
            "The customer's agreement is conditional or deferred. Do not create the order. Answer the open "
            "question from evidence, then ask whether they want to place the order."))
    return None


_PURCHASE_DATE = re.compile(
    r"(?:mua|đặt|đơn|nhận)[^.?!]{0,40}?(\d{1,2})\s*[/-]\s*(\d{1,2})\s*[/-]\s*(20\d{2})", re.IGNORECASE)


def stated_purchase_date(text: str) -> Optional[str]:
    """ISO date of a purchase the customer names ("mua ngày 15/06/2026"), else None."""
    match = _PURCHASE_DATE.search(text or "")
    if not match:
        return None
    day, month, year = (int(group) for group in match.groups())
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def bind_policy_order(args: Dict[str, Any], state) -> Dict[str, Any]:
    """Pick the policy version in force on the purchase date, from the only order or the stated date."""
    if args.get("order_id") or args.get("topic") not in {"returns", "warranty"}:
        return args
    purchased = stated_purchase_date(_customer_text(state))
    if purchased:
        return {**args, "on": purchased}
    orders = (state.get("customer_info") or {}).get("orders") or (state.get("call_brief") or {}).get("orders") or []
    ids = {item.get("order_id") for item in orders if isinstance(item, dict) and item.get("order_id")}
    if len(ids) == 1:
        return {**args, "order_id": next(iter(ids))}
    return args


def gate(name: str, args: Dict[str, Any], state) -> Optional[Dict[str, Any]]:
    if name == "handoff.transfer":
        return handoff_gate(args, state)
    if name == "order.create":
        return order_consent_gate(args, state)
    return None
