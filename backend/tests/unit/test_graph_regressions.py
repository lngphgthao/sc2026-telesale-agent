"""Regression contracts from failed real traces; fixtures are not benchmark runs."""
import json
import time
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.tools import tool
from sqlalchemy import text

from src.graph.context import update_context
from src.graph.runtime import TurnRuntime, current_turn
from src.graph.nodes import input_nodes, planner, safety_nodes, persistence_nodes
from src.graph.answer_segments import render_block
from src.graph.evidence import reusable_evidence
from src.graph.tool_execution import invoke_checked
from src.memory.working.postgres_store import PostgresMemoryStore


def state():
    return {"session_id": "S000801", "turn_id": "S000801-T002", "customer_id": "C051",
            "customer_info": {"phone": "0901234567", "name": "Loan", "call_date": "2026-10-15"},
            "messages": [HumanMessage(content="tư vấn giúp mình")], "current_call_context": {"slots": {}}, "call_brief": {}}


@pytest.fixture
def runtime():
    value = TurnRuntime("S000801", "S000801-T002", "2026-10-15", "tư vấn", time.perf_counter_ns())
    token = current_turn.set(value)
    try:
        yield value
    finally:
        current_turn.reset(token)


@pytest.mark.parametrize("utterance,expected", [
    ("Alo, cô là Loan đây em ơi, hôm nay cô gọi tìm áo", "Loan"),
    ("Chào em, chị Nguyễn Thị Hồng đây, khách mua hàng trước", "Nguyễn Thị Hồng"),
    ("Chào em, c là Hoa đây", "Hoa"),
    ("Cô tính mua cho cháu mặc đi học", None),
    ("nó thích màu gì", None),
])
def test_names_are_identity_evidence_not_sentences(utterance, expected):
    assert input_nodes._extract_name(utterance) == expected


def test_supplied_name_is_sent_to_crm_and_channel_identity_is_not_queried_twice(monkeypatch):
    store = Mock()
    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: store)
    crm = Mock(return_value={"found": True, "customer_id": "C051", "name": "Loan", "phone": "0901234567"})
    monkeypatch.setattr(input_nodes, "crm_get_customer", Mock(invoke=crm))
    value = {**state(), "customer_id": None, "customer_info": {"zalo_id": "fixture-channel"},
             "messages": [HumanMessage(content="Cô là Loan đây em ơi")]}
    result = input_nodes.resolve_identity_node(value)
    assert result["customer_id"] == "C051"
    assert crm.call_count == 1 and crm.call_args.args[0]["name"] == "Loan"


def test_unresolved_identity_does_not_requery_without_new_discriminator(monkeypatch):
    crm = Mock(return_value={"found": False, "ambiguous": True})
    monkeypatch.setattr(input_nodes, "crm_get_customer", Mock(invoke=crm))
    value = {**state(), "customer_id": None, "customer_info": {"phone": "0901234567"}}
    first = input_nodes.resolve_identity_node(value)
    second = input_nodes.resolve_identity_node({**value, **first, "messages": [HumanMessage(content="Ngân sách khoảng 7 triệu")],
                                                "missing_identity_fields": ["name"]})
    assert crm.call_count == 1 and second["identity_status"] == "ambiguous"
    input_nodes.resolve_identity_node({**value, **second, "messages": [HumanMessage(content="Cô là Loan")], "missing_identity_fields": ["name"]})
    assert crm.call_count == 2 and crm.call_args.args[0]["name"] == "Loan"


def test_identity_restoration_drops_superseded_customer_and_clears_attempts():
    from src.api.routers.graph_runner import _restore_identity_from_events
    events = [{"payload": {"identity": {"customer_id": "C051", "name": "Loan", "identity_attempts": 2, "missing_identity_fields": ["name"]}}},
              {"payload": {"identity": {"customer_id": None, "name": "Hoa", "identity_attempts": 0, "missing_identity_fields": []}}}]
    result = _restore_identity_from_events(events)
    assert result["customer_id"] is None and result["customer_info_patch"]["name"] == "Hoa"
    assert result["identity_attempts"] == 0 and result["missing_identity_fields"] == []


