import json

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.graph import claim_check
from src.graph.nodes import safety_nodes

ORDER = {"order_id": "OD283949", "status": "created", "error": None, "total_vnd": 2015000,
         "shipping_fee_vnd": 25000, "estimated_delivery": "2026-10-20"}


def _turn(customer, reply, *, order=None, payment="COD", earlier=()):
    messages = [*earlier, HumanMessage(content=customer)]
    if order is not None:
        call = {"id": "c1", "name": "order.create", "args": {"sku": "SKU-1", "payment": payment}}
        messages += [AIMessage(content="", tool_calls=[call]),
                     ToolMessage(content=json.dumps(order), name="order.create", tool_call_id="c1")]
    messages.append(AIMessage(content=reply))
    return {"messages": messages}


def test_payment_change_without_a_write_is_rejected():
    # dòng 22: the order from an earlier turn was COD, no tool changed it.
    earlier = [AIMessage(content="Dạ em đã tạo đơn OD423793 ạ.")]
    state = _turn("chị chọn chuyển khoản", "Dạ em đã ghi nhận đơn OD423793, thanh toán bằng chuyển khoản.", earlier=earlier)
    assert "payment bank" in claim_check.claim_violation(state["messages"][-1].content, state)


def test_payment_claim_matching_the_write_passes():
    state = _turn("chuyển khoản nhé", "Dạ em đã ghi nhận đơn OD283949, thanh toán chuyển khoản.", order=ORDER, payment="bank")
    assert claim_check.claim_violation(state["messages"][-1].content, state) == ""


def test_invented_order_code_is_rejected():
    state = _turn("đơn của chị", "Đơn OD999999 của chị đang giao ạ.")
    assert "OD999999" in claim_check.claim_violation(state["messages"][-1].content, state)


def test_order_code_from_earlier_spoken_message_is_allowed():
    earlier = [AIMessage(content="Đơn OD111111 đã tạo ạ.")]
    state = _turn("đơn đâu", "Đơn OD111111 dự kiến giao ngày mai ạ.", earlier=earlier)
    assert claim_check.claim_violation(state["messages"][-1].content, state) == ""


def test_created_claim_without_any_write_is_rejected():
    state = _turn("lấy một đôi", "Dạ em đã lên đơn cho mình rồi ạ.")
    assert claim_check.claim_violation(state["messages"][-1].content, state)


def test_fallback_still_confirms_a_created_order():
    # dòng 200: order.create succeeded, the draft failed review and had no order id.
    state = _turn("lấy 1 đôi COD", "Dạ em kiểm tra thêm nhé.", order=ORDER)
    reply = safety_nodes.safe_fallback_node(state)["messages"][0].content
    assert "OD283949" in reply and "2.015.000" in reply and "chưa thể xác minh" not in reply
