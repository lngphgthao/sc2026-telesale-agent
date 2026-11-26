"""Planner Dispatcher (shadow mode) and the template acknowledgement.

The dispatcher runs after the call brief, chooses ``consultation`` / ``order`` / ``care`` with
deterministic rules and only records the choice: ``plan_step`` still plans every turn with the
full tool set. The recorded choice is what ``eval/router_report.py`` measures before the
specialized planners are turned on.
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
    r"gọi lại|hẹn (?:em|bữa|hôm|mai|lúc)|khiếu nại|phàn nàn|bảo hành|bị (?:lỗi|hỏng|hư|vỡ|rách)|không lên nguồn|"
    r"trả (?:lại|hàng)|đổi (?:trả|hàng|máy|size)|hoàn tiền|hủy đơn|huỷ đơn|xo[áa] (?:thông tin|dữ liệu|hết)|"
    r"đắt (?:quá|thế|vậy)|để (?:chị|anh|cô|chú|em|mình)? ?(?:suy nghĩ|hỏi|bàn|tính)|"
    r"gặp (?:người|nhân viên|quản lý)")
_ORDER = re.compile(
    r"chốt|lên đơn|đặt (?:hàng|mua|đơn|luôn|cho)|(?:^|\W)(?:ok|oke|ừ|vậy|thôi)\W+(?:chị|anh|cô|chú|em|mình) lấy|"
    r"(?:chị|anh|cô|chú|mình|em) (?:lấy|mua) (?:cái|máy|đôi|con|luôn|nó|một|1)|\bcod\b|ship (?:về|cho)|giao (?:về|tới|đến)|"
    r"đổi địa chỉ")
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
    from src.graph.tool_execution import open_order_gaps
    gaps = open_order_gaps(state)
    if gaps and gaps.get("missing"):
        return "order", "open_order_gaps"
    return "consultation", "lookups" if state.get("lookup_questions") else "default"


def fast_ack_enabled() -> bool:
    return os.getenv("FAST_ACK_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}


def ack_text(state: Dict[str, Any]) -> str:
    honorific = str((state.get("call_brief") or {}).get("honorific") or "").strip().lower()
    return f"Dạ, em kiểm tra giúp {honorific if honorific in {'anh', 'chị', 'cô', 'chú', 'bác'} else 'mình'} ngay ạ."


def dispatch_node(state: Dict[str, Any]) -> Dict[str, Any]:
    from src.graph.runtime import current_turn

    planner, reason = choose_planner(state)
    runtime = current_turn.get()
    if runtime:
        runtime.router_decision = {"planner": planner, "reason": reason}
        # Only turns that are about to look something up or write an order are worth announcing.
        if fast_ack_enabled() and (planner == "order" or state.get("lookup_questions")):
            runtime.acknowledge(ack_text(state))
    from src.graph import planners
    logger.info("[GATE] dispatcher=%s planner=%s reason=%s", "active" if planners.enabled() else "shadow", planner, reason)
    return {"planner_route": planner, "planner_route_reason": reason, "planner_switched": False}