def test_cached_quote_passes_both_renderer_and_guardrail(runtime, monkeypatch):
    value = state()
    runtime.executed_tools = [{"name": "pricing.get_quote", "args": {"sku": "SKU-X", "qty": 1, "on": "2026-10-15"},
                               "result": {"sku": "SKU-X", "final_price_vnd": 690000}}]
    entries = reusable_evidence({**value, "turn_id": "S000801-T001"})
    runtime.executed_tools = []
    value["tool_evidence"] = entries
    runtime.on_segment = Mock()
    monkeypatch.setattr(planner, "planner_llm", Mock(stream=lambda _: iter([AIMessageChunk(content="Dạ giá hiện tại là 690.000 đồng ạ.\n")])))
    result = planner.plan_step_node(value)
    assert not result["answer_block_errors"] and result["controlled_answer"] is False
    assert "690.000" in result["messages"][0].content
    value["messages"].extend(result["messages"])
    assert safety_nodes.output_guardrail_node({**value, **result, "messages": value["messages"]})["output_valid"]


def test_pretty_manifest_and_duplicate_prices_do_not_repeat_text(runtime, monkeypatch):
    value = state()
    runtime.executed_tools = [{"name": name, "args": {"sku": "SKU-X"}, "result": output} for name, output in
                             [("pricing.get_quote", {"sku": "SKU-X", "final_price_vnd": 690000}), ("inventory.check", {"sku": "SKU-X", "in_stock": True})]]
    sentence = "Dạ giá hiện tại là 690.000 đồng ạ.\n"
    monkeypatch.setattr(planner, "planner_llm", Mock(stream=lambda _: iter([AIMessageChunk(content=sentence)])))
    runtime.on_segment = Mock()
    result = planner.plan_step_node(value)
    assert not result["answer_block_errors"]
    assert result["messages"][0].content == sentence
    assert runtime.on_segment.call_count == 1


def test_bad_contract_returns_actionable_feedback_before_retry(runtime, monkeypatch):
    monkeypatch.setattr(planner, "planner_llm", Mock(invoke=lambda _: AIMessage(content='{"kind":"quote","sku":"SKU-X"}')))
    result = planner.plan_step_node(state())
    assert "JSON" in result["guardrail_feedback"]
    assert "call_brief" in str(planner.build_planner_prompt({**state(), **result}))
    assert "answer_manifest" not in planner.PLANNER_SYSTEM_PROMPT


def test_known_old_address_is_not_asked_again_and_requires_delivery_confirmation():
    value = state()
    context = update_context(value, {}, "Nhà mình có lưu địa chỉ cũ của c là 12 ngõ 38 Hoàng Cầu, Đống Đa, Hà Nội ko em?", "", "2026-10-15")
    assert context["slots"]["address"]["value"] == "12 ngõ 38 Hoàng Cầu, Đống Đa, Hà Nội"
    assert context["slots"]["address"]["requires_delivery_confirmation"]
    lookup, _ = render_block({"kind": "question", "slot": "address"}, {**value, "current_call_context": context})
    assert "chưa tìm thấy địa chỉ" in lookup
    confirmation, _ = render_block({"kind": "question", "slot": "address", "confirm": True}, {**value, "current_call_context": context})
    assert "Hoàng Cầu" not in confirmation
    confirmed = update_context({**value, "current_call_context": context}, {}, "Gửi hàng về địa chỉ đó giúp c nha", "", "2026-10-15")
    assert not confirmed["slots"]["address"]["requires_delivery_confirmation"]


def test_customer_pause_is_not_swallowed_before_a_callback_can_be_booked():
    value = state()
    value["messages"] = [HumanMessage(content="Để chị xem lại đã rồi có gì chị nhắn lại sau nha.")]
    result = input_nodes.input_guardrail_node(value)
    assert not result.get("input_handled")


