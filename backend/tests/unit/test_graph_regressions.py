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
from src.graph.evidence import reusable_evidence
from src.graph.tool_execution import invoke_checked
from src.memory.working.postgres_store import PostgresMemoryStore


@pytest.mark.parametrize("faq", [
    "tôi ghé thử máy mà không đặt lịch trước được không?",
    "cửa hàng có khu để khách thử tiếng ồn của máy không?",
])
@pytest.mark.parametrize("outcome", ["missing_knowledge", "technical_error", "answered"])
def test_graph_repairs_only_unchecked_question_before_streaming(runtime, monkeypatch, tmp_path, faq, outcome):
    from src.graph.builder import build_graph
    from src.graph import builder
    from src.knowledge_gap.capture import record_turn
    from src.knowledge_gap.store import GapStore
    from langchain_core.messages import messages_to_dict

    warranty = "Máy này bảo hành bao lâu"
    customer = f"{warranty}, và {faq}"
    runtime.customer_text = customer
    # This test exercises lookup repair; prefetch would answer the policy questions up front.
    monkeypatch.setenv("GRAPH_PREFETCH_POLICY", "0")
    emitted = []
    runtime.on_segment = emitted.append
    executions = []

    @tool("policy.lookup")
    def policy_lookup(topic: str, query: str) -> dict:
        """Look up public policy."""
        assert not emitted
        executions.append((topic, query))
        if topic == "warranty":
            return {"status": "success", "facts": {"warranty_months": 12}}
        return {"status": "error" if outcome == "technical_error" else "success",
                "sections": [{"text": "Khách có thể thử máy tại cửa hàng."}] if outcome == "answered" else []}

    monkeypatch.setattr("src.mcp_servers.graph_tools", lambda: [policy_lookup])
    monkeypatch.setattr(input_nodes, "classify_intake", lambda _, _context=None: {
        "action": "proceed", "reply": "", "lookups": [
            {"query": warranty, "kind": "policy", "topic": "warranty"},
            {"query": faq, "kind": "policy"},
        ],
    })
    for node in ("normalize_input_node", "resolve_identity_node", "build_call_brief_node", "refresh_call_brief_node"):
        monkeypatch.setattr(builder, node, lambda _: {})
    draft = "Máy bảo hành 12 tháng. Em chưa có thông tin cho ý còn lại."
    final = ("Máy bảo hành 12 tháng. Anh có thể thử máy tại cửa hàng ạ." if outcome == "answered"
             else "Máy bảo hành 12 tháng. Em chưa xác minh được ý còn lại ạ.")
    replies = iter([
        AIMessage(content="", tool_calls=[{"name": "policy.lookup", "id": "warranty",
                                          "args": {"topic": "warranty", "query": warranty}}]),
        AIMessage(content=draft),
        AIMessage(content=final),
    ])
    monkeypatch.setattr(planner, "planner_llm", Mock(stream=lambda _: iter([next(replies)])))
    monkeypatch.setattr(safety_nodes, "review_output", lambda case: {
        "pass": True, "unanswered": [] if case["lookup_questions"][1]["lookup_result"]["sections"] else [1],
    })
    gaps = GapStore(tmp_path)

    def persist(value):
        messages = value["messages"]
        record_turn(value, {"messages": messages_to_dict(messages)}, gaps)
        return {}

    monkeypatch.setattr(builder, "persist_turn_node", persist)
    result = build_graph().invoke({**state(), "messages": [HumanMessage(content=customer)]})
    assert executions == [("warranty", warranty), ("faq", faq)]
    assert result["output_valid"] and emitted == [final + "\n"]
    assert all(m.content != draft + "\n" for m in result["messages"])
    expected = [] if outcome == "answered" else [(faq, outcome)]
    assert [(gap["question"], gap["kind"]) for gap in gaps.list()] == expected


def test_order_question_without_id_asks_and_never_fabricates_lookup(monkeypatch):
    question = "Đơn hàng của tôi đang ở đâu?"
    value = {**state(), "messages": [HumanMessage(content=question), AIMessage(content="Em chưa biết ạ.")],
             "lookup_questions": [{"query": question, "kind": "order", "topic": "faq"}]}
    monkeypatch.setattr(safety_nodes, "review_output", lambda _: {"pass": True, "unanswered": [0]})
    result = safety_nodes.output_guardrail_node(value)
    assert "mã đơn hàng" in result["messages"][0].content
    assert result["unanswered_lookup_questions"][0]["kind"] == "lookup_missing"

    @tool("order.status")
    def order_status(order_id: str) -> dict:
        """Read the current order status."""
        pytest.fail("A guessed order must never reach the tool")

    assert invoke_checked(order_status, {"order_id": "OD123"}, value)["error"] == "lookup_identifier_required"


