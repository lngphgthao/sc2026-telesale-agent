"""A customer who asks about an order they already placed ("giao đến đâu vậy em") must not be told
there is no order.

The failure chain seen in the chat UI: order.status dropped delivery_address, the planner answered
without re-reading the order, the output review rejected "an existing order with no order evidence",
and the retry (repair_only, no tools allowed) could only deny the order.
"""
import pytest

from vectoriis.agent.guardrails.lookup_gate import _asks_about_order
from vectoriis.agent.nodes import planner, safety_nodes
from vectoriis.modules.commerce import repository

NO_EVIDENCE = "Asserts an existing order and prior address with no order evidence."


@pytest.mark.parametrize("text", [
    "giao đến đâu vậy em", "giao về đâu em nhỉ", "Giao tới đâu thế", "đơn của chị giao ở đâu",
    "tổng đơn hôm bữa bao nhiêu", "bao giờ giao hàng em"])
def test_where_is_it_delivered_is_an_order_question(text):
    assert _asks_about_order(text)


@pytest.mark.parametrize("text", ["giá nồi chiên bao nhiêu", "có giao tỉnh không", "máy này còn hàng không"])
def test_ordinary_shopping_questions_are_not_order_questions(text):
    assert not _asks_about_order(text)


def test_no_order_evidence_lets_the_retry_call_order_status():
    retry = safety_nodes.retry_node({"guardrail_feedback": NO_EVIDENCE, "retry_count": 0})
    assert retry["repair_only"] is False and retry["retry_count"] == 1


@pytest.mark.parametrize("feedback", [
    "Says a product is in stock but inventory.check did not say so.",
    "States a return window that differs from policy.lookup facts.",
    "Customer agreed without order.create."])
def test_other_rejections_that_name_a_tool_keep_their_behaviour(feedback):
    expected = bool(safety_nodes._NEEDS_LOOKUP.search(feedback) or safety_nodes._NEEDS_ORDER.search(feedback))
    assert safety_nodes.retry_node({"guardrail_feedback": feedback})["repair_only"] is (not expected)


@pytest.mark.parametrize("feedback", [
    "The reply discloses internal evidence: giá nhập",
    "Adds an unsolicited question about ordering.",
    "The response is empty."])
def test_wording_problems_are_still_repaired_without_tools(feedback):
    assert safety_nodes.retry_node({"guardrail_feedback": feedback})["repair_only"] is True


def test_planner_prompt_says_a_placed_order_is_read_again_each_turn():
    prompt = planner.PLANNER_SYSTEM_PROMPT if hasattr(planner, "PLANNER_SYSTEM_PROMPT") else ""
    if not prompt:
        source = open(planner.__file__, encoding="utf-8").read()
    else:
        source = prompt
    assert "is read again on every turn" in source
    assert "ward and district only" in source


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows


class _Connection:
    def __init__(self, order, items):
        self.order, self.items, self.sql = order, items, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, statement, params=None):
        sql = str(statement)
        self.sql.append(sql)
        return _Rows([self.order] if "FROM orders" in sql else self.items)


class _Engine:
    def __init__(self, connection):
        self.connection = connection

    def connect(self):
        return self.connection


def test_order_status_returns_the_delivery_address(monkeypatch):
    order = {"order_id": "OD1", "customer_id": "C003", "order_date": "2026-10-15", "status": "created",
             "delivery_address": "268 Lý Thường Kiệt, phường Yên Hồng, quận 10", "payment": "COD", "total_vnd": 3990000, "tracking": None}
    connection = _Connection(order, [{"sku": "SKU-AF-6L", "quantity": 1, "unit_price_vnd": 3990000, "line_total_vnd": 3990000}])
    monkeypatch.setattr(repository, "_get_crm_engine", lambda: _Engine(connection))
    columns = {"orders": {"order_id", "customer_id", "order_date", "status", "delivery_address", "payment", "total_vnd", "tracking"},
               "order_items": {"order_item_id", "sku", "quantity", "unit_price_vnd", "line_total_vnd"}}
    monkeypatch.setattr(repository, "_columns", lambda conn, table: columns[table])
    result = repository.order_status.func(order_id="OD1")
    assert result["error"] is None
    assert result["orders"][0]["delivery_address"] == "268 Lý Thường Kiệt, phường Yên Hồng, quận 10"
    assert result["orders"][0]["total_vnd"] == 3990000
    assert result["orders"][0]["payment"] == "COD"


def test_order_status_without_an_address_column_still_works(monkeypatch):
    order = {"order_id": "OD1", "customer_id": "C003", "order_date": "2026-10-15", "status": "created",
             "total_vnd": 1, "tracking": None}
    connection = _Connection(order, [])
    monkeypatch.setattr(repository, "_get_crm_engine", lambda: _Engine(connection))
    columns = {"orders": {"order_id", "customer_id", "order_date", "status", "total_vnd", "tracking"},
               "order_items": {"order_item_id", "sku"}}
    monkeypatch.setattr(repository, "_columns", lambda conn, table: columns[table])
    result = repository.order_status.func(order_id="OD1")
    assert result["orders"][0]["delivery_address"] is None and result["orders"][0]["payment"] is None


# --------------------------------------------------------------------------- citations of supporting chunks

def _lookup(**result):
    return {"tool": "policy.lookup", "result": result}


def test_a_cited_changelog_chunk_the_planner_was_given_is_not_an_unknown_section():
    evidence = [_lookup(sections=[{"id": "DT-01"}], supporting_chunks=[{"id": "CL-01", "visibility": "agent"}])]
    assert safety_nodes.uncited_sections(["DT-01", "CL-01"], evidence) == []