def test_handoff_is_durable_once_per_session_even_when_brief_changes(runtime, monkeypatch):
    store = PostgresMemoryStore("sqlite://")
    with store.engine.begin() as connection:
        connection.execute(text("CREATE TABLE turns(turn_id TEXT PRIMARY KEY, trace_json TEXT)"))
        connection.execute(text("INSERT INTO turns VALUES ('S000801-T001', '{}'), ('S000801-T002', '{}')"))
    monkeypatch.setattr("src.memory.working.postgres_store.get_postgres_memory_store", lambda: store)
    calls = []
    @tool("handoff.transfer")
    def transfer(brief: dict):
        """Count actual handoff effects in a local contract fixture."""
        calls.append(brief)
        return {"ticket_id": "TK000001", "status": "queued"}
    try:
        first = invoke_checked(transfer, {"brief": {"summary": "one"}}, state())
        runtime.turn_id = "S000801-T003"
        runtime.write_results.clear()
        second = invoke_checked(transfer, {"brief": {"summary": "two"}}, state())
        assert first == second and len(calls) == 1
    finally:
        store.close()


def test_confirmed_address_commits_only_with_customer_provenance():
    fact = {"value": "12 Đường Hoa", "status": "active", "source_turn_id": "S000801-T001", "requires_delivery_confirmation": True}
    event = {"event_id": "S000801-T001", "payload": {"current_call_context": {"slots": {"address": fact}, "call_date": "2026-10-15"}}}
    assert persistence_nodes._successful_profile_updates([event]) == []
    fact["requires_delivery_confirmation"] = False
    assert persistence_nodes._successful_profile_updates([event])[0]["key"] == "address"


def test_same_call_reuses_memory_snapshot_but_current_slots_win(runtime, monkeypatch):
    value = state()
    brief = input_nodes.CallBrief(customer_id="C051", customer_phone="0901234567", customer_name="Loan",
                                  session_id=value["session_id"], is_returning=False, n_previous_sessions=0,
                                  suggested_opening="Chào mình", suggested_next_action="Tư vấn", generated_at="2026-10-15T00:00:00+07:00", latency_ms=10).model_dump(mode="json")
    runtime.session_events = [{"event_id": "S000801-T001", "payload": {"call_brief": brief}}]
    store = Mock()
    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: store)
    monkeypatch.setattr(input_nodes, "get_profile_store", Mock(side_effect=AssertionError("must not reread profile within same call")))
    value["current_call_context"]["slots"] = {"budget_vnd": {"value": 7000000, "status": "active"}}
    result = input_nodes.build_call_brief_node(value)
    assert result["call_brief"]["profile_facts"]["budget_vnd"] == 7000000
    assert "budget_vnd" in result["call_brief"]["must_not_ask"]
    store.get_recent_episodes.assert_not_called()


def test_product_focus_uses_the_mentioned_product_not_last_recommendation():
    value = state()
    value["historical_call_brief"] = {"products_advised": [{"sku": "SKU-JK-WND", "name": "Áo khoác gió Windbreak"},
                                                           {"sku": "SKU-JK-DWN", "name": "Áo phao lông vũ Warmly"}]}
    context = update_context(value, {}, "Chị muốn mua lại Áo khoác gió Windbreak", "", "2026-10-15")
    assert context["interested_sku"] == "SKU-JK-WND"
    assert context["selected_sku"] is None


def test_nested_private_slot_is_masked_at_model_boundary():
    value = state()
    value["current_call_context"]["slots"] = {"address": {"value": "12 ngõ 38 Hoàng Cầu", "status": "active"}}
    assert "Hoàng Cầu" not in str(planner.build_planner_prompt(value))


def test_explicit_callback_request_is_not_treated_as_customer_hanging_up():
    result = input_nodes.input_guardrail_node({"messages": [HumanMessage(content="Em gọi lại cho chị sau nhé") ]})
    assert not result.get("input_handled")


def test_generic_question_is_blocked_after_product_need_is_known():
    value = state()
    value["current_call_context"] = update_context(value, {}, "Cô cần áo cho cháu đi học", "", "2026-10-15")
    with pytest.raises(ValueError, match="already known"):
        render_block({"kind": "question", "slot": "need"}, value)
    assert "size" in render_block({"kind": "question", "slot": "size"}, value)[0]