@pytest.mark.parametrize("query,expected", [
    ("AirPure X giá bao nhiêu?", {"sku": "SKU-AP-X"}),
    ("AirPure X bản 2024 giá bao nhiêu?", {"sku": "SKU-AP-X-2024"}),
    ("AirPure giá bao nhiêu?", None),
    ("AirPure X và AirPure Y giá bao nhiêu?", None),
])
def test_lookup_requires_unambiguous_catalog_model(query, expected):
    from src.graph.lookup_gate import lookup_args

    assert lookup_args({"query": query, "kind": "price"}, state()) == expected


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


def test_customer_reply_restores_the_name_the_log_still_hides(runtime):
    import logging
    from src.graph.privacy import PrivacyLogFilter
    runtime.vault.learn({"name": "Hạnh", "honorific": "chị"})
    token = runtime.vault.ref("Hạnh")
    reply = planner._checked_reply(f"Dạ chị {token}, giày RunLite hiện có 2 phiên bản ạ.", {})
    assert "Hạnh" in reply and "[PRIVATE_" not in reply
    record = logging.LogRecord("t", logging.INFO, "", 0, reply, (), None)
    PrivacyLogFilter().filter(record)
    assert "Hạnh" not in record.msg and "[PRIVATE_" in record.msg


@pytest.mark.parametrize("utterance,expected", [
    ("Alo, cô là Loan đây em ơi, hôm nay cô gọi tìm áo", "Loan"),
    ("Chào em, chị Nguyễn Thị Hồng đây, khách mua hàng trước", "Nguyễn Thị Hồng"),
    ("Chào em, c là Hoa đây", "Hoa"),
    ("Cô tính mua cho cháu mặc đi học", None),
    ("nó thích màu gì", None),
    ("Cô chốt lấy một đôi nhé, hình thức là thanh toán khi nhận hàng COD nha em.", None),
    ("hình thức là thanh toán khi nhận hàng COD", None),
    ("địa chỉ là 12 Lê Lợi", None),
    ("giao nhanh là được", None),
])
def test_names_are_identity_evidence_not_sentences(utterance, expected):
    assert input_nodes._extract_name(utterance) == expected
    assert input_nodes._extract_name(utterance, strong_only=True) == expected


@pytest.mark.parametrize("utterance,expected", [
    ("Loan nhé", "Loan"),
    ("Kim Trúc, sđt 0912345678", "Kim Trúc"),
    ("tên Loan", "Loan"),
])
def test_bare_answers_count_only_when_identity_was_asked(utterance, expected):
    assert input_nodes._extract_name(utterance) == expected
    assert input_nodes._extract_name(utterance, strong_only=True) in {None, expected}


@pytest.mark.parametrize("text,expected", [
    ("sđt 0912 345 678", "0912345678"),
    ("mã đơn DH0912345678", None),
    ("giá 1.200.000đ", None),
    ("số 09123456789", None),
])
def test_phone_needs_clean_boundaries(text, expected):
    assert input_nodes._extract_phone(text) == expected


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


def test_last_planner_step_answers_instead_of_scheduling_another_tool(runtime, monkeypatch):
    runtime.planner_steps = planner.MAX_PLANNER_STEPS - 1
    monkeypatch.setattr(planner, "planner_llm", Mock(invoke=lambda _: AIMessage(
        content="", tool_calls=[{"name": "catalog.search", "args": {}, "id": "call-1", "type": "tool_call"}])))
    result = planner.plan_step_node(state())
    assert not result["messages"][0].tool_calls
    assert result["messages"][0].content == "Dạ, em đã ghi nhận thông tin mình vừa chia sẻ ạ.\n"
    assert runtime.infrastructure_errors == [] and runtime.incomplete_reason is None


