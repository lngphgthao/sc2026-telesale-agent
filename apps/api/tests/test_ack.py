"""Câu mở lời cố định sau 1,5 s và các ý cần nhắc lại ở lượt đầu cuộc gọi lại."""
import time

import pytest
from langchain_core.messages import HumanMessage

from vectoriis.agent import ack
from vectoriis.agent.opening import returning_points
from vectoriis.agent.runtime import TurnRuntime


@pytest.mark.parametrize("text,honorific,expected", [
    ("Máy này bảo hành mấy tháng vậy em?", "cô", "Dạ, cô chờ em kiểm tra chút ạ."),
    ("Ừ cô lấy mẫu đấy, giao về Cầu Giấy.", "cô", "Dạ, em lên thông tin cho cô ngay ạ."),
    ("Alo em, chị muốn hỏi về giày Urban Classic.", "", "Dạ, chị chờ em một chút ạ."),
    ("gọi cho chị Dung giúp mình, giá sao?", "", "Dạ, mình chờ em kiểm tra chút ạ."),
    ("Thôi cô chưa mua đâu, cảm ơn em nhé.", "cô", ""),
    ("", "cô", ""),
])
def test_pick_line(text, honorific, expected):
    assert ack.pick_line(text, honorific) == expected


def test_line_is_not_repeated():
    first = ack.pick_line("Giá bao nhiêu em?", "anh")
    assert ack.pick_line("Giá bao nhiêu em?", "anh", first) != first


def _runtime(heard):
    runtime = TurnRuntime(session_id="s", turn_id="t", call_date="2026-10-01", customer_text="x",
                          started_ns=time.perf_counter_ns())
    runtime.on_ack = heard.append
    return runtime


def test_line_waits_for_the_delay_and_is_dropped_when_the_answer_is_faster(monkeypatch):
    monkeypatch.setenv("ACK_DELAY_MS", "150")
    slow, fast = [], []
    runtime = _runtime(slow)
    timer = ack.start(runtime, "slow", "Giá bao nhiêu em?")
    assert slow == []
    timer.join(2)
    assert len(slow) == 1 and runtime.ack_ns

    runtime = _runtime(fast)
    timer = ack.start(runtime, "fast", "Giá bao nhiêu em?")
    runtime.emit("Dạ giá 1 triệu ạ.")
    timer.join(2)
    assert fast == [] and runtime.ack_ns is None


def test_closed_turn_says_nothing():
    heard = []
    runtime = _runtime(heard)
    runtime.close_acknowledgement()
    assert runtime.acknowledge("Dạ.") is False and heard == []


def test_returning_points_cover_blocker_and_competitor_price():
    state = {"messages": [HumanMessage(content="gọi lại")],
             "call_brief": {"is_returning": True, "profile_facts": {
                 "room_area_m2": 15, "blocker": "can_hoi_nguoi_nha", "competitor_price_vnd": 4_900_000}},
             "current_call_context": {"slots": {"room_area_m2": {"status": "active", "value": 25}}}}
    assert returning_points(state) == ["phòng khoảng 25 mét vuông", "cần hỏi ý người nhà",
                                       "thấy bên kia báo 4.900.000 đồng"]
    state["messages"].append(HumanMessage(content="còn hàng không"))
    assert returning_points(state) == []
