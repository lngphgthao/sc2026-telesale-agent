"""Lỗi từ runs/fix-check: SC-51 đặt sai biến thể, câu "chưa thể xác minh", giá đọc thành chữ."""
import pytest

from vectoriis.agent import tool_execution
from vectoriis.agent.guardrails.claim_check import order_confirmation
from vectoriis.agent.nodes import persistence_nodes, safety_nodes
from vectoriis.agent.variants import matching_variant, stated_variant

SHOE = {"sku": "SKU-SN-CAS", "variants": [
    {"variant_sku": "SKU-SN-CAS-43-XAM", "size": 43, "color": "xam", "price_delta_vnd": 50000},
    {"variant_sku": "SKU-SN-CAS-43-DEN", "size": 43, "color": "den", "price_delta_vnd": 50000},
]}


@pytest.mark.parametrize("text,expected", [
    ("Size 43, màu xám nha.", {"size": "43", "color": "xam"}),
    ("cho mình size M màu xanh navy", {"size": "M", "color": "navy"}),
    ("không lấy màu đen đâu, lấy màu xám", {"color": "xam"}),
    ("Còn size 41 màu đen không em?", {}),
    ("Chị mang cỡ 39. Giày này đi mưa được không?", {"size": "39"}),
    ("Cô muốn hỏi máy lọc cho phòng 20 mét vuông", {}),
])
def test_stated_variant(text, expected):
    assert stated_variant(text) == expected


def test_variant_needs_every_attribute():
    assert matching_variant(SHOE, {"size": "43", "color": "xam"})["variant_sku"] == "SKU-SN-CAS-43-XAM"
    assert matching_variant(SHOE, {"size": "43"}) is None


def test_size_and_color_reach_the_profile_without_memory_write():
    facts = persistence_nodes._stated_profile_facts("Size 43, màu xám nha.")
    assert (facts["size"], facts["color"]) == ("43", "xam")


def test_parent_order_is_bound_to_the_remembered_variant(monkeypatch):
    monkeypatch.setattr(tool_execution, "_catalog_product", lambda sku: SHOE if sku == "SKU-SN-CAS" else None)
    monkeypatch.setattr(tool_execution, "_quote_for",
                        lambda state, sku: {"final_price_vnd": 890000} if sku == "SKU-SN-CAS" else None)
    state = {"call_brief": {"profile_facts": {"size": "43", "color": "xam"}}, "messages": []}
    args = tool_execution._complete_order_args({"sku": "SKU-SN-CAS", "price_vnd": 890000}, state)
    assert (args["sku"], args["price_vnd"]) == ("SKU-SN-CAS-43-XAM", 940000)


def test_price_said_in_words_counts_as_quoted():
    assert persistence_nodes._price_was_spoken(5_200_000, "giá 5 triệu 200 nghìn, còn hàng")
    assert not persistence_nodes._price_was_spoken(5_200_000, "giá 5 triệu 900 nghìn")


@pytest.mark.parametrize("feedback,expected", [
    ("The reply discloses internal evidence: giá nhập", "không thể giảm thêm"),
    ("Promises later contact without a successful schedule.callback or handoff.transfer.", "ngày giờ nào"),
])
def test_rejected_reply_has_a_truthful_fallback(feedback, expected):
    reply = safety_nodes._rejection_reply(feedback)
    assert expected in reply and "chưa thể xác minh" not in reply


def test_order_confirmation_says_the_date_in_vietnamese_order(monkeypatch):
    from vectoriis.agent.guardrails import claim_check
    monkeypatch.setattr(claim_check, "created_orders",
                        lambda state: [{"result": {"order_id": "OD1", "estimated_delivery": "2026-10-14"}}])
    assert "ngày 14/10." in order_confirmation({})


def test_rejected_return_greeting_keeps_the_remembered_needs(monkeypatch):
    from vectoriis.agent import tool_execution as tools
    monkeypatch.setattr(safety_nodes, "review_case",
                        lambda state, reply: {"opening_facts": {"room_area_m2": 15, "budget_vnd": 8_000_000}})
    monkeypatch.setattr(safety_nodes, "evidence_reply",
                        lambda state, quote_anyway=False: "Dạ máy hiện có giá 7.990.000 đồng ạ.")
    monkeypatch.setattr(tools, "catalog_products", lambda: [{"sku": "SKU-X", "name": "Máy X"}])
    from langchain_core.messages import HumanMessage
    text = "Phòng là 25 mét vuông. Rồi, chị lấy, cho chị giá 7690000 nhé."
    state = {"messages": [HumanMessage(content=text)], "customer_info": {"honorific": "chị"},
             "current_call_context": {"original_text": text, "selected_sku": "SKU-X"}}
    reply = safety_nodes.returning_reply(state)
    assert "Máy X" in reply and "25 mét vuông" in reply and "8.000.000" in reply
    assert "7.690.000 đồng chị nhắc hiện không còn áp dụng" in reply
    dotted = "Rồi, chị lấy giá 7.690.000 nhé."
    state = {**state, "messages": [HumanMessage(content=dotted)], "current_call_context": {"original_text": dotted}}
    assert "7.690.000 đồng chị nhắc hiện không còn áp dụng" in safety_nodes.returning_reply(state)