def test_planner_step_after_the_cap_finishes_without_stopping_the_call(runtime):
    runtime.planner_steps = planner.MAX_PLANNER_STEPS
    result = planner.plan_step_node(state())
    assert result["messages"][0].content.endswith("\n")
    assert runtime.planner_steps == planner.MAX_PLANNER_STEPS + 1
    assert runtime.infrastructure_errors == [] and runtime.incomplete_reason is None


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
    assert not result["answer_block_errors"] and "controlled_answer" not in result
    assert "690.000" in result["messages"][0].content
    value["messages"].extend(result["messages"])
    monkeypatch.setattr(safety_nodes, "review_output", lambda case: {"pass": True, "reason": ""})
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
    assert runtime.on_segment.call_count == 0


def test_bad_contract_returns_actionable_feedback_before_retry(runtime, monkeypatch):
    monkeypatch.setattr(planner, "planner_llm", Mock(invoke=lambda _: AIMessage(content='{"kind":"quote","sku":"SKU-X"}')))
    result = planner.plan_step_node(state())
    assert "JSON" in result["guardrail_feedback"]
    assert "call_brief" in str(planner.build_planner_prompt({**state(), **result}))
    assert "answer_manifest" not in planner.PLANNER_SYSTEM_PROMPT


def test_customer_pause_is_not_swallowed_before_a_callback_can_be_booked(monkeypatch):
    monkeypatch.setattr(input_nodes, "classify_intake", lambda text, _context=None: {"action": "proceed", "reply": ""})
    value = state()
    value["messages"] = [HumanMessage(content="Để chị xem lại đã rồi có gì chị nhắn lại sau nha.")]
    result = input_nodes.input_guardrail_node(value)
    assert result["intake_action"] == "proceed" and not result.get("input_handled")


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


def test_same_call_reuses_memory_snapshot_and_exposes_current_slots(runtime, monkeypatch):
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
    assert result["call_brief"] == brief
    assert "7000000" in str(planner.build_planner_prompt({**value, **result}))
    store.get_recent_episodes.assert_not_called()


def test_customer_text_is_preserved_without_inferred_product_focus():
    value = state()
    value["historical_call_brief"] = {"products_advised": [{"sku": "SKU-JK-WND", "name": "Áo khoác gió Windbreak"},
                                                           {"sku": "SKU-JK-DWN", "name": "Áo phao lông vũ Warmly"}]}
    context = update_context(value, {}, "Chị muốn mua lại Áo khoác gió Windbreak", "", "2026-10-15")
    assert context["original_text"] == "Chị muốn mua lại Áo khoác gió Windbreak"
    assert context.get("interested_sku") is None
    assert context.get("selected_sku") is None


def test_nested_private_slot_is_masked_at_model_boundary():
    value = state()
    value["current_call_context"]["slots"] = {"address": {"value": "12 ngõ 38 Hoàng Cầu", "status": "active"}}
    assert "Hoàng Cầu" not in str(planner.build_planner_prompt(value))


def test_explicit_callback_request_is_not_treated_as_customer_hanging_up(monkeypatch):
    monkeypatch.setattr(input_nodes, "classify_intake", lambda text, _context=None: {"action": "proceed", "reply": ""})
    result = input_nodes.input_guardrail_node({"messages": [HumanMessage(content="Em gọi lại cho chị sau nhé") ]})
    assert result["intake_action"] == "proceed" and not result.get("input_handled")


def _small_talk(monkeypatch):
    monkeypatch.setattr(input_nodes, "classify_intake", lambda text, _context=None: {"action": "greetings_other", "reply": "Chào bạn."})


def test_name_and_phone_reply_is_not_swallowed_as_small_talk(monkeypatch):
    _small_talk(monkeypatch)
    result = input_nodes.input_guardrail_node({
        "messages": [HumanMessage(content="Mai Anh 0123456789 nhé")],
        "identity_status": "needs_input",
        "missing_identity_fields": ["phone", "name"],
    })
    assert result["intake_action"] == "proceed" and not result["input_handled"]
    assert not result.get("messages")


def test_phone_alone_reaches_identity_even_without_pending_state(monkeypatch):
    _small_talk(monkeypatch)
    result = input_nodes.input_guardrail_node({"messages": [HumanMessage(content="sdt 0912345678")]})
    assert result["intake_action"] == "proceed" and not result["input_handled"]


def test_name_only_reply_reaches_identity_when_bot_asked_for_name(monkeypatch):
    _small_talk(monkeypatch)
    result = input_nodes.input_guardrail_node({
        "messages": [HumanMessage(content="Mai Anh")],
        "identity_status": "not_found",
        "missing_identity_fields": ["name"],
    })
    assert result["intake_action"] == "proceed" and not result["input_handled"]


