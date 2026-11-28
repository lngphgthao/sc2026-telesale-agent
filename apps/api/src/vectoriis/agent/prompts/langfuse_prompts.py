"""Lấy prompt text nhãn production. Tắt cùng LANGFUSE_ENABLED thì giữ nguyên chuỗi trong code."""

from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

from vectoriis.integrations.langfuse.tracing import _tracing_client, enabled

logger = logging.getLogger(__name__)

PLANNER = "shop/planner"
PLANNER_COMPLETED_ACTION = "shop/planner-completed-action"
PLANNER_LOOKUP_QUESTIONS = "shop/planner-lookup-questions"
PLANNER_LOOKUP_REPAIR = "shop/planner-lookup-repair"
PLANNER_GUARDRAIL = "shop/planner-guardrail"
INTAKE = "shop/intake"
OUTPUT_REVIEW = "shop/output-review"
OUTPUT_REVIEW_RETRY = "shop/output-review-retry"
HANDOFF_DECISION = "shop/handoff-decision"
ADVISE_PRODUCTS = "shop/advise-products"
SESSION_SUMMARY = "shop/session-summary"

_ARMED: ContextVar[Any] = ContextVar("langfuse_armed_prompt", default=None)
_VARIABLE = re.compile(r"\{\{(.*?)\}\}")


def compile_local(template: str, variables: dict[str, Any]) -> str:
    """Thay {{var}} như SDK. Biến thiếu giữ nguyên placeholder."""
    if not variables:
        return template

    def replace(match: re.Match[str]) -> str:
        name = match.group(1).strip()
        if name not in variables:
            return match.group(0)
        value = variables[name]
        return "" if value is None else str(value)

    return _VARIABLE.sub(replace, template)


def production_text(name: str, fallback: str, variables: dict[str, Any] | None = None) -> tuple[str, Any]:
    """Trả về (nội dung đã điền biến, prompt client hoặc None).

    Client chỉ khác None khi bản production lấy từ Langfuse, để gắn vào generation.
    Bản fallback không gắn, vì Langfuse không liên kết prompt fallback với trace.
    """
    values = variables or {}
    if not enabled():
        return compile_local(fallback, values), None
    client = _tracing_client()
    if client is None:
        return compile_local(fallback, values), None
    try:
        prompt = client.get_prompt(
            name,
            label="production",
            type="text",
            fallback=fallback,
            max_retries=0,
            fetch_timeout_seconds=2,
        )
        text = prompt.compile(**values)
        if getattr(prompt, "is_fallback", False):
            return text, None
        return text, prompt
    except Exception:
        logger.warning("Langfuse prompt %s unavailable", name)
        return compile_local(fallback, values), None


def arm_prompt(prompt: Any) -> None:
    """Gắn prompt sẽ liên kết với lần call_model kế tiếp trên cùng luồng."""
    _ARMED.set(prompt)


def pop_prompt() -> Any:
    prompt = _ARMED.get()
    _ARMED.set(None)
    return prompt


@contextmanager
def link_prompt(prompt: Any) -> Iterator[None]:
    """Gắn prompt vào các generation mà instrumentation tạo bên trong khối."""
    if prompt is None:
        yield
        return
    try:
        from langfuse import propagate_attributes

        manager = propagate_attributes(prompt=prompt)
    except Exception:
        logger.warning("Langfuse prompt link failed for %s", getattr(prompt, "name", "prompt"))
        yield
        return
    with manager:
        yield