def test_shopping_change_does_not_trigger_old_order_policy(runtime):
    from src.tools.policy_tools import policy_lookup
    runtime.customer_text = "Nhu cầu thay đổi, áo cũ không còn hợp nữa"
    result = invoke_checked(policy_lookup, {"topic": "returns", "order_id": "O000001"}, state())
    assert result["error"] == "policy_context_confirmation_required"
    assert invoke_checked(policy_lookup, {"topic": "returns"}, state())["error"] == "policy_context_confirmation_required"


def test_planner_crm_read_reuses_resolution_even_with_required_call_date(runtime):
    value = state()
    resolved = {"found": True, "customer_id": "C051", "name": "Loan"}
    value["current_call_context"]["_identity_lookup"] = {"args": {"phone": "0901234567", "name": "Loan"}, "result": resolved}
    @tool("crm.get_customer")
    def crm(phone: str, name: str | None = None, on: str | None = None):
        """Fail if the current call's already-resolved identity is queried again."""
        raise AssertionError("duplicate CRM lookup")
    assert invoke_checked(crm, {"phone": "0901234567", "name": "Loan"}, value) == resolved
    assert runtime.cache_hits == 1


def test_replacement_switches_only_when_the_focused_product_is_unavailable():
    value = state()
    presented = [{"sku": "SKU-OLD", "name": "Áo cũ", "in_stock": True}, {"sku": "SKU-NEW", "name": "Áo mới", "in_stock": True}]
    value["current_call_context"] = {"slots": {}, "interested_sku": "SKU-OLD", "presented_products": presented}
    context = update_context(value, {}, "Chị chốt lấy mẫu thay thế mới nhất, em lên đơn nhé", "", "2026-10-15")
    assert context["selected_sku"] is None
    assert context["replacement_unresolved"] is True
    presented[0]["in_stock"] = False
    context = update_context(value, {}, "Chị chốt lấy mẫu thay thế mới nhất, em lên đơn nhé", "", "2026-10-15")
    assert context["selected_sku"] == "SKU-NEW"
    presented.append({"sku": "SKU-OTHER", "name": "Áo khác", "in_stock": True})
    context = update_context(value, {}, "Chị chốt lấy mẫu thay thế, em lên đơn nhé", "", "2026-10-15")
    assert context["selected_sku"] is None


def test_purchase_keeps_the_available_product_when_only_an_alternative_was_quoted():
    value = state()
    value["current_call_context"] = {
        "slots": {},
        "interested_sku": "SKU-JK-WND",
        "presented_products": [{"sku": "SKU-JK-DWN", "name": "Áo phao lông vũ Warmly", "in_stock": True, "price_quoted_vnd": 1490000}],
        "product_status": {"SKU-JK-WND": {"in_stock": True, "discontinued": False}},
    }
    utterance = "Chị chốt lấy mẫu thay thế mới nhất nhé, em lên đơn rồi gửi hàng về địa chỉ đó giúp chị nha."
    context = update_context(value, {}, utterance, "", "2026-10-15")
    assert context["selected_sku"] is None
    assert context["replacement_unresolved"] is True


def test_named_product_stays_the_search_target_on_the_next_turn(runtime):
    from langchain_core.tools import tool
    from src.graph.tool_execution import prepare_args

    @tool("catalog.search")
    def search(query: str | None = None, sku: str | None = None, category: str | None = None, on: str | None = None):
        """Lookup."""
        return {"items": []}

    value = state()
    named = update_context(value, {}, "cái Áo khoác gió Windbreak hồi trước mua không còn hợp nữa", "", "2026-10-15")
    assert named["interested_sku"] == "SKU-JK-WND"
    value["current_call_context"] = named
    value["current_call_context"]["original_text"] = "Chị muốn xem lại các lựa chọn khác bên mình"
    runtime.customer_text = value["current_call_context"]["original_text"]
    value["call_brief"] = {"products_advised": [{"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X"}]}
    with pytest.raises(ValueError, match="different product"):
        prepare_args(search, {"query": "máy lọc không khí"}, value)

    runtime.customer_text = "Chị thấy mẫu này làm bằng vải lưới với đế EVA đúng không em?"
    value["current_call_context"] = {"slots": {}, "interested_sku": "SKU-SN-CAS", "original_text": runtime.customer_text}
    args = prepare_args(search, {"query": "vải lưới đế EVA"}, value)
    assert args["sku"] == "SKU-SN-CAS"