def test_plain_greeting_stays_small_talk_when_identity_is_pending(monkeypatch):
    _small_talk(monkeypatch)
    result = input_nodes.input_guardrail_node({
        "messages": [HumanMessage(content="xin chào")],
        "identity_status": "needs_input",
        "missing_identity_fields": ["phone", "name"],
    })
    assert result["intake_action"] == "greetings_other" and result["input_handled"]


def test_policy_lookup_is_not_gated_by_customer_phrase_regex(runtime):
    from src.tools.tool_repository import policy_lookup
    runtime.customer_text = "Nhu cầu thay đổi, áo cũ không còn hợp nữa"
    result = invoke_checked(policy_lookup, {"topic": "returns"}, state())
    assert result["status"] == "success"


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


def test_context_does_not_select_a_replacement_from_customer_words():
    value = state()
    presented = [{"sku": "SKU-OLD", "name": "Áo cũ", "in_stock": True}, {"sku": "SKU-NEW", "name": "Áo mới", "in_stock": True}]
    value["current_call_context"] = {"slots": {}, "interested_sku": "SKU-OLD", "presented_products": presented}
    context = update_context(value, {}, "Chị chốt lấy mẫu thay thế mới nhất, em lên đơn nhé", "", "2026-10-15")
    assert context.get("selected_sku") is None
    assert "replacement_unresolved" not in context
    presented[0]["in_stock"] = False
    context = update_context(value, {}, "Chị chốt lấy mẫu thay thế mới nhất, em lên đơn nhé", "", "2026-10-15")
    assert context.get("selected_sku") is None
    presented.append({"sku": "SKU-OTHER", "name": "Áo khác", "in_stock": True})
    context = update_context(value, {}, "Chị chốt lấy mẫu thay thế, em lên đơn nhé", "", "2026-10-15")
    assert context.get("selected_sku") is None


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
    assert context.get("selected_sku") is None
    assert "replacement_unresolved" not in context


def test_catalog_search_uses_the_planner_query_without_context_rewriting(runtime):
    from langchain_core.tools import tool
    from src.graph.tool_execution import prepare_args

    @tool("catalog.search")
    def search(query: str | None = None, sku: str | None = None, category: str | None = None, on: str | None = None):
        """Lookup."""
        return {"items": []}

    value = state()
    named = update_context(value, {}, "cái Áo khoác gió Windbreak hồi trước mua không còn hợp nữa", "", "2026-10-15")
    assert named["original_text"] == "cái Áo khoác gió Windbreak hồi trước mua không còn hợp nữa"
    value["current_call_context"] = named
    value["current_call_context"]["original_text"] = "Chị muốn xem lại các lựa chọn khác bên mình"
    runtime.customer_text = value["current_call_context"]["original_text"]
    value["call_brief"] = {"products_advised": [{"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X"}]}
    assert prepare_args(search, {"query": "máy lọc không khí"}, value)["query"] == "máy lọc không khí"

    runtime.customer_text = "Chị thấy mẫu này làm bằng vải lưới với đế EVA đúng không em?"
    value["current_call_context"] = {"slots": {}, "interested_sku": "SKU-SN-CAS", "original_text": runtime.customer_text}
    args = prepare_args(search, {"query": "vải lưới đế EVA"}, value)
    assert args["query"] == "vải lưới đế EVA"
    assert args["sku"] is None


def test_catalog_returns_shortlist_without_appending_the_unranked_tail(monkeypatch):
    from src.tools import tool_repository
    from tests.integration.test_supabase_tools import FakeSupabase
    products = [{"sku": f"SKU-{i}", "name": f"Áo {i}", "category": "clothes", "list_price_vnd": 1000, "stock": 1} for i in range(29)]
    engine = Mock(search_products=lambda *args, **kwargs: products)
    monkeypatch.setattr(tool_repository, "_get_catalog_engine", lambda: engine)
    monkeypatch.setattr(tool_repository, "_get_supabase", lambda: FakeSupabase({"products": products, "product_variants": []}))
    result = tool_repository.catalog_search.invoke({"query": "Áo"})
    assert len(result["items"]) == 5


def test_callback_identity_stays_unambiguous_for_shared_phones():
    from src.tools.tool_repository import choose_customer_id

    assert choose_customer_id({"C034", "C035"}, "C034") == ("C034", None)
    assert choose_customer_id({"C034", "C035"}, None)[1] == "ambiguous"


