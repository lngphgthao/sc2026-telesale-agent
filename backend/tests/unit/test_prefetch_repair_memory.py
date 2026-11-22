import json

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.graph.nodes import prefetch, safety_nodes
from src.graph.nodes.persistence_nodes import _stated_profile_facts


def test_named_product_matches_short_and_full_names_only_when_unique():
    assert prefetch.named_product("Alo em, chị hỏi máy lọc không khí AirPure Y cho phòng 25 mét vuông") == "SKU-AP-Y"
    assert prefetch.named_product("cho anh hỏi Xiaomi Smart 4 Pro giá bao nhiêu") == "SKU-XM-4P"
    assert prefetch.named_product("Máy lọc không khí Samsung AX40 còn không em") == "SKU-SS-AX40"
    assert prefetch.named_product("chị muốn mua máy lọc không khí") is None


def _quote(sku, price):
    return {"sku": sku, "list_price_vnd": price, "final_price_vnd": price, "applied_promos": []}


def test_order_executor_only_for_a_clear_single_item_order():
    state = {"messages": [HumanMessage(content="x")], "call_brief": {}}
    args = prefetch._order_args(state, "SKU-AP-Y", "Ừ lấy luôn cái AirPure Y, giao về 15 phố Huế, thanh toán khi nhận hàng nhé", _quote("SKU-AP-Y", 5200000))
    assert args["sku"] == "SKU-AP-Y" and args["price_vnd"] == 5200000 and args["payment"] == "COD"
    assert args["address"].startswith("15 phố Huế")
    quote = _quote("SKU-AP-Y", 5200000)
    assert prefetch._order_args(state, "SKU-AP-Y", "Giá bao nhiêu, có giảm không em?", quote) is None
    assert prefetch._order_args(state, "SKU-AP-Y", "để chị hỏi chồng rồi lấy sau", quote) is None
    assert prefetch._order_args(state, "SKU-AP-Y", "lấy 2 cái luôn em", quote) is None
    # Sized product without a chosen variant: the planner must pick the variant.
    assert prefetch._order_args(state, "SKU-SN-CAS", "chốt luôn em", _quote("SKU-SN-CAS", 890000)) is None
    assert prefetch._order_args(state, "SKU-SN-CAS-39-DEN", "chốt luôn em", _quote("SKU-SN-CAS-39-DEN", 890000))["sku"] == "SKU-SN-CAS-39-DEN"
    # The customer still believes last session's price: the planner tells them first.
    old = {**state, "call_brief": {"products_advised": [{"sku": "SKU-AP-PRO", "price_quoted_vnd": 7690000}]}}
    assert prefetch._order_args(old, "SKU-AP-PRO", "lên đơn cho chị", _quote("SKU-AP-PRO", 7990000)) is None


def test_return_call_targets_the_previous_product_on_the_first_turn():
    state = {"messages": [HumanMessage(content="Alo em, hôm trước chị có hỏi máy lọc đó")],
             "call_brief": {"is_returning": True, "products_advised": [{"sku": "SKU-AP-X", "name": "Máy lọc không khí AirPure X"}]},
             "current_call_context": {}}
    assert prefetch.target_sku(state, "Alo em, hôm trước chị có hỏi máy lọc đó") == ("SKU-AP-X", "brief")
    assert prefetch.target_sku(state, "chị muốn hỏi AirPure Pro") == ("SKU-AP-PRO", "named")


def test_retry_repairs_wording_without_tools_unless_feedback_needs_a_lookup():
    assert safety_nodes.retry_node({"guardrail_feedback": "The reply states an unsupported price"})["repair_only"] is True
    assert safety_nodes.retry_node({"guardrail_feedback": "Call pricing.get_quote before saying ..."})["repair_only"] is False


def test_fallback_speaks_verified_quote_instead_of_cannot_verify():
    state = {"session_id": "S1", "customer_id": "C1", "current_call_context": {"selected_sku": "SKU-AP-Y"},
             "messages": [
                 HumanMessage(content="giá bao nhiêu em"),
                 AIMessage(content="", tool_calls=[
                     {"name": "pricing.get_quote", "id": "q1", "args": {"sku": "SKU-AP-Y"}, "type": "tool_call"},
                     {"name": "inventory.check", "id": "i1", "args": {"sku": "SKU-AP-Y"}, "type": "tool_call"}]),
                 ToolMessage(content=json.dumps({"sku": "SKU-AP-Y", "final_price_vnd": 5200000, "freeship": True}), name="pricing.get_quote", tool_call_id="q1"),
                 ToolMessage(content=json.dumps({"sku": "SKU-AP-Y", "in_stock": True, "qty": 5}), name="inventory.check", tool_call_id="i1"),
                 AIMessage(content="Dạ máy giá 4 triệu ạ.\n"),
             ]}
    reply = safety_nodes.safe_fallback_node(state)["messages"][0].content
    assert "5.200.000 đồng" in reply and "còn hàng" in reply and "AirPure Y" in reply
    assert "chưa thể xác minh" not in reply and "4 triệu" not in reply


def test_fallback_confirms_callback_and_moved_time():
    state = {"session_id": "S1", "customer_id": "C1", "current_call_context": {},
             "messages": [
                 HumanMessage(content="thứ hai 9h gọi lại nhé"),
                 AIMessage(content="", tool_calls=[{"name": "schedule.callback", "id": "c1", "args": {"callback_at": "2026-10-26T09:00"}, "type": "tool_call"}]),
                 ToolMessage(content=json.dumps({"callback_id": "CB1", "callback_at": "2026-10-27T09:00", "moved_from": "2026-10-26T09:00"}), name="schedule.callback", tool_call_id="c1"),
             ]}
    reply = safety_nodes.safe_fallback_node(state)["messages"][0].content
    assert "09:00 ngày 27/10/2026" in reply and "26/10/2026" in reply


def test_customer_stated_blockers_and_competitor_prices_are_remembered():
    assert _stated_profile_facts("Cũng được, nhưng để chị hỏi chồng đã rồi gọi lại em nhé.")["blocker"] == "can_hoi_nguoi_nha"
    rival = _stated_profile_facts("Đắt quá em ơi, bên kia có 4,5 triệu thôi, để cô xem lại đã.")
    assert rival == {"blocker": "so_sanh_gia", "objection": "dat_qua", "competitor_price_vnd": 4_500_000}
    assert "blocker" not in _stated_profile_facts("Phòng 25 mét vuông, ngân sách 5 triệu")


def test_web_chat_visitor_id_is_not_used_as_a_phone():
    from src.eval.service import registered_call_identity
    channel, fields = registered_call_identity("web_chat", "web.362645", {"phone": "0901557664", "name": "Hạnh"})
    assert channel == "web_chat" and fields["phone"] == "0901557664"
