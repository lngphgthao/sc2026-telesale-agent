"""Lỗi từ runs/fix-check/ccr1: bác nhầm câu đúng, chặn báo giá, nói màu không có thật."""
import json

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from vectoriis.agent import tool_execution

from vectoriis.agent.guardrails import lookup_gate
from vectoriis.agent.guardrails.claim_check import claim_violation
from vectoriis.agent.opening import returning_points


def _order_turn(result, later=None):
    messages = [HumanMessage(content="lấy cái đó"),
                AIMessage(content="", tool_calls=[{"name": "order.create", "args": {"sku": "SKU-X"}, "id": "1"}]),
                ToolMessage(content=json.dumps(result), name="order.create", tool_call_id="1")]
    if later:
        messages += [AIMessage(content="Dạ em lên đơn rồi ạ."), HumanMessage(content=later)]
    return {"messages": messages + [AIMessage(content="draft")]}


ORDER = {"order_id": "OD1", "status": "created", "needs_confirmation_call": True}


def test_confirmation_call_from_the_order_is_not_a_loose_promise():
    reply = "Đơn của mình sẽ được gọi xác nhận trước khi giao ạ."
    assert claim_violation(reply, _order_turn(ORDER)) == ""
    assert "later contact" in claim_violation(reply, _order_turn({**ORDER, "needs_confirmation_call": False}))
    assert "later contact" in claim_violation("Mai em sẽ gọi báo giá cho anh ạ.", _order_turn(ORDER))


def test_order_from_an_earlier_turn_may_still_be_confirmed():
    state = _order_turn(ORDER, later="em ghi lại giúp anh")
    assert claim_violation("Dạ em đã tạo đơn cho anh trước đó rồi ạ.", state) == ""


def test_colour_the_product_does_not_have_is_rejected(monkeypatch):
    monkeypatch.setattr(tool_execution, "catalog_products", lambda: [{"sku": "SKU-X", "name": "Máy X"}])
    assert "màu đỏ" in claim_violation("Dạ em đã tạo đơn Máy X màu đỏ ạ.", _order_turn(ORDER))


def test_quote_of_the_named_product_is_not_a_guess(monkeypatch):
    from vectoriis.agent.nodes import prefetch
    monkeypatch.setattr(lookup_gate, "lookup_args", lambda *a, **k: None)
    monkeypatch.setattr(lookup_gate, "_untargeted_skus", lambda state: set())
    monkeypatch.setattr(prefetch, "named_product", lambda text: "SKU-X")
    state = {"lookup_questions": [{"kind": "price", "query": "giá"}], "messages": [HumanMessage(content="x")]}
    assert lookup_gate.missing_lookup_identifier("pricing.get_quote", {"sku": "SKU-X"}, state) is False
    assert lookup_gate.missing_lookup_identifier("pricing.get_quote", {"sku": "SKU-Y"}, state) is True


def test_competitor_price_replaces_the_comparing_clause():
    state = {"messages": [HumanMessage(content="a")], "call_brief": {"is_returning": True, "profile_facts": {
        "blocker": "so_sanh_gia", "competitor_price_vnd": 5_000_000}}}
    assert returning_points(state) == ["thấy bên kia báo 5.000.000 đồng"]


def test_guessing_about_a_competitor_is_rejected():
    state = {"messages": [HumanMessage(content="bên kia rẻ hơn"), AIMessage(content="draft")]}
    assert "competitor" in claim_violation("Mức bên kia báo có thể chưa gồm phí ạ.", state)
    assert claim_violation("Dạ em ghi nhận bên kia báo 7.290.000 đồng ạ.", state) == ""


def test_competitor_figure_counts_as_recalled():
    from vectoriis.eval.trace_extractors import extract_facts_used
    brief = {"profile_facts": {"competitor_price_vnd": 5_000_000}}
    reply = "Lần trước anh có ngân sách 7.000.000 đồng và thấy bên kia báo 5.000.000 đồng ạ."
    assert "competitor_price_vnd" in extract_facts_used(reply, [], brief)


def test_order_is_refused_when_the_customer_asks_for_another_price():
    from vectoriis.agent.guardrails.tool_gates import price_gate

    def gate(text, price=7_990_000):
        return price_gate({"price_vnd": price}, {"messages": [HumanMessage(content=text)],
                                                 "current_call_context": {"original_text": text}})

    assert gate("Rồi, chị lấy. Cho chị giá khuyến mãi hôm trước 7690000 nhé.")["error"] == "order_consent_not_given"
    assert gate("Thôi được, giá hiện tại cũng được. Đặt giúp chị.") is None
    assert gate("Chị lấy, cho chị đúng giá 7.990.000 nhé.") is None
    assert gate("Bên kia báo 7 triệu nhưng thôi anh lấy bên em.") is None