def test_order_create_args_use_resolved_product_and_quote(runtime):
    from src.graph.tool_execution import prepare_args
    from src.tools.tool_repository import order_create

    utterance = "Chị chốt lấy một đôi Giày sneaker Urban Classic này nhé."
    runtime.customer_text = utterance
    runtime.executed_tools = [{"name": "pricing.get_quote", "args": {"sku": "SKU-SN-CAS", "qty": 1},
                               "result": {"sku": "SKU-SN-CAS", "final_price_vnd": 890000, "applied_promos": [{"promo_code": "COD-0", "type": "freecod"}]}}]
    value = state()
    value["current_call_context"] = {
        "original_text": utterance, "selected_sku": "SKU-SN-CAS", "slots": {}, "call_date": "2026-10-15",
    }
    args = prepare_args(order_create, {"sku": "SKU-SN-CAS", "qty": 1, "customer_phone": "0901234567"}, value)
    assert args["sku"] == "SKU-SN-CAS" and args["qty"] == 1 and args["payment"] == "COD" and args["price_vnd"] == 890000


def test_catalog_search_keeps_the_llm_selected_query(runtime):
    from langchain_core.tools import tool
    from src.graph.tool_execution import prepare_args

    @tool("catalog.search")
    def search(query: str | None = None, sku: str | None = None, category: str | None = None, on: str | None = None):
        """Lookup."""
        return {"items": []}

    runtime.customer_text = "Dạo này cái Áo khoác gió Windbreak không còn hợp nữa"
    value = state()
    value["call_brief"] = {"products_advised": [{"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X"}]}
    assert prepare_args(search, {"query": "máy lọc không khí"}, value)["query"] == "máy lọc không khí"
    runtime.customer_text = "Chị muốn xem lại các lựa chọn khác bên mình"
    assert prepare_args(search, {"query": "máy lọc không khí"}, value)["query"] == "máy lọc không khí"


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
    assert context["slots"] == {}
    assert context["original_text"] == "Nhà chị có bé nhỏ, ngân sách tầm 5 triệu thôi em."
    paused = update_context(value, {}, "Ừ để chị hỏi ông xã rồi gọi lại em nhé.", "", "2026-10-15")
    assert "paused" not in paused
    assert paused["slots"] == {}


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
    assert "hỏi ông xã rồi gọi lại" in opening
    assert "25" in opening and "5.000.000" in opening
    agreed = "Thôi được, chị lấy cái đó, giao trong tuần này nhé."
    value = state()
    value["customer_id"] = "C001"
    value["current_call_context"] = update_context(
        {**value, "current_call_context": {"slots": {}, "interested_sku": "SKU-AP-X"}},
        {}, agreed, "", "2026-10-18",
    )
    assert value["current_call_context"].get("selected_sku") is None
    assert value["current_call_context"]["interested_sku"] == "SKU-AP-X"


def _quoted_events(reply, sku, name, price, promo):
    return [{
        "turn_number": 1,
        "payload": {
            "messages": [{"type": "ai", "data": {"content": reply}}],
            "tool_calls": [
                {"id": "c", "name": "catalog.search", "args": {}},
                {"id": "q", "name": "pricing.get_quote", "args": {"sku": sku}},
            ],
            "tool_results": [
                {"name": "catalog.search", "tool_call_id": "c", "result": {"items": [{"sku": sku, "name": name}]}},
                {"name": "pricing.get_quote", "tool_call_id": "q", "result": {
                    "final_price_vnd": price, "applied_promos": [promo],
                }},
            ],
            "current_call_context": {"original_text": reply},
        },
    }]


def test_stock_mentions_are_not_stored_as_quoted_products(monkeypatch):
    monkeypatch.setattr(persistence_nodes, "advise_products", lambda reply, candidates: set())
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
    cases = [
        ("Dạ, Giày chạy bộ RunLite 2 Pro giá 1.521.000 đồng, mã RUN-10 ạ.", "SKU-SN-RUN2", "Giày chạy bộ RunLite 2 Pro", 1521000, "RUN-10"),
        ("Dạ, Máy lọc không khí AirPure X giá 4.890.000 đồng, mã GIFT-FILTER ạ.", "SKU-AP-X", "Máy lọc không khí AirPure X", 4890000, "GIFT-FILTER"),
    ]
    for reply, sku, name, price, promo in cases:
        episode = persistence_nodes._episode_from_events(_quoted_events(reply, sku, name, price, promo), {"call_brief": {}})
        product = episode["products_advised"][0]
        assert product["sku"] == sku
        assert product["name"] == name
        assert product["price_quoted_vnd"] == price
        assert product["promo_code"] == promo
        assert persistence_nodes.episode_quote_columns(episode) == {
            "product_advised": sku,
            "price_quoted_vnd": price,
            "promo_code": promo,
        }


