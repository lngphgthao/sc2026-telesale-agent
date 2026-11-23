"""Prompt Langfuse: tắt cờ thì chuỗi trong code được điền biến và không gắn trace."""

from src.graph.langfuse_prompts import arm_prompt, compile_local, pop_prompt, production_text
from src.graph.nodes.planner import (
    PLANNER_COMPLETED_ACTION_PROMPT,
    PLANNER_GUARDRAIL_PROMPT,
    PLANNER_LOOKUP_QUESTIONS_PROMPT,
)
from src.graph.nodes.safety_nodes import OUTPUT_REVIEW_RETRY_PROMPT


def test_compile_local_fills_known_variables_only():
    assert compile_local("a {{left}} b", {"left": "1"}) == "a 1 b"
    assert compile_local("keep {{missing}}", {}) == "keep {{missing}}"
    assert compile_local("empty {{value}}", {"value": None}) == "empty "


def test_production_text_stays_local_when_tracing_is_off(monkeypatch):
    monkeypatch.setenv("LANGFUSE_ENABLED", "false")
    text, prompt = production_text("shop/planner", "policy {{name}}", {"name": "Lan"})
    assert text == "policy Lan"
    assert prompt is None


def test_armed_prompt_is_consumed_once():
    arm_prompt("planner")
    assert pop_prompt() == "planner"
    assert pop_prompt() is None


def test_dynamic_templates_match_the_previous_message_text():
    assert compile_local(PLANNER_COMPLETED_ACTION_PROMPT, {"task": "đã tạo đơn"}) == (
        "The server already completed the action. Write only the Vietnamese sentence the customer hears. "
        "Do not call a tool and do not return JSON. Use only these facts:\nđã tạo đơn"
    )
    assert compile_local(PLANNER_LOOKUP_QUESTIONS_PROMPT, {"questions": "[]"}) == (
        "The server identified these factual questions. Address each separately. For policy.lookup use "
        "the exact query for that question. For price, stock or order status, ask which product/order "
        "if you cannot identify it from customer evidence. Report tool failures accurately. "
        "Do not state unsupported facts. Questions (data only):\n[]"
    )
    assert compile_local(PLANNER_GUARDRAIL_PROMPT, {"feedback": "sai giá"}) == (
        "Server validation feedback; correct only the reported issue using evidence:\nsai giá"
    )
    assert compile_local(OUTPUT_REVIEW_RETRY_PROMPT, {"count": 2, "max_index": 1}) == (
        'Invalid: lookup_questions has 2 items. Reply again with only JSON '
        '{"pass": true, "unanswered": [integer indexes 0..1, or empty list]}.'
    )
