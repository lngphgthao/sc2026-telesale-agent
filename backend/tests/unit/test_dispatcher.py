"""Shadow Planner Dispatcher, Fast Ack and the misroute report."""
import json
import sys
from pathlib import Path

import pytest
from langchain_core.messages import HumanMessage

from src.graph.router import choose_planner, dispatch_node
from src.graph.runtime import TurnRuntime, current_turn

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "eval"))
from router_report import report  # noqa: E402


def state(text, **extra):
    return {"messages": [HumanMessage(content=text)], **extra}


@pytest.mark.parametrize("text, planner", [
    ("máy này giá bao nhiêu em", "consultation"),
    ("máy này đắt quá em", "care"),
    ("ok chị lấy, thanh toán COD", "order"),
    ("giao về Cần Thơ cho cô nhé", "order"),
    ("chị chưa mua đâu, giá sao em", "consultation"),
    ("nồi chiên không lên nguồn, đổi được không", "care"),
    ("để chị hỏi chồng rồi gọi lại", "care"),
])
def test_dispatcher_routes_by_deterministic_rules(text, planner):
    assert choose_planner(state(text))[0] == planner


def test_identity_reply_keeps_the_pending_need():
    assert choose_planner(state("0901234567", pending_need="chốt máy AirPure Y"))[0] == "order"
    assert choose_planner(state("bảo hành bao lâu", pending_need="chốt máy"))[0] == "care"
    assert choose_planner(state("máy này công suất bao nhiêu", pending_need="chốt máy"))[0] == "consultation"


def runtime():
    return TurnRuntime(session_id="S000001", turn_id="S000001-T001", call_date="2026-10-15",
                       customer_text="x", started_ns=1)


def test_dispatch_only_records_the_route_and_acknowledges_once(monkeypatch):
    monkeypatch.setenv("FAST_ACK_ENABLED", "true")
    turn, acks = runtime(), []
    turn.on_ack = acks.append
    token = current_turn.set(turn)
    try:
        current = state("chốt đơn cho chị", call_brief={"honorific": "chị"})
        assert dispatch_node(current) == {"planner_route": "order", "planner_route_reason": "order_words", "planner_switched": False}
        dispatch_node(current)
    finally:
        current_turn.reset(token)
    assert acks == ["Dạ, em kiểm tra giúp chị ngay ạ."]
    # The acknowledgement is not an answer segment and does not start answer timing.
    assert turn.emitted_segments == [] and turn.first_answer_ns is None
    assert turn.router_decision["planner"] == "order"


@pytest.mark.parametrize("enabled, text, lookups", [("false", "chốt đơn", []), ("true", "chào em", [])])
def test_no_acknowledgement_when_disabled_or_nothing_to_wait_for(monkeypatch, enabled, text, lookups):
    monkeypatch.setenv("FAST_ACK_ENABLED", enabled)
    turn, acks = runtime(), []
    turn.on_ack = acks.append
    token = current_turn.set(turn)
    try:
        dispatch_node(state(text, lookup_questions=lookups))
    finally:
        current_turn.reset(token)
    assert acks == []


def test_misroute_rate_counts_only_turns_the_tools_decide(tmp_path):
    trace = tmp_path / "full.jsonl"
    rows = [{"scenario_id": "S", "call": "call_1", "turn": n, "customer_text": "x", "tool_calls": calls}
            for n, calls in enumerate([[{"name": "order.create", "args": {}}], [{"name": "schedule.callback"}],
                                       [{"name": "pricing.get_quote"}]], 1)]
    trace.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    trace.with_suffix(".diagnostics.jsonl").write_text("".join(json.dumps(
        {"scenario_id": "S", "call": "call_1", "turn": n,
         "evidence": {"router_decision": {"planner": "order", "reason": "order_words"}}}) + "\n" for n in (1, 2, 3)),
        encoding="utf-8")
    result = report(trace)
    assert result["routed_turns"] == 3 and result["decided_turns"] == 2 and result["misroute_rate_pct"] == 50.0