def test_save_episode_writes_quote_columns(tmp_path):
    from tests.target_schema import new_sqlite_store
    store = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'quote.sqlite3'}")
    try:
        store.ensure_session(session_id="S1", customer_id="C1", channel="chat_fanpage")
        store.save_episode(
            session_id="S1",
            customer_id="C1",
            ended_at="2026-11-15T00:00:00+00:00",
            payload={
                "summary": "Đã báo RunLite 2 Pro.",
                "outcome": "khac",
                "products_advised": [{
                    "sku": "SKU-SN-RUN2",
                    "name": "Giày chạy bộ RunLite 2 Pro",
                    "price_quoted_vnd": 1521000,
                    "promo_code": "RUN-10",
                }],
            },
        )
        with store.engine.connect() as connection:
            row = connection.execute(text(
                "SELECT product_advised, price_quoted_vnd, promo_code FROM episodes"
            )).one()
        assert tuple(row) == ("SKU-SN-RUN2", 1521000, "RUN-10")
    finally:
        store.close()


def test_guardrail_refusal_sets_tu_choi():
    def episode(action, handoff=False):
        events = [{"payload": {"messages": [], "tool_calls": [], "tool_results": [], "status": {"intake_action": action}}}]
        return persistence_nodes._episode_from_events(events, {"call_brief": {}, "is_handoff": handoff})
    assert episode("refuse_restricted")["outcome"] == "tu_choi"
    assert episode("handoff_medical", handoff=True)["outcome"] == "tu_choi"
    assert episode("handoff_human", handoff=True)["outcome"] == "chuyen_may"
    quoted = _quoted_events(
        "Dạ, Giày chạy bộ RunLite 2 Pro giá 1.521.000 đồng ạ.",
        "SKU-SN-RUN2", "Giày chạy bộ RunLite 2 Pro", 1521000, "RUN-10",
    )
    assert persistence_nodes._episode_from_events(quoted, {"call_brief": {}})["outcome"] == "khac"


def test_session_summary_uses_model_text_and_keeps_template_on_failure(monkeypatch):
    events = _quoted_events(
        "Dạ, Giày chạy bộ RunLite 2 Pro giá 1.521.000 đồng, mã RUN-10 ạ.",
        "SKU-SN-RUN2", "Giày chạy bộ RunLite 2 Pro", 1521000, "RUN-10",
    )
    transcript = persistence_nodes._session_transcript(events)
    assert "RunLite 2 Pro" in transcript
    assert "1521000" in transcript or "1.521.000" in transcript
    assert "RUN-10" in transcript
    episode = persistence_nodes._episode_from_events(events, {"call_brief": {}})
    template = episode["summary"]
    real_summary = persistence_nodes.summarize_session
    monkeypatch.setattr(persistence_nodes, "summarize_session", lambda rows: "Đã báo RunLite 2 Pro giá 1.521.000 mã RUN-10.")
    persistence_nodes.apply_session_summary(episode, events)
    assert episode["summary"] == "Đã báo RunLite 2 Pro giá 1.521.000 mã RUN-10."

    class Down:
        def invoke(self, messages):
            raise RuntimeError("quota")

    monkeypatch.setattr(persistence_nodes, "summarize_session", real_summary)
    monkeypatch.setattr("src.config.get_chat_llm", lambda: Down())
    assert persistence_nodes.summarize_session(events) is None
    failed = {"summary": template}
    persistence_nodes.apply_session_summary(failed, events)
    assert failed["summary"] == template


