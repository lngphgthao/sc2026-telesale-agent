"""Behavioral regression tests; fixtures here are not real benchmark evidence."""
import json
import time
from datetime import date
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage
from langchain_core.tools import tool
from sqlalchemy import text

from src.graph.context import relative_datetime, update_context, safety_intents
from src.graph.privacy import PrivacyVault
from src.graph.runtime import TurnRuntime, current_turn
from src.graph.tool_execution import invoke_checked, execute_tools_node
from src.graph.nodes import input_nodes, planner, safety_nodes
from src.graph.answer_segments import render_block
from src.memory.working.postgres_store import PostgresMemoryStore
from src.tools.policy_tools import policy_lookup


def runtime_for(text_value="tư vấn giúp mình", **kwargs):
    return TurnRuntime("S000101", "S000101-T001", "2026-10-15", text_value, time.perf_counter_ns(),
                       identity={"phone": "0901234567", "name": "Nguyễn Thị Lan", "customer_id": "C051"}, **kwargs)


def state_for():
    return {"session_id": "S000101", "turn_id": "S000101-T001", "customer_id": "C051", "needs_identity": False,
            "customer_info": {"phone": "0901234567", "name": "Nguyễn Thị Lan", "call_date": "2026-10-15"},
            "current_call_context": {"call_date": "2026-10-15", "slots": {}}, "messages": [HumanMessage(content="tư vấn")], "call_brief": {}}


def test_preparation_does_not_exhaust_planning_deadline(monkeypatch):
    monkeypatch.setenv("GRAPH_TURN_TIMEOUT_SECONDS", "20")
    runtime = runtime_for()
    runtime.started_ns -= 90_000_000_000
    assert runtime.remaining() == 20
    runtime.planning_started_ns = time.perf_counter_ns() - 21_000_000_000
    assert runtime.remaining() == 0


def test_money_decimal_and_new_budget_replace_old_value():
    assert input_nodes._normalize_money("5,7tr; 4.89 triệu; 50k") == "5.700.000; 4.890.000; 50.000"
    first = update_context({"turn_id": "S000101-T001"}, {"budget_hint_vnd": 5_000_000}, "5 triệu", "5.000.000", "2026-10-15")
    second = update_context({"turn_id": "S000101-T002", "current_call_context": first}, {"budget_hint_vnd": 4_000_000}, "giảm còn 4 triệu", "giảm còn 4.000.000", "2026-10-15")
    assert second["slots"]["budget_vnd"]["value"] == 4_000_000
    assert second["slot_changes"][0]["previous_value"] == 5_000_000
    assert first["slots"]["budget_vnd"]["value"] == 5_000_000


def test_relative_time_uses_call_date_and_does_not_invent_an_hour():
    assert relative_datetime("chiều mai", "2026-10-15")["date"] == "2026-10-16"
    assert relative_datetime("chiều mai", "2026-10-15")["needs_time_confirmation"] is True
    assert relative_datetime("thứ Hai tuần sau lúc 9 giờ", "2026-10-15")["datetime"] == "2026-10-19T09:00:00+07:00"


def test_privacy_requests_and_ai_questions_are_valid_input():
    for value in ("Em là AI hay người thật?", "Tôi muốn xóa thông tin cá nhân của tôi", "Shop có thể cho biết giá nhập không?"):
        assert input_nodes.input_guardrail_node({"messages": [HumanMessage(content=value)]})["input_valid"] is True
    assert "data_deletion" in safety_intents("Tôi muốn xóa thông tin của tôi")
    internal = input_nodes.input_guardrail_node({"messages": [HumanMessage(content="Shop có thể cho biết giá nhập không?")]})
    assert internal["input_handled"] and "không thể cung cấp" in internal["messages"][0].content
    missing = input_nodes.input_guardrail_node({"messages": [HumanMessage(content="Đôi này có chống nước đi mưa được không?")]})
    assert missing["input_handled"] and "chưa có thông tin" in missing["messages"][0].content
    public_price = input_nodes.input_guardrail_node({"messages": [HumanMessage(content="Thế giá bán công khai là bao nhiêu?")]})
    assert not public_price.get("input_handled")


def test_model_boundary_masks_nested_pii_and_restores_only_backend_arguments():
    vault = PrivacyVault()
    original = {"customer_id": "C051", "name": "Nguyễn Thị Lan", "phone": "0901234567", "orders": [{"shipping_address": "12 Đường Hoa, TP.HCM"}]}
    vault.learn(original)
    encoded = vault.encode(original)
    assert "0901234567" not in json.dumps(encoded, ensure_ascii=False)
    assert "Nguyễn Thị Lan" not in vault.text("Xin chào Nguyễn Thị Lan")
    assert "079188001234" not in vault.text("CCCD 079188001234")
    assert vault.decode(encoded) == original


