import pytest

from src.graph import tool_gates


def _state(text, **extra):
    return {"current_call_context": {"original_text": text}, **extra}


MEDICAL = {"brief": {"escalation_reason": "cau_hoi_y_te", "escalation_reason_detail": "medical"}}


@pytest.mark.parametrize("text", [
    "Tò mò chút vì xưởng nhà chị hay dùng mấy chất tẩy rửa nặng, không khéo đi mấy bữa lại hỏng thì tiếc.",
    "Ví dụ chị mặc đi đường dài dưới trời nắng gắt thì nó bảo vệ da đc mức độ nào hả em?",
])
def test_spec_questions_are_not_medical_handoffs(text):
    assert tool_gates.gate("handoff.transfer", MEDICAL, _state(text))["error"] == "handoff_not_allowed"


@pytest.mark.parametrize("text", ["Chị bị bệnh da, mặc có sao không?", "Cho chị gặp nhân viên tư vấn nhé"])
def test_real_medical_or_human_requests_still_transfer(text):
    assert tool_gates.gate("handoff.transfer", MEDICAL, _state(text)) is None


@pytest.mark.parametrize("text", [
    "Nếu không chịu được thì chắc chị phải tìm dòng khác, còn nếu ổn thì chị chốt lấy một đôi.",
    "Để chị nghĩ thêm đã nhé",
    "Chị chưa chốt, hỏi lại chồng đã",
])
def test_conditional_agreement_does_not_create_an_order(text):
    assert tool_gates.gate("order.create", {}, _state(text))["error"] == "order_consent_not_given"


@pytest.mark.parametrize("text", ["Dạ đúng rồi em, lấy cho chị một đôi màu xám size 38 nhé.", "Chốt đơn giúp anh", ""])
def test_clear_agreement_creates_an_order(text):
    assert tool_gates.gate("order.create", {}, _state(text)) is None


def test_policy_lookup_binds_the_only_order():
    state = {"customer_info": {"orders": [{"order_id": "OD1", "order_date": "2026-06-15"}]}}
    assert tool_gates.bind_policy_order({"topic": "returns"}, state)["order_id"] == "OD1"
    assert "order_id" not in tool_gates.bind_policy_order({"topic": "faq"}, state)
    two = {"customer_info": {"orders": [{"order_id": "OD1"}, {"order_id": "OD2"}]}}
    assert "order_id" not in tool_gates.bind_policy_order({"topic": "returns"}, two)


@pytest.mark.parametrize("text,expected", [
    ("anh muốn hỏi về quyền đổi trả cho đơn mà anh đã mua từ hôm 15/06/2026.", "2026-06-15"),
    ("chị mua vào ngày 3-7-2026 vừa rồi", "2026-07-03"),
    ("hôm nay là 17/11/2026 chị hỏi giá", None),
    ("mua ngày 31/02/2026", None),
])
def test_stated_purchase_date_selects_the_policy_version(text, expected):
    assert tool_gates.stated_purchase_date(text) == expected
    bound = tool_gates.bind_policy_order({"topic": "returns", "on": "2026-10-15"}, _state(text))
    assert bound["on"] == (expected or "2026-10-15")


def test_model_cannot_choose_a_handoff_without_medical_or_human_words(monkeypatch):
    from unittest.mock import Mock
    from src.graph.nodes import safety_nodes
    model = Mock()
    monkeypatch.setattr("src.config.get_chat_llm", lambda: model)
    spec = {"current_call_context": {"original_text": "áo này bảo vệ da khi đi nắng được mức nào?"}}
    assert safety_nodes.customer_needs_human(spec) is False
    model.invoke.assert_not_called()


def test_gates_fall_back_to_the_running_turn_text(monkeypatch):
    from types import SimpleNamespace
    from src.graph import runtime as graph_runtime
    token = graph_runtime.current_turn.set(SimpleNamespace(customer_text="đơn mua hôm 15/06/2026 thì đổi trả sao?"))
    try:
        assert tool_gates.bind_policy_order({"topic": "returns", "on": "2026-10-15"}, {})["on"] == "2026-06-15"
    finally:
        graph_runtime.current_turn.reset(token)


def test_intake_does_not_transfer_a_product_question_the_model_called_medical(monkeypatch):
    from langchain_core.messages import HumanMessage
    from src.graph.nodes import input_nodes
    monkeypatch.setattr(input_nodes, "classify_intake", lambda text, _context=None: {"action": "handoff_medical", "reply": ""})
    state = {"messages": [HumanMessage(content="áo này bảo vệ da khi đi nắng được mức nào?")]}
    assert input_nodes.input_guardrail_node(state)["intake_action"] == "proceed"