def test_call_brief_keeps_quote_columns_without_reading_the_summary(monkeypatch):
    episode = {
        "session_id": "S-OLD",
        "ended_at": "2026-10-15T10:00:00+00:00",
        "channel": "chat_fanpage",
        "summary": "Phiên kết thúc với kết quả: khac.",
        "outcome": "khac",
        "products_advised": [{"sku": "SKU-SN-RUN2", "name": "Giày chạy bộ RunLite 2 Pro"}],
        "product_advised": "SKU-SN-RUN2",
        "price_quoted_vnd": 1521000,
        "promo_code": "RUN-10",
        "open_blockers": [],
        "open_questions": [],
    }

    class Store:
        def get_session_events(self, *args, **kwargs):
            return []

        def get_recent_episodes(self, customer_id, limit=5):
            return [episode]

        def save_call_brief(self, **kwargs):
            return 1

    class Profile:
        def get_profile_facts_with_provenance(self, customer_id):
            return {}

    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: Store())
    monkeypatch.setattr(input_nodes, "get_profile_store", lambda: Profile())
    monkeypatch.setattr(input_nodes, "_other_open_channels", lambda *args: [])
    result = input_nodes.build_call_brief_node({
        "customer_id": "C-QUOTE",
        "session_id": "S-NEW",
        "needs_identity": False,
        "customer_info": {"phone": "0900000001", "name": "Hoa", "honorific": "chị", "call_date": "2026-10-17"},
        "messages": [],
        "current_call_context": {"call_date": "2026-10-17", "slots": {}},
    })
    brief = result["call_brief"]
    product = brief["products_advised"][0]
    assert product["sku"] == "SKU-SN-RUN2"
    assert product["price_quoted_vnd"] == 1521000
    assert product["promo_code"] == "RUN-10"
    assert brief["profile_facts"]["price_quoted_vnd"] == [1521000]
    assert "RUN-10" in brief["profile_facts"]["promo_code"]
    assert "SKU-SN-RUN2" in brief["profile_facts"]["product_advised"]
    assert "product_advised" in brief["must_not_ask"]
    summary = brief["last_session"]["summary"]
    assert "1521000" not in summary
    assert "RUN-10" not in summary
    assert "SKU-SN-RUN2" not in summary


def test_review_output_asks_again_when_unanswered_missing(monkeypatch):
    from types import SimpleNamespace
    from src.graph.nodes import safety_nodes
    replies = iter(['{"pass": true}', '{"pass": true, "unanswered": []}'])
    calls = []

    class Model:
        def invoke(self, messages):
            calls.append(len(messages))
            return SimpleNamespace(content=next(replies))

    monkeypatch.setattr("src.config.get_chat_llm", lambda: Model())
    verdict = safety_nodes.review_output({"lookup_questions": [{"query": "q"}]})
    assert verdict == {"pass": True, "reason": "", "unanswered": []}
    assert calls == [2, 4]


def test_accept_normalized_guards_unsafe_rewrites():
    from src.graph.nodes import input_nodes
    accept = input_nodes.accept_normalized
    assert accept("e mún mua ao phao 1.5tr", "tôi muốn mua áo phao giá 1.500.000", "fb") == "tôi muốn mua áo phao giá 1.500.000"
    assert accept("sdt 0912345678", "gọi số khác", "fb") == "fb"
    assert accept("hi", "", "fb") == "fb"
    assert accept("hi", "x" * 200, "fb") == "fb"


def test_parse_intake_returns_normalized_only_for_proceed():
    from src.graph.nodes.input_nodes import _parse_intake
    assert _parse_intake('{"action":"proceed","reply":"","normalized":"mua áo"}')["normalized"] == "mua áo"
    assert "normalized" not in _parse_intake('{"action":"greetings_other","reply":"Dạ chào","normalized":"x"}')


def test_reviewer_outage_retries_the_review_then_skips_the_planner(monkeypatch):
    from src.graph.builder import route_after_output_guardrail
    from src.graph.nodes import safety_nodes
    calls = []

    class Model:
        def invoke(self, messages):
            calls.append(1)
            raise TimeoutError("handshake timed out")

    monkeypatch.setattr("src.config.get_chat_llm", lambda: Model())
    verdict = safety_nodes.review_output({"reply": "x"})
    assert verdict["infra"] and len(calls) == 2
    assert route_after_output_guardrail({"guardrail_feedback": safety_nodes.REVIEW_UNAVAILABLE}) == "safe_fallback"