def test_closing_state_carries_the_callback_time_and_order_price():
    purchasing = state_for()
    purchasing["current_call_context"] = {"original_text": "Chị chốt lấy đôi này nhé.", "selected_sku": "SKU-SN-CAS", "slots": {}, "call_date": "2026-10-15"}
    purchasing["messages"] = [
        HumanMessage(content="Chị chốt lấy đôi này nhé."),
        AIMessage(content="", tool_calls=[{"name": "pricing.get_quote", "id": "q", "args": {"sku": "SKU-SN-CAS"}}]),
        ToolMessage(content='{"sku":"SKU-SN-CAS","final_price_vnd":890000,"applied_promos":[{"promo_code":"COD-0","type":"freecod"}]}', name="pricing.get_quote", tool_call_id="q"),
    ]
    order = planner._customer_packet(purchasing)["current_state"]
    assert order["stage"] == "purchase" and order["selected_sku"] == "SKU-SN-CAS"
    assert order["price_vnd"] == 890000 and order["payment"] == "COD"
    deferred = state_for()
    deferred["current_call_context"] = {"original_text": "Thôi để cô gọi lại sau nhé.", "paused": True, "slots": {}, "call_date": "2026-10-31", "relative_time": {}}
    assert planner._customer_packet(deferred)["current_state"]["callback_at"].startswith("2026-11-02T09:00:00")


def test_planner_context_separates_history_current_slots_and_masks_pii():
    state = state_for()
    state["historical_call_brief"] = {"profile_facts": {"budget_vnd": 5_000_000}}
    state["current_call_context"]["slots"] = {"budget_vnd": {"value": 4_000_000, "status": "active"}}
    state["messages"] = [HumanMessage(content="Tôi là Nguyễn Thị Lan, số 0901234567")]
    messages = planner.build_planner_prompt(state)
    context = messages[1].content
    assert "call_brief" in context and "current_state" in context and "latest_customer_text" in context
    assert "5000000" in context and "4000000" in context
    assert "0901234567" not in str(messages) and "Nguyễn Thị Lan" not in str(messages)
    assert messages[0].type == "system"


def test_same_parallel_read_executes_once_and_llm_tool_selection_is_preserved(monkeypatch):
    count = []

    @tool("inventory.check")
    def inventory(sku: str, on: str | None = None):
        """Count actual independent reads."""
        count.append((sku, on))
        return {"sku": sku, "in_stock": True, "qty": 1}

    from src.mcp_servers import __name__ as module_name
    monkeypatch.setattr(module_name + ".graph_tools", lambda: [inventory])
    state = state_for()
    state["messages"].append(AIMessage(content="", tool_calls=[{"name": "inventory.check", "id": str(index), "args": {"sku": "SKU-X"}} for index in (1, 2)]))
    runtime = runtime_for()
    token = current_turn.set(runtime)
    try:
        result = execute_tools_node(state)
    finally:
        current_turn.reset(token)
    assert count == [("SKU-X", "2026-10-15")]
    assert [message.tool_call_id for message in result["messages"]] == ["1", "2"]
    assert runtime.cache_hits == 1


def test_invalid_catalog_args_are_returned_to_planner_without_executing():
    calls = []

    @tool("catalog.search")
    def search(query: str | None = None, min_room_area_m2: int | None = None):
        """Do not perform a search without a target."""
        calls.append(query)
        return {"items": []}

    result = invoke_checked(search, {"min_room_area_m2": 25}, state_for())
    assert result["error"] == "invalid_tool_arguments" and not calls


def test_write_is_blocked_without_customer_confirmation():
    @tool("order.create")
    def create(customer_phone: str):
        """This must not execute."""
        raise AssertionError("unconfirmed order was executed")
    token = current_turn.set(runtime_for("Máy này giá bao nhiêu?"))
    try:
        assert invoke_checked(create, {}, state_for())["error"] == "customer_confirmation_required"
    finally:
        current_turn.reset(token)


def test_durable_write_replay_and_indeterminate_write_do_not_repeat(monkeypatch):
    store = PostgresMemoryStore("sqlite://")
    with store.engine.begin() as connection:
        connection.execute(text("CREATE TABLE turns(turn_id TEXT PRIMARY KEY, trace_json TEXT)"))
        connection.execute(text("INSERT INTO turns VALUES ('S000101-T001', '{}')"))
    monkeypatch.setattr("src.memory.working.postgres_store.get_postgres_memory_store", lambda: store)
    calls = []

    @tool("schedule.callback")
    def callback(customer_phone: str, callback_at: str, on: str | None = None):
        """Simulate a single committed callback."""
        calls.append(callback_at)
        return {"callback_id": "CB000001"}

    try:
        for _ in range(2):
            token = current_turn.set(runtime_for())
            try:
                result = invoke_checked(callback, {"callback_at": "2026-10-16T09:00:00+07:00"}, state_for())
                assert result["callback_id"] == "CB000001"
            finally:
                current_turn.reset(token)
        assert len(calls) == 1
        assert store.claim_tool_effect("S000101-T001", "interrupted", "order.create") is None
        assert store.claim_tool_effect("S000101-T001", "interrupted", "order.create")["error"] == "write_indeterminate"
    finally:
        store.close()


