"""Deterministic checks of what a reply claims against what the tools did this turn.

These run in microseconds before the LLM reviewer, so a reply that says "đã ghi nhận đơn ... chuyển
khoản" without a matching write is rejected without another model call.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from langchain_core.messages import AIMessage, HumanMessage

from src.graph.runtime import json_result

_ORDER_ID = re.compile(r"\bOD\d+\b")
_ORDER_CLAIM = re.compile(r"đã\s+(?:ghi nhận|tạo|lên|chốt|đặt)\b[^.\n]{0,30}\bđơn", re.IGNORECASE)
_PAYMENT_CLAIMS = {
    "bank": re.compile(r"chuyển\s*khoản|chuyen\s*khoan", re.IGNORECASE),
    "momo": re.compile(r"\bmomo\b", re.IGNORECASE),
    "zalopay": re.compile(r"zalo\s*pay", re.IGNORECASE),
}
_WRITE_TOOLS = {"order.create", "order.update"}


def _tool_calls(state) -> List[Dict[str, Any]]:
    """Tool calls of the current customer turn with their results, oldest first."""
    messages = state.get("messages") or []
    latest = next((i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)), 0)
    calls: Dict[str, Dict[str, Any]] = {}
    done: List[Dict[str, Any]] = []
    for message in messages[latest:]:
        for call in getattr(message, "tool_calls", None) or []:
            calls[call["id"]] = call
        if getattr(message, "type", None) == "tool":
            call = calls.get(message.tool_call_id, {})
            done.append({"name": message.name, "args": call.get("args") or {}, "result": json_result(message)})
    return done


def created_orders(state) -> List[Dict[str, Any]]:
    """Successful order.create results (with their args) from this turn."""
    found = []
    for item in _tool_calls(state):
        result = item["result"]
        if (item["name"] == "order.create" and isinstance(result, dict) and result.get("order_id")
                and result.get("status") == "created" and not result.get("error")):
            found.append(item)
    return found


def _history_text(state) -> str:
    """Spoken and customer text before the draft under review (the draft is the last message)."""
    earlier = (state.get("messages") or [])[:-1]
    return " ".join(str(getattr(m, "content", "")) for m in earlier if isinstance(m, (AIMessage, HumanMessage)))


def claim_violation(reply: str, state) -> str:
    """Return a feedback sentence for the planner when the reply claims more than the tools did, else ''."""
    calls = _tool_calls(state)
    writes = [c for c in calls if c["name"] in _WRITE_TOOLS and isinstance(c["result"], dict) and not c["result"].get("error")]

    # An order code must come from a tool result this turn or from an earlier spoken message.
    known = set(_ORDER_ID.findall(" ".join(str(c["result"]) for c in calls)))
    known |= set(_ORDER_ID.findall(_history_text(state)))
    invented = [code for code in _ORDER_ID.findall(reply) if code not in known]
    if invented:
        return f"The reply cites order code {invented[0]} that no tool returned. Use only an order id from a tool result."

    # "Order recorded with payment X" needs a write this turn that used payment X.
    claimed = [method for method, pattern in _PAYMENT_CLAIMS.items() if pattern.search(reply)]
    if claimed and (_ORDER_CLAIM.search(reply) or _ORDER_ID.search(reply)):
        paid_with = {str(c["args"].get("payment") or "") for c in writes}
        missing = [method for method in claimed if method not in paid_with]
        if missing:
            return ("The reply says the order is recorded with payment " + ", ".join(missing)
                    + ", but no order.create or order.update with that payment ran this turn. "
                    "Either call the tool with that payment or tell the customer the payment method was not changed.")

    # "Đã tạo đơn" with no write at all and no earlier order id in the conversation.
    if _ORDER_CLAIM.search(reply) and not writes and not _ORDER_ID.search(_history_text(state)):
        return "The reply says an order was created, but no successful order.create ran. Do not claim an order."
    return ""


def order_confirmation(state) -> Optional[str]:
    """A sentence built from the order.create result, for when the drafted reply cannot be spoken."""
    orders = created_orders(state)
    if not orders:
        return None
    result = orders[-1]["result"]
    total = result.get("total_vnd")
    parts = [f"Dạ em đã ghi nhận đơn {result['order_id']} cho mình ạ."]
    if isinstance(total, (int, float)) and not isinstance(total, bool):
        shipping = result.get("shipping_fee_vnd")
        fee = f" (đã gồm phí giao {int(shipping):,} đồng)".replace(",", ".") if isinstance(shipping, (int, float)) and shipping else ""
        parts.append(f"Tổng thanh toán {int(total):,} đồng{fee}.".replace(",", "."))
    if result.get("estimated_delivery"):
        parts.append(f"Dự kiến giao ngày {result['estimated_delivery']}.")
    return " ".join(parts) + "\n"