def test_intake_sees_input_mode_previous_reply_and_current_product(monkeypatch):
    seen = {}

    def classify(text, context=None):
        seen.update(context or {})
        return {"action": "proceed", "reply": "", "normalized": "bên shop còn bán dòng máy lọc không khí nào khác không"}

    monkeypatch.setattr(input_nodes, "classify_intake", classify)
    state = {"input_mode": "asr_transcript", "current_call_context": {"interested_sku": "SKU-AP-Y"},
             "messages": [HumanMessage(content="chào bạn mình muốn mua máy lọc không khí"),
                          AIMessage(content="Dạ AirPure Y giá 5.200.000 đồng ạ."),
                          HumanMessage(content="bên sáp còn bán vòng nào nữa không")]}
    result = input_nodes.input_guardrail_node(state)
    assert seen == {"input_mode": "asr_transcript", "previous_assistant_reply": "Dạ AirPure Y giá 5.200.000 đồng ạ.",
                    "current_product": "Máy lọc không khí AirPure Y", "products_in_call": None,
                    "sound_alike_hints": None}
    assert result["intake_normalized"].startswith("bên shop còn bán dòng máy lọc")


def test_unclear_speech_asks_again_only_for_asr(monkeypatch):
    monkeypatch.setattr(input_nodes, "classify_intake", lambda text, _context=None: {"action": "proceed", "reply": "", "unclear": True})
    spoken = input_nodes.input_guardrail_node({"input_mode": "asr_transcript", "messages": [HumanMessage(content="ừ cái mà bên kia")]})
    assert spoken["input_handled"] and spoken["intake_action"] == "unclear_speech"
    assert "nói lại" in spoken["messages"][0].content
    typed = input_nodes.input_guardrail_node({"messages": [HumanMessage(content="ừ cái mà bên kia")]})
    assert typed["intake_action"] == "proceed" and not typed["input_handled"]
    # A spoken phone number still reaches identity even when the rest is garbled.
    phone = input_nodes.input_guardrail_node({"input_mode": "asr_transcript", "messages": [HumanMessage(content="à ờ 0912345678")]})
    assert phone["intake_action"] == "proceed"


def test_fallback_does_not_answer_a_non_price_question_with_a_price():
    import json as _json
    from langchain_core.messages import ToolMessage
    from src.graph.nodes import safety_nodes
    state = {"session_id": "S1", "customer_id": "C1", "current_call_context": {"interested_sku": "SKU-AP-Y"},
             "messages": [
                 HumanMessage(content="bên sáp còn bán vòng nào nữa không"),
                 AIMessage(content="", tool_calls=[{"name": "pricing.get_quote", "id": "q1", "args": {"sku": "SKU-AP-Y"}, "type": "tool_call"}]),
                 ToolMessage(content=_json.dumps({"sku": "SKU-AP-Y", "final_price_vnd": 5200000}), name="pricing.get_quote", tool_call_id="q1"),
                 AIMessage(content="Dạ ...\n"),
             ]}
    assert "5.200.000" not in safety_nodes.safe_fallback_node(state)["messages"][0].content


def test_products_in_call_lists_discussed_products_newest_first():
    import json as _json
    from langchain_core.messages import ToolMessage
    quote = lambda i, sku: [AIMessage(content="", tool_calls=[{"name": "pricing.get_quote", "id": i, "args": {"sku": sku}, "type": "tool_call"}]),
                            ToolMessage(content=_json.dumps({"sku": sku, "final_price_vnd": 1}), name="pricing.get_quote", tool_call_id=i)]
    state = {"messages": [HumanMessage(content="a"), *quote("q1", "SKU-JK-WND"), HumanMessage(content="b"), *quote("q2", "SKU-JK-DWN"),
                          HumanMessage(content="ok cho mình cái áo quyên brad nha")]}
    assert input_nodes._products_in_call(state) == ["Áo phao lông vũ Warmly", "Áo khoác gió Windbreak"]


def test_sound_alike_hints_match_misheard_names_of_products_in_call_only():
    jackets = ["Áo phao lông vũ Warmly", "Áo khoác gió Windbreak"]
    hint = input_nodes._sound_alike_hints
    assert hint("ok cho mình cái áo quyên brad nha lên đơn", jackets) == [{"heard": "quyen brad", "may_be": "Áo khoác gió Windbreak"}]
    assert hint("ok cho mình cái quom li nha", jackets)[0]["may_be"] == "Áo phao lông vũ Warmly"
    assert hint("ran lai hai pro còn không", ["Giày chạy bộ RunLite 2 Pro"])[0]["may_be"] == "Giày chạy bộ RunLite 2 Pro"
    for ordinary in ("ừ cho chị cái pha ri u ni nhé", "cho mình hỏi cái giá bao nhiêu vậy em", "áo sizel màu đen", "cho mình cái Windbreak"):
        assert hint(ordinary, jackets) is None
    assert hint("ok cho mình cái áo quyên brad nha", None) is None