def test_only_the_named_product_keeps_a_spoken_price():
    from langchain_core.messages import ToolMessage
    from src.graph.answer_segments import focus_answer_blocks

    value = state()
    value["current_call_context"] = {"slots": {}, "original_text": "Chị đang tìm một đôi giày sneaker để đi lại hằng ngày thôi."}
    value["messages"] = [
        HumanMessage(content=value["current_call_context"]["original_text"]),
        AIMessage(content="", tool_calls=[{"id": "search", "name": "catalog.search", "args": {"query": "giày sneaker"}}]),
        ToolMessage(
            content=json.dumps({"items": [{"sku": "SKU-SN-RUN1", "name": "RunLite"}, {"sku": "SKU-SN-CAS", "name": "Giày sneaker Urban Classic"}]}),
            name="catalog.search",
            tool_call_id="search",
        ),
        AIMessage(content="", tool_calls=[{"id": "stock", "name": "inventory.check", "args": {"sku": "SKU-SN-RUN1"}}]),
        ToolMessage(content=json.dumps({"sku": "SKU-SN-RUN1", "in_stock": True}), name="inventory.check", tool_call_id="stock"),
    ]
    assert focus_answer_blocks([{"kind": "quote", "sku": "SKU-SN-RUN1"}], value) == [{"kind": "inventory", "sku": "SKU-SN-RUN1"}]
    value["current_call_context"] = {
        "slots": {},
        "interested_sku": "SKU-JK-WND",
        "original_text": "Nếu mẫu đó hết thì bên em có những lựa chọn thay thế nào tương tự không",
    }
    blocks = focus_answer_blocks([
        {"kind": "quote", "sku": "SKU-JK-WND"},
        {"kind": "quote", "sku": "SKU-JK-DWN"},
    ], value)
    assert {"kind": "quote", "sku": "SKU-JK-WND"} in blocks
    assert {"kind": "inventory", "sku": "SKU-JK-DWN"} in blocks


def test_address_lookup_is_answered_without_demanding_a_new_address():
    value = state()
    context = update_context(
        value, {},
        "Mà nhà mình có lưu địa chỉ cũ của chị là 12 ngõ 38 Hoàng Cầu, Đống Đa, Hà Nội không em?",
        "", "2026-10-15",
    )
    assert context["address_inquiry"] is True
    value["current_call_context"] = context
    answer, _ = render_block({"kind": "question", "slot": "address"}, value)
    assert "chưa tìm thấy địa chỉ" in answer
    assert "cho em địa chỉ" not in answer


def test_address_is_confirmed_once_then_the_repeat_is_dropped():
    from src.graph.answer_segments import focus_answer_blocks

    value = state()
    context = update_context(value, {}, "Giao về 12 ngõ 38 Hoàng Cầu, Đống Đa, Hà Nội nhé", "", "2026-10-15")
    value["current_call_context"] = context
    answer, context = render_block({"kind": "question", "slot": "address", "confirm": True}, value)
    assert "xác nhận dùng địa chỉ" in answer
    value["current_call_context"] = context
    context = update_context(value, {}, "Gửi hàng về địa chỉ đó giúp chị nha.", "", "2026-10-15")
    value["current_call_context"] = context
    blocks = focus_answer_blocks([
        {"kind": "question", "slot": "address", "confirm": True},
        {"kind": "order"},
    ], value)
    assert blocks == [{"kind": "order"}]
    with pytest.raises(ValueError, match="already confirmed"):
        render_block({"kind": "question", "slot": "address", "confirm": True}, value)


