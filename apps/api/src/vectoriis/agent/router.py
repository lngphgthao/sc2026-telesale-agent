"""Planner Dispatcher and the template acknowledgement.

The dispatcher runs after the call brief and chooses ``consultation`` / ``order`` / ``care`` with
deterministic rules. With ``SPECIALIZED_PLANNERS`` on (config.env) ``plan_step`` takes that planner's
prompt and tool set; off, the choice is only recorded ("shadow") and every turn gets the full tool set.
Each decision is written to the run diagnostics with its mode, so tools/evaluation/router_report.py
measures misroutes in either mode.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any, Dict

logger = logging.getLogger(__name__)

PLANNERS = ("consultation", "order", "care")

# Matched on lowercase text with diacritics: folding would merge "đặt" (order) with "đắt" (price).
_CARE = re.compile(
    # "gọi lại" alone is also how a returning customer opens ("chị gọi lại lấy cái..."): require a callback shape.
    r"gọi lại (?:cho |giúp )?(?:chị|anh|em|cô|chú|mình|bác)\b|(?:rồi|sau)[^.?!]{0,20}gọi lại|hẹn gọi lại|"
    r"gọi lại (?:sau|chiều|sáng|trưa|tối|mai|lúc)|"
    r"đổi (?:lên |xuống |sang )?size|(?:hơi|bị) (?:chật|rộng)|làm thủ tục đổi|"
    r"hẹn (?:em|bữa|hôm|mai|lúc)|khiếu nại|phàn nàn|bảo hành|bị (?:lỗi|hỏng|hư|vỡ|rách)|không lên nguồn|"
    r"trả (?:lại|hàng)|đổi (?:trả|hàng|máy|size)|hoàn tiền|hủy đơn|huỷ đơn|xo[áa] (?:thông tin|dữ liệu|hết)|"
    r"đắt (?:quá|thế|vậy)|để (?:chị|anh|cô|chú|em|mình)? ?(?:suy nghĩ|hỏi|bàn|tính)|"
    r"gặp (?:người|nhân viên|quản lý)")
_ORDER = re.compile(
    r"chốt|lên đơn|đặt (?:hàng|mua|đơn|luôn|cho)|(?:^|\W)(?:ok|oke|ừ|vậy|thôi)\W+(?:chị|anh|cô|chú|em|mình) lấy|"
    r"(?:chị|anh|cô|chú|mình|em) (?:lấy|mua) (?:cái|máy|đôi|con|luôn|nó|một|1)|\bcod\b|ship (?:về|cho)|giao (?:về|tới|đến)|"
    r"đổi địa chỉ|\blấy (?:cái|máy|đôi|con)\b")
_NOT_BUYING = re.compile(r"(?:chưa|không|ko|đừng) (?:muốn )?(?:chốt|lấy|mua|đặt)")


def _customer_text(state: Dict[str, Any]) -> str:
    context = state.get("current_call_context") or {}
    text = context.get("normalized_text") or context.get("original_text") or ""
    if not text:
        text = next((str(message.content) for message in reversed(state.get("messages") or [])
                     if getattr(message, "type", None) == "human"), "")
    # A turn that gives a phone number answers the identity question: route on the need stated before it.
    # pending_need stays in state for the whole session, so it must not colour later turns.
    if re.search(r"(?<!\d)0\d{9}(?!\d)", text):
        text = f"{state.get('pending_need') or ''} {text}"
    return text.lower()


def choose_planner(state: Dict[str, Any]) -> tuple[str, str]:
    """``(planner, reason)``. Anything uncertain goes to consultation, the most general one."""
    text = _customer_text(state)
    if _CARE.search(text):
        return "care", "care_words"
    if _ORDER.search(text) and not _NOT_BUYING.search(text):
        return "order", "order_words"
    from vectoriis.agent.tool_execution import open_order_gaps
    gaps = open_order_gaps(state)
    if gaps and gaps.get("missing"):
        return "order", "open_order_gaps"
    # Nothing in this message points elsewhere: stay with the planner already handling the call.
    previous = state.get("planner_route")
    if previous in ("order", "care"):
        return previous, "sticky"
    return "consultation", "lookups" if state.get("lookup_questions") else "default"


_ACTION = re.compile(r"\b(?:đổi|trả lại|trả hàng|hoàn tiền|hủy|huỷ|xo[áa]|lấy|chốt|đặt|lên đơn|khiếu nại|hẹn)\b")


def wants_action(state: Dict[str, Any]) -> bool:
    """The customer asks to buy, change, cancel, book or complain: a tool is still due.

    A question about it ("đổi size được không?") or a deferral ("để chị hỏi ông xã") is not."""
    from vectoriis.agent.guardrails.tool_gates import _GO_AHEAD
    text = _customer_text(state)
    if _NOT_BUYING.search(text) or not (_ORDER.search(text) or _ACTION.search(text)):
        return False
    return "?" not in text or bool(_GO_AHEAD.search(text))


def dispatch_node(state: Dict[str, Any]) -> Dict[str, Any]:
    from vectoriis.agent.runtime import current_turn

    from vectoriis.agent import planners
    planner, reason = choose_planner(state)
    mode = "active" if planners.enabled() else "shadow"
    runtime = current_turn.get()
    if runtime:
        runtime.router_decision = {"planner": planner, "reason": reason, "mode": mode}
        runtime.honorific = str((state.get("customer_info") or {}).get("honorific")
                                or (state.get("call_brief") or {}).get("honorific") or "")
    logger.info("[GATE] dispatcher=%s planner=%s reason=%s", mode, planner, reason)
    return {"planner_route": planner, "planner_route_reason": reason, "planner_switched": False}
