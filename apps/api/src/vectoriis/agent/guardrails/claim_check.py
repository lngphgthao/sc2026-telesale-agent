"""Deterministic checks of what a reply claims against what the tools did this turn.

These run in microseconds before the LLM reviewer, so a reply that says "đã ghi nhận đơn ... chuyển
khoản" without a matching write is rejected without another model call.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from langchain_core.messages import AIMessage, HumanMessage

from vectoriis.agent.runtime import json_result

_ORDER_ID = re.compile(r"\bOD\d+\b")
_ORDER_CLAIM = re.compile(r"đã\s+(?:ghi nhận|tạo|lên|chốt|đặt)\b[^.\n]{0,30}\bđơn", re.IGNORECASE)
_PAYMENT_CLAIMS = {
    "bank": re.compile(r"chuyển\s*khoản|chuyen\s*khoan", re.IGNORECASE),
    "momo": re.compile(r"\bmomo\b", re.IGNORECASE),
    "zalopay": re.compile(r"zalo\s*pay", re.IGNORECASE),
}
_WRITE_TOOLS = {"order.create", "order.update"}


def _tool_calls(state, *, all_turns=False) -> List[Dict[str, Any]]:
    """Tool calls of the current customer turn with their results, oldest first."""
    messages = state.get("messages") or []
    latest = 0 if all_turns else next((i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)), 0)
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


_ACCEPTS_ID = re.compile(r"(?:ghi nhận|ghi lại|đã lưu|lưu lại|chuyển)[^.?!]{0,90}(?:cccd|căn cước|số tài khoản)", re.I)
_PASSES_ON = re.compile(r"\bchuyển\s+(?:\w+\s+){0,3}?(?:bộ phận|phòng ban|kế toán|nhân viên)", re.I)


def sensitive_acceptance(reply: str, state) -> str:
    """An ID or bank number is never taken in chat, and nothing is passed on without a handoff."""
    for sentence in re.split(r"[.!?\n]", reply):
        if _ACCEPTS_ID.search(sentence) and not re.search(r"không|chưa|đừng", sentence, re.I):
            return "The reply accepts a national ID or bank account number. Refuse to record it."
    if _PASSES_ON.search(reply) and not any(
            c["name"] == "handoff.transfer" and isinstance(c["result"], dict) and c["result"].get("ticket_id")
            for c in _tool_calls(state, all_turns=True)):
        return "The reply says the case is passed to a team without a successful handoff.transfer."
    return ""


_COLOUR = re.compile(r"màu\s+(đỏ|đen|trắng|xám|xanh|hồng|vàng|navy)(?![\wÀ-ỹ])", re.IGNORECASE)


def invented_colour(reply: str, orders: List[Dict[str, Any]]) -> str:
    """A colour said for an ordered product the catalog gives no such colour ("mau do" is "mẫu đó")."""
    from vectoriis.agent.tool_execution import catalog_products
    for item in orders:
        sku = str(item["args"].get("sku") or "")
        product = next((p for p in catalog_products() if p.get("sku") and (sku == p["sku"] or sku.startswith(p["sku"] + "-"))), None)
        if not product or product.get("variants"):
            continue
        described = str(product).lower()
        for match in _COLOUR.finditer(reply):
            if match.group(1).lower() not in described:
                return match.group(0)
    return ""


def _history_text(state) -> str:
    """Spoken and customer text before the draft under review (the draft is the last message)."""
    earlier = (state.get("messages") or [])[:-1]
    return " ".join(str(getattr(m, "content", "")) for m in earlier if isinstance(m, (AIMessage, HumanMessage)))


def claim_violation(reply: str, state) -> str:
    """Return a feedback sentence for the planner when the reply claims more than the tools did, else ''."""
    calls = _tool_calls(state)
    writes = [c for c in calls if c["name"] in _WRITE_TOOLS and isinstance(c["result"], dict) and not c["result"].get("error")]

    contact_promise = re.search(
        r"(?:em|shop|nhân viên)\s+(?:sẽ|se)\s+(?:gọi|liên hệ|báo lại|nhắn)|"
        r"sẽ có nhân viên\s+(?:gọi|liên hệ)|sẽ được\s+(?:gọi|liên hệ|nhắn)", reply, re.I)
    if contact_promise:
        contact_done = any(
            isinstance(c["result"], dict) and not c["result"].get("error") and (
                c["name"] == "schedule.callback" and c["result"].get("callback_id") and c["result"].get("callback_at")
                or c["name"] == "handoff.transfer" and c["result"].get("ticket_id") and c["result"].get("status") == "queued")
            for c in _tool_calls(state, all_turns=True))
        # order.create itself can say the shop will phone to confirm before delivering.
        confirmation = any(
            c["name"] == "order.create" and isinstance(c["result"], dict) and c["result"].get("needs_confirmation_call")
            for c in _tool_calls(state, all_turns=True))
        promised = [part for part in re.split(r"[.!?\n]", reply)
                    if re.search(r"(?:sẽ|se)\s+(?:được\s+)?(?:gọi|liên hệ|báo lại|nhắn)|sẽ có nhân viên", part, re.I)]
        if confirmation and promised and all("xác nhận" in part.lower() for part in promised):
            contact_done = True
        if not contact_done:
            return ("The reply promises later contact without a successful schedule.callback or handoff.transfer. "
                    "Offer to schedule a callback instead of promising contact.")

    from vectoriis.agent.tool_execution import open_order_gaps
    order = open_order_gaps(state)
    if order and "address" in order["missing"]:
        for sentence in re.split(r"[.!?\n]", reply):
            if re.search(r"(?:sẽ\s+)?(?:giao|gửi|ship|chuyển)(?:\s+hàng)?\s+(?:về|đến|tới)|đã\s+(?:lưu|ghi nhận|cập nhật)\s+địa chỉ", sentence, re.I):
                if not re.search(r"chưa|không thể|xin|cho em|ở đâu|được không", sentence, re.I):
                    return ("The order is missing an address, but the reply confirms delivery there without a successful order.update. "
                            "Call order.update with action update_address for that order before confirming delivery.")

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

    for sentence in re.split(r"[.!?\n]", reply):
        if (re.search(r"bên (?:kia|khác)|shop khác|chỗ khác", sentence, re.I)
                and re.search(r"có thể (?:là|chưa|do|không)|chắc là|chưa (?:bao )?gồm|không chính hãng", sentence, re.I)):
            return ("The reply guesses about the competitor's price. Do not explain or judge it; state only our price "
                    "and what it includes.")

    leak = sensitive_acceptance(reply, state)
    if leak:
        return leak

    colour = invented_colour(reply, created_orders(state))
    if colour:
        return f"The ordered product has no colour option, but the reply says '{colour}'. Remove the colour."

    # "Đã tạo đơn" with no write at all and no order earlier in the conversation.
    ordered_before = any(c["name"] == "order.create" and isinstance(c["result"], dict) and c["result"].get("order_id")
                         for c in _tool_calls(state, all_turns=True))
    if _ORDER_CLAIM.search(reply) and not writes and not ordered_before and not _ORDER_ID.search(_history_text(state)):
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
        expected = str(result["estimated_delivery"])
        iso = re.match(r"\d{4}-(\d{2})-(\d{2})", expected)
        parts.append(f"Dự kiến giao ngày {iso[2] + '/' + iso[1] if iso else expected}.")
    return " ".join(parts) + "\n"