def test_known_product_is_not_asked_again():
    value = state()
    value["call_brief"]["must_not_ask"] = ["product_advised"]
    with pytest.raises(ValueError, match="already known"):
        render_block({"kind": "question", "slot": "product_advised"}, value)
    value["call_brief"]["must_not_ask"] = []
    value["current_call_context"]["interested_sku"] = "SKU-JK-WND"
    with pytest.raises(ValueError, match="already known"):
        render_block({"kind": "question", "slot": "product_selection"}, value)
    value["current_call_context"].pop("interested_sku")
    assert "chọn sản phẩm" in render_block({"kind": "question", "slot": "product_selection"}, value)[0]


def test_confirming_an_unknown_address_asks_the_missing_slot_without_handoff():
    answer, context = render_block({"kind": "question", "slot": "address", "confirm": True}, state())
    assert "địa chỉ nhận hàng" in answer
    assert context["question_fallback"]["rendered_type"] == "open"
    assert safety_nodes.output_guardrail_node({**state(), "messages": [AIMessage(content=answer)], "controlled_answer": True})["output_valid"]


def test_catalog_returns_shortlist_without_appending_the_unranked_tail(monkeypatch):
    from src.tools import tool_repository
    from tests.integration.test_supabase_tools import FakeSupabase
    products = [{"sku": f"SKU-{i}", "name": f"Áo {i}", "category": "clothes", "list_price_vnd": 1000, "stock": 1} for i in range(29)]
    engine = Mock(search_products=lambda *args, **kwargs: products)
    reranker = Mock(rerank=lambda query, documents, top_n: documents[:top_n])
    monkeypatch.setattr(tool_repository, "_get_catalog_components", lambda: (engine, reranker))
    monkeypatch.setattr(tool_repository, "_get_supabase", lambda: FakeSupabase({"products": products, "product_variants": []}))
    result = tool_repository.catalog_search.invoke({"query": "Áo"})
    assert len(result["items"]) == 5


def test_deferred_callback_uses_the_next_business_morning_for_the_resolved_customer():
    from src.graph.context import default_callback_at
    from src.tools.tool_repository import choose_customer_id

    assert default_callback_at("2026-10-31").startswith("2026-11-02T09:00:00")
    assert choose_customer_id({"C034", "C035"}, "C034") == ("C034", None)
    assert choose_customer_id({"C034", "C035"}, None)[1] == "ambiguous"


def test_purchase_confirmation_supplies_the_named_in_stock_product(runtime):
    from src.graph.tool_execution import prepare_args, purchase_confirmed
    from src.tools.tool_repository import order_create

    utterance = "Chị chốt lấy một đôi Giày sneaker Urban Classic này nhé."
    assert purchase_confirmed(utterance)
    assert purchase_confirmed("Ok em giao giúp chị nhé.")
    assert purchase_confirmed("Dạ chị đồng ý.")
    assert not purchase_confirmed("Cô tính mua cho cháu, ngân sách tầm 7 triệu đổ lại")
    runtime.customer_text = utterance
    runtime.executed_tools = [{"name": "pricing.get_quote", "args": {"sku": "SKU-SN-CAS", "qty": 1},
                               "result": {"sku": "SKU-SN-CAS", "final_price_vnd": 890000, "applied_promos": [{"promo_code": "COD-0", "type": "freecod"}]}}]
    value = state()
    value["current_call_context"] = {
        "original_text": utterance, "selected_sku": "SKU-SN-CAS", "slots": {}, "call_date": "2026-10-15",
    }
    args = prepare_args(order_create, {"sku": "SKU-SN-CAS", "customer_phone": "0901234567"}, value)
    assert args["sku"] == "SKU-SN-CAS" and args["qty"] == 1 and args["payment"] == "COD" and args["price_vnd"] == 890000