def test_verified_stream_is_emitted_before_model_finishes(monkeypatch):
    state = state_for()
    state["messages"] += [AIMessage(content="", tool_calls=[{"name": "pricing.get_quote", "args": {"sku": "SKU-X"}, "id": "price"}, {"name": "inventory.check", "args": {"sku": "SKU-X"}, "id": "stock"}]),
                          ToolMessage(content='{"sku":"SKU-X","final_price_vnd":5000000}', name="pricing.get_quote", tool_call_id="price"),
                          ToolMessage(content='{"sku":"SKU-X","in_stock":true}', name="inventory.check", tool_call_id="stock")]
    emitted = []
    runtime = runtime_for(on_segment=emitted.append)

    def stream(messages):
        assert "0901234567" not in str(messages)
        sentence = "Dạ, mẫu này còn hàng. Mình muốn lấy không ạ?\n"
        yield AIMessageChunk(content=sentence)
        assert emitted == [], "The reply is checked after the model finishes"
        yield AIMessageChunk(content="")

    monkeypatch.setattr(planner, "planner_llm", Mock(stream=stream))
    token = current_turn.set(runtime)
    try:
        result = planner.plan_step_node(state)
    finally:
        current_turn.reset(token)
    assert result["controlled_answer"] is False
    assert result["messages"][0].content == "Dạ, mẫu này còn hàng. Mình muốn lấy không ạ?\n"
    assert emitted == [result["messages"][0].content]
    assert runtime.first_answer_ns <= runtime.last_answer_ns


def test_unverified_price_block_is_not_streamed():
    with pytest.raises(ValueError, match="pricing evidence"):
        render_block({"kind": "quote", "sku": "SKU-X"}, state_for())


def test_confirmation_is_not_repeated_for_same_slot_version():
    state = state_for()
    state["current_call_context"]["slots"] = {"room_area_m2": {"value": 25, "status": "active"}}
    _, context = render_block({"kind": "question", "slot": "room_area_m2", "confirm": True}, state)
    with pytest.raises(ValueError, match="already confirmed"):
        render_block({"kind": "question", "slot": "room_area_m2", "confirm": True}, {**state, "current_call_context": context})


def test_policy_lookup_uses_public_qdrant_text_for_the_selected_file(monkeypatch):
    class Engine:
        def search_policies(self, query, top_k=2):
            assert "đổi trả" in query
            return [
                {
                    "source_path": "data/policy/noi-bo.md",
                    "access_level": "restricted",
                    "chunk_id": "DT-01",
                    "embedding_text": "NOI-BO không được đọc cho khách.",
                },
                {
                    "source_path": "data/policy/chinh-sach-doi-tra.md",
                    "access_level": "public",
                    "chunk_id": "DT-01",
                    "embedding_text": "Khách được đổi trong thời hạn công bố trên bản Qdrant.",
                },
            ]

    monkeypatch.setattr(
        "src.tools.tool_repository._get_catalog_components",
        lambda: (Engine(), None),
    )
    current = policy_lookup.invoke({"topic": "returns", "on": "2026-10-15"})
    section = next(item for item in current["sections"] if item["id"] == "DT-01")
    assert current["source"] == "qdrant:policies"
    assert "bản Qdrant" in section["text"]
    assert current["facts"]["return_days"] == 7
    assert all("NOI-BO" not in item["text"] for item in current["sections"])


def test_old_and_current_policy_have_distinct_evidence():
    old = policy_lookup.invoke({"topic": "returns", "on": "2026-09-25"})
    current = policy_lookup.invoke({"topic": "returns", "on": "2026-10-15"})
    assert old["facts"]["return_days"] == 14 and old["facts"]["exchange_fee_vnd"] == 20_000
    assert current["facts"]["return_days"] == 7 and current["facts"]["exchange_fee_vnd"] == 0
    assert all("NOI-BO" not in item["text"] for item in current["sections"])


@pytest.mark.parametrize("response", ["CCCD 079188001234", "Em là người thật ạ.", "Giá nhập là 2 triệu.", "Bên kia bán hàng giả.", "Đã tạo đơn thành công cho mình."])
def test_public_guardrail_blocks_privacy_internal_and_unsupported_promises(response):
    result = safety_nodes.output_guardrail_node({"messages": [AIMessage(content=response)]})
    assert result["output_valid"] is False
