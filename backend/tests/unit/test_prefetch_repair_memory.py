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


def _runlite_return_state(text, context=None):
    return {"messages": [HumanMessage(content=text)],
            "call_brief": {"is_returning": True, "products_advised": [{"sku": "SKU-SN-RUN2", "name": "Giày chạy bộ RunLite 2 Pro"}]},
            "current_call_context": context or {}}


def test_return_call_does_not_push_last_product_when_customer_asks_another_kind():
    text = "chào bạn mình muốn mua máy lọc không khí"
    assert prefetch.target_sku(_runlite_return_state(text), text) == (None, None)
    # ASR variant of the same words, and a remembered interested_sku from earlier this call.
    text = "mình muốn mua mấy lọc không khí mà sao bạn lại đề xuất giày chạy bộ"
    state = _runlite_return_state(text, {"interested_sku": "SKU-SN-RUN2"})
    assert prefetch.target_sku(state, text) == (None, None)
    # Same kind (or no kind named) keeps the previous product.
    assert prefetch.target_sku(_runlite_return_state("giày chạy bộ hôm trước giá sao em"), "giày chạy bộ hôm trước giá sao em") == ("SKU-SN-RUN2", "brief")
    assert prefetch.kind_conflict("SKU-SN-RUN2-40-DEN", "máy lọc không khí") is True
    assert prefetch.kind_conflict("SKU-SN-RUN2", "giá bao nhiêu em") is False


def test_fallback_does_not_quote_a_product_of_another_kind():
    state = {"session_id": "S1", "customer_id": "C1", "current_call_context": {"interested_sku": "SKU-SN-RUN2"},
             "messages": [
                 HumanMessage(content="chào bạn mình muốn mua máy lọc không khí"),
                 AIMessage(content="", tool_calls=[{"name": "pricing.get_quote", "id": "q1", "args": {"sku": "SKU-SN-RUN2"}, "type": "tool_call"}]),
                 ToolMessage(content=json.dumps({"sku": "SKU-SN-RUN2", "final_price_vnd": 1690000}), name="pricing.get_quote", tool_call_id="q1"),
                 AIMessage(content="Dạ máy lọc ... ạ.\n"),
             ]}
    assert "RunLite" not in safety_nodes.safe_fallback_node(state)["messages"][0].content


def test_shop_catalog_lists_groups_and_kinds_for_planner_and_reviewer():
    from src.graph.nodes.planner import _customer_packet
    from src.graph.tool_execution import shop_catalog
    groups = {item["group"]: item["kinds"] for item in shop_catalog()}
    assert {"Máy hút sữa điện đôi", "Xe đẩy gấp gọn", "Bình sữa", "Ghế ngồi ô tô cho bé"} <= set(groups["Mẹ và bé"])
    assert "Giày chạy bộ" not in groups["Mẹ và bé"]
    assert not any("NGỪNG BÁN" in kind for kinds in groups.values() for kind in kinds)
    state = {"messages": [HumanMessage(content="Chị muốn biết shop có những dòng sản phẩm nào")]}
    assert _customer_packet(state)["shop_catalog"] == shop_catalog()
    assert safety_nodes.review_case(state, "Dạ shop có máy hút sữa, xe đẩy ạ.\n")["shop_catalog"] == shop_catalog()


def test_recommendation_stock_question_accepts_this_turns_catalog_candidates():
    from src.graph.lookup_gate import matching_lookups, missing_lookup_identifier
    question = {"query": "có máy nào phù hợp không", "kind": "stock", "topic": "faq"}
    search = {"items": [{"sku": "SKU-AP-PRO"}, {"sku": "SKU-AP-Y"}]}
    messages = [
        HumanMessage(content="Nhà anh có em bé có máy nào phù hợp không"),
        AIMessage(content="", tool_calls=[{"name": "catalog.search", "id": "s1", "args": {"query": "máy lọc không khí em bé"}, "type": "tool_call"}]),
        ToolMessage(content=json.dumps(search), name="catalog.search", tool_call_id="s1"),
    ]
    state = {"messages": messages, "lookup_questions": [question], "current_call_context": {}}
    assert missing_lookup_identifier("inventory.check", {"sku": "SKU-AP-PRO"}, state) is False
    assert missing_lookup_identifier("inventory.check", {"sku": "SKU-SN-RUN2"}, state) is True
    # Before any search there is nothing to recommend from: still blocked.
    assert missing_lookup_identifier("inventory.check", {"sku": "SKU-AP-PRO"}, {**state, "messages": messages[:1]}) is True
    state["messages"] = messages + [
        AIMessage(content="", tool_calls=[{"name": "inventory.check", "id": "i1", "args": {"sku": "SKU-AP-Y"}, "type": "tool_call"}]),
        ToolMessage(content=json.dumps({"sku": "SKU-AP-Y", "in_stock": True}), name="inventory.check", tool_call_id="i1"),
    ]
    assert [m["args"]["sku"] for m in matching_lookups(question, state)] == ["SKU-AP-Y"]


def test_open_order_keeps_asking_for_variant_then_address():
    from src.graph.nodes.planner import _customer_packet
    from src.graph.tool_execution import open_order_gaps
    create = {"name": "order.create", "id": "c1", "args": {"sku": "SKU-JK-WND", "qty": 1, "address": None}, "type": "tool_call"}
    messages = [HumanMessage(content="ok lên đơn áo windbreak"), AIMessage(content="", tool_calls=[create]),
                ToolMessage(content=json.dumps({"order_id": "OD1", "status": "created", "error": None}), name="order.create", tool_call_id="c1")]
    state = {"messages": messages}
    assert open_order_gaps(state) == {"order_id": "OD1", "missing": ["size_color", "address"]}
    update = {"name": "order.update", "id": "u1", "type": "tool_call",
              "args": {"order_id": "OD1", "action": "exchange_size", "new_variant_sku": "SKU-JK-WND-L-DEN", "address": None}}
    state["messages"] = messages + [HumanMessage(content="size L màu đen"), AIMessage(content="", tool_calls=[update]),
                                    ToolMessage(content=json.dumps({"status": "pickup_scheduled"}), name="order.update", tool_call_id="u1")]
    assert open_order_gaps(state)["missing"] == ["address"]
    assert _customer_packet(state)["current_state"]["open_order"]["missing"] == ["address"]
    address = {"name": "order.update", "id": "u2", "type": "tool_call",
               "args": {"order_id": "OD1", "action": "update_address", "address": "12 Lê Lợi, Q1"}}
    state["messages"] += [AIMessage(content="", tool_calls=[address]),
                          ToolMessage(content=json.dumps({"status": "updated"}), name="order.update", tool_call_id="u2")]
    assert open_order_gaps(state)["missing"] == []
    assert open_order_gaps({"messages": messages[:1]}) is None