def test_current_product_name_replaces_a_historical_category_search(runtime):
    from langchain_core.tools import tool
    from src.graph.tool_execution import prepare_args

    @tool("catalog.search")
    def search(query: str | None = None, sku: str | None = None, category: str | None = None, on: str | None = None):
        """Lookup."""
        return {"items": []}

    runtime.customer_text = "Dạo này cái Áo khoác gió Windbreak không còn hợp nữa"
    value = state()
    value["call_brief"] = {"products_advised": [{"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X"}]}
    with pytest.raises(ValueError, match="no longer fits"):
        prepare_args(search, {"query": "máy lọc không khí"}, value)
    runtime.customer_text = "Chị muốn xem lại các lựa chọn khác bên mình"
    with pytest.raises(ValueError, match="historical purchase"):
        prepare_args(search, {"query": "máy lọc không khí"}, value)


def test_each_turn_drops_labels_from_the_previous_turn():
    value = state()
    value["current_call_context"] = {
        "slots": {},
        "trace_labels": {
            "questions": [{"slot": "budget_vnd", "type": "open", "text": "Mình dự kiến ngân sách khoảng bao nhiêu để em tư vấn phù hợp ạ?"}],
            "claims": [{"field": "price_vnd", "value": 5200000}],
            "source": "rendered_blocks",
        },
    }
    context = update_context(value, {"budget_hint_vnd": 5000000}, "Nhà chị có bé nhỏ, ngân sách tầm 5 triệu thôi em.", "", "2026-10-15")
    assert "trace_labels" not in context
    assert context["slots"]["budget_vnd"]["value"] == 5000000
    assert context["slots"]["has_children"]["value"] is True
    paused = update_context(value, {}, "Ừ để chị hỏi ông xã rồi gọi lại em nhé.", "", "2026-10-15")
    assert paused["paused"] is True
    assert paused["slots"]["blocker"]["value"] == "cần hỏi chồng"


def test_room_need_is_compared_instead_of_repeating_stock():
    from langchain_core.messages import ToolMessage
    from src.graph.answer_segments import focus_answer_blocks

    value = state()
    items = [
        {"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X", "list_price_vnd": 4890000, "area_m2": 25, "attributes": {"room_area_m2": 25, "child_safe_lock": False}},
        {"sku": "SKU-AP-Y", "name": "Máy lọc không khí AirPure Y", "list_price_vnd": 5200000, "area_m2": 30, "attributes": {"room_area_m2": 30, "child_safe_lock": True}},
        {"sku": "SKU-SS-AX40", "name": "Máy lọc không khí Samsung AX40", "list_price_vnd": 6490000, "area_m2": 40, "attributes": {"room_area_m2": 40, "child_safe_lock": True}},
    ]
    value["messages"] = [
        HumanMessage(content="phòng 25 mét, có bé, ngân sách 5 triệu"),
        AIMessage(content="", tool_calls=[{"id": "s", "name": "catalog.search", "args": {}}]),
        ToolMessage(content=json.dumps({"items": items}), name="catalog.search", tool_call_id="s"),
        AIMessage(content="", tool_calls=[
            {"id": "qx", "name": "pricing.get_quote", "args": {"sku": "SKU-AP-X"}},
            {"id": "qy", "name": "pricing.get_quote", "args": {"sku": "SKU-AP-Y"}},
        ]),
        ToolMessage(content=json.dumps({"sku": "SKU-AP-X", "final_price_vnd": 4890000, "applied_promos": [{"promo_code": "GIFT-FILTER", "type": "gift", "gift_sku": "SKU-AP-FLT-X"}, {"promo_code": "COD-0", "type": "freecod"}]}), name="pricing.get_quote", tool_call_id="qx"),
        ToolMessage(content=json.dumps({"sku": "SKU-AP-Y", "final_price_vnd": 5200000, "applied_promos": []}), name="pricing.get_quote", tool_call_id="qy"),
    ]
    value["current_call_context"] = {
        "original_text": "Nhà chị có bé nhỏ, ngân sách tầm 5 triệu thôi em.",
        "slots": {
            "room_area_m2": {"status": "active", "value": 25},
            "budget_vnd": {"status": "active", "value": 5000000},
            "has_children": {"status": "active", "value": True},
        },
    }
    blocks = focus_answer_blocks([
        {"kind": "inventory", "sku": "SKU-AP-X"},
        {"kind": "inventory", "sku": "SKU-AP-X"},
    ], value)
    assert blocks == [{"kind": "need_fit"}]
    text, context = render_block(blocks[0], value)
    assert "AirPure X" in text and "4.890.000" in text
    assert "AirPure Y" in text and "5.200.000" in text and "cao hơn ngân sách 200.000" in text
    assert "Samsung" not in text
    assert "hiện còn hàng" not in text
    assert "size" not in text
    assert context["interested_sku"] == "SKU-AP-X"
    assert context["trace_labels"]["questions"][0]["slot"] == "product_selection"
    value["current_call_context"]["original_text"] = "Máy này có khuyến mãi gì không em?"
    value["current_call_context"]["interested_sku"] = "SKU-AP-X"
    promo_blocks = focus_answer_blocks([{"kind": "inventory", "sku": "SKU-AP-X"}], value)
    assert promo_blocks == [{"kind": "promotion", "sku": "SKU-AP-X"}]
    promo, _ = render_block(promo_blocks[0], value)
    assert "GIFT-FILTER" not in promo and "COD-0" not in promo and "SKU-" not in promo
    assert "Màng lọc" in promo and "thanh toán khi nhận hàng" in promo