def test_a_cited_internal_note_is_still_unknown():
    evidence = [_lookup(sections=[{"id": "DT-01"}], supporting_chunks=[{"id": "NB-01", "visibility": "internal"}])]
    assert safety_nodes.uncited_sections(["NB-01"], evidence) == ["NB-01"]


def test_a_section_nobody_retrieved_is_still_unknown():
    evidence = [_lookup(sections=[{"id": "DT-01"}], supporting_chunks=[{"id": "CL-01", "visibility": "agent"}])]
    assert safety_nodes.uncited_sections(["DT-07", "CL-01"], evidence) == ["DT-07"]
    assert safety_nodes.uncited_sections(["CL-01"], []) == ["CL-01"]


# --------------------------------------------------------------------------- failed handoff

class _Transfer:
    def __init__(self, result):
        self.result = result

    def invoke(self, payload):
        return self.result


def _handoff_state(intake_action):
    return {"customer_info": {"phone": "0993186032", "name": "Đức", "channel": "chat_fanpage", "sessions": []},
            "call_brief": {"products_advised": [], "profile_facts": {}, "open_questions": []},
            "customer_id": "C010", "session_id": "S1", "intake_action": intake_action, "messages": [],
            "current_call_context": {"original_text": "máy này chữa được bệnh hen không"}}


@pytest.mark.parametrize("result", [{"status": "unavailable", "error": "database_write_failed"},
                                    {"status": "error", "error": "handoff_not_allowed"}, None, "boom"])
def test_a_failed_handoff_answers_the_customer_instead_of_raising(monkeypatch, result):
    monkeypatch.setattr(safety_nodes, "handoff_transfer", _Transfer(result))
    update = safety_nodes.handoff_to_human_node(_handoff_state("handoff_medical"))
    reply = update["messages"][0].content
    assert update["is_handoff"] is False and update["output_valid"] is True and update["reply_source"] == "handoff"
    assert update["handoff_reason"] == "handoff_unavailable"
    assert "sức khỏe" in reply and "chưa chuyển được" in reply
    assert "handoff_state" not in update


def test_a_failed_non_medical_handoff_does_not_give_a_medical_disclaimer(monkeypatch):
    monkeypatch.setattr(safety_nodes, "handoff_transfer", _Transfer({"status": "unavailable"}))
    reply = safety_nodes.handoff_to_human_node(_handoff_state("handoff_human"))["messages"][0].content
    assert "sức khỏe" not in reply and "chưa chuyển được" in reply


def test_a_queued_handoff_is_unchanged(monkeypatch):
    monkeypatch.setattr(safety_nodes, "handoff_transfer", _Transfer({"status": "queued", "ticket_id": "HT1"}))
    update = safety_nodes.handoff_to_human_node(_handoff_state("handoff_human"))
    assert update["is_handoff"] is True and update["handoff_state"]["ticket_id"] == "HT1"


# --------------------------------------------------------------------------- handoff reads this turn's text

def _intake_state(previous_text, text):
    from langchain_core.messages import HumanMessage
    return {"messages": [HumanMessage(content=text)], "session_id": "S1", "turn_id": "S1-T002",
            "current_call_context": {"original_text": previous_text, "normalized_text": previous_text,
                                     "slots": {"budget_vnd": {"value": 3000000, "status": "active"}}}}


@pytest.mark.parametrize("action", ["handoff_medical", "handoff_human"])
def test_a_handoff_turn_records_its_own_text(monkeypatch, action):
    from vectoriis.agent.nodes import input_nodes
    monkeypatch.setattr(input_nodes, "deterministic_intake", lambda text: None)
    monkeypatch.setattr(input_nodes, "classify_intake", lambda text, context: {"action": action, "reply": ""})
    monkeypatch.setattr(input_nodes, "intake_context", lambda state: {})
    text = "máy lọc không khí này chữa được bệnh hen suyễn cho con chị không em" if action == "handoff_medical" \
        else "cho chị nói chuyện với người thật đi"
    update = input_nodes.input_guardrail_node(_intake_state("chào em, chị tên Đức, số 0993186032", text))
    assert update["intake_action"] == action
    context = update["current_call_context"]
    assert context["original_text"] == text and context["normalized_text"] == text
    assert context["slots"]["budget_vnd"]["value"] == 3000000  # what the call already knew is kept


def test_the_medical_handoff_gate_passes_after_a_greeting_turn(monkeypatch):
    from vectoriis.agent.guardrails.tool_gates import handoff_gate
    from vectoriis.agent.nodes import input_nodes
    monkeypatch.setattr(input_nodes, "deterministic_intake", lambda text: None)
    monkeypatch.setattr(input_nodes, "classify_intake", lambda text, context: {"action": "handoff_medical", "reply": ""})
    monkeypatch.setattr(input_nodes, "intake_context", lambda state: {})
    state = _intake_state("chào em, chị tên Đức, số 0993186032",
                          "máy lọc không khí này chữa được bệnh hen suyễn cho con chị không em")
    state.update(input_nodes.input_guardrail_node(state))
    brief = {"escalation_reason": "y_te", "escalation_reason_detail": "medical question"}
    assert handoff_gate({"brief": brief}, state) is None


def test_the_gate_still_refuses_a_medical_handoff_when_the_customer_did_not_ask(monkeypatch):
    from vectoriis.agent.guardrails.tool_gates import handoff_gate
    state = {"current_call_context": {"original_text": "máy này bền không em"}}
    brief = {"escalation_reason": "y_te", "escalation_reason_detail": "medical"}
    assert handoff_gate({"brief": brief}, state)["error"] == "handoff_not_allowed"