def test_returning_reply_uses_spoken_facts_and_does_not_invent_a_size(runtime):
    from src.graph.nodes.input_nodes import LastSession, _build_suggested_opening

    opening = _build_suggested_opening(
        "Hoa", "chị",
        LastSession(session_id="S1", date="2026-10-15", channel="voice", summary="đã trao đổi", outcome="hen_goi_lai"),
        [{"sku": "SKU-AP-Y", "name": "Máy lọc không khí AirPure Y"}, {"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X"}],
        ["Ừ để chị hỏi ông xã rồi gọi lại em nhé."],
        {"room_area_m2": 25, "budget_vnd": 5000000},
    )
    assert "SKU-" not in opening
    assert "hỏi ông xã rồi gọi lại" not in opening
    assert "hỏi chồng" in opening and "25" in opening and "5.000.000" in opening
    agreed = "Thôi được, chị lấy cái đó, giao trong tuần này nhé."
    value = state()
    value["customer_id"] = "C001"
    value["current_call_context"] = update_context(
        {**value, "current_call_context": {"slots": {}, "interested_sku": "SKU-AP-X"}},
        {}, agreed, "", "2026-10-18",
    )
    assert value["current_call_context"]["selected_sku"] == "SKU-AP-X"


def test_stock_mentions_are_not_stored_as_quoted_products():
    events = [{
        "payload": {
            "messages": [{"type": "ai", "data": {"content": "Máy lọc không khí AirPure X hiện còn hàng.\nMáy lọc không khí AirPure Y hiện còn hàng."}}],
            "tool_calls": [
                {"id": "c", "name": "catalog.search", "args": {}},
                {"id": "q", "name": "pricing.get_quote", "args": {"sku": "SKU-AP-Y"}},
            ],
            "tool_results": [
                {"name": "catalog.search", "tool_call_id": "c", "result": {"items": [
                    {"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X"},
                    {"sku": "SKU-AP-Y", "name": "Máy lọc không khí AirPure Y"},
                ]}},
                {"name": "pricing.get_quote", "tool_call_id": "q", "result": {"final_price_vnd": 5200000, "applied_promos": []}},
            ],
            "current_call_context": {},
        }
    }]
    episode = persistence_nodes._episode_from_events(events, {"call_brief": {}})
    assert episode["products_advised"] == []
    events[0]["payload"]["messages"][0]["data"]["content"] = "Dạ, Máy lọc không khí AirPure X giá 4.890.000 đồng ạ."
    events[0]["payload"]["tool_calls"][1]["args"]["sku"] = "SKU-AP-X"
    events[0]["payload"]["tool_results"][1]["result"] = {"final_price_vnd": 4890000, "applied_promos": []}
    episode = persistence_nodes._episode_from_events(events, {"call_brief": {}})
    assert episode["products_advised"] == [{"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X", "price_quoted_vnd": 4890000, "applied_promos": []}]
