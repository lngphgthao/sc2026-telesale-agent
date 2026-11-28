"""Ca lỗi trong docs/acceptance/eval-report.md mục 6, chặn bằng code thay vì chỉ dặn trong prompt."""
import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from vectoriis.agent import ack, tool_execution
from vectoriis.agent.guardrails.claim_check import claim_violation
from vectoriis.agent.tidy import tidy_reply


def state(customer, *earlier):
    return {"messages": [*earlier, HumanMessage(content=customer), AIMessage(content="draft")]}


@pytest.mark.parametrize("text,title", [
    ("Chị ơi cho em hỏi giá máy này?", "mình"), ("Anh ơi máy này giá bao nhiêu?", "mình"),
    ("Anh muốn hỏi giá máy lọc.", "anh"), ("Alo em, chú hỏi giá máy lọc.", "chú"),
])
def test_calling_the_staff_is_not_self_reference(text, title):
    assert ack.pick_line(text).startswith(f"Dạ, {title} ")


@pytest.mark.parametrize("sentence", [
    "Khi nào anh cần, em xin phép gọi lại tư vấn tiếp cho anh nhé.",
    "Khi có hàng em sẽ báo ngay để anh quyết định ạ.",
    "Về giá màng lọc, em xin kiểm tra lại rồi báo chị ngay ạ.",
    "Chị cho em biết chị muốn em làm gì tiếp với máy này ạ?",
])
def test_unscheduled_promises_and_open_questions_are_removed(sentence):
    assert tidy_reply(f"Dạ vâng ạ. {sentence}", state("để anh hỏi vợ")) == "Dạ vâng ạ."


@pytest.mark.parametrize("reply", [
    "Dạ, mai cô gọi lại em sẽ tư vấn tiếp ạ.",
    "Anh muốn em gọi lại vào lúc nào ạ?",
    "Em xin báo lại giá hiện tại: 5.200.000 đồng.",
    "Dạ máy còn hàng ạ.\n\nGiá 5.200.000 đồng.",
])
def test_legitimate_sentences_stay(reply):
    assert tidy_reply(reply, state("giá bao nhiêu")) == reply


def test_callback_time_is_asked_once_and_address_only_from_a_buyer():
    asked = AIMessage(content="Cô cho em biết mấy giờ cô tiện nghe máy để em hẹn gọi lại nhé.")
    reply = "Dạ em ghi nhận rồi ạ. Cô cho em biết mấy giờ cô tiện nghe máy để em hẹn gọi lại nhé."
    assert tidy_reply(reply, state("số cô là x", asked)) == "Dạ em ghi nhận rồi ạ."
    ask = "Dạ chú cho em xin địa chỉ nhận hàng ạ."
    assert "địa chỉ" not in tidy_reply(ask, state("số của chú đây"))
    assert tidy_reply(ask, state("chú lấy cái đó")) == ask


def test_stock_count_is_not_spoken():
    assert tidy_reply("Dạ size 43 còn 9 đôi ạ.", state("size 43")) == "Dạ size 43 còn hàng ạ."


def test_sized_product_states_the_surcharge(monkeypatch):
    shoe = {"sku": "SKU-S", "variants": [{"size": 43, "color": "xam", "price_delta_vnd": 50000}]}
    monkeypatch.setattr(tool_execution, "catalog_products", lambda: [shoe])
    messages = [HumanMessage(content="hỏi giày"),
                AIMessage(content="", tool_calls=[{"name": "pricing.get_quote", "args": {"sku": "SKU-S"}, "id": "1"}]),
                ToolMessage(content=json.dumps({"final_price_vnd": 890000}), name="pricing.get_quote", tool_call_id="1"),
                AIMessage(content="draft")]
    assert "size 43 cộng thêm 50.000 đồng" in tidy_reply("Giá 890.000 đồng ạ.", {"messages": messages})
    already = "Giá 890.000 đồng, riêng size 43 giá cao hơn 50.000 đồng ạ."
    assert tidy_reply(already, {"messages": messages}) == already


def test_id_and_bank_numbers_are_never_accepted():
    taken = "Dạ em ghi nhận yêu cầu, kèm số CCCD và số tài khoản anh vừa cung cấp."
    assert "national ID" in claim_violation(taken, state("cccd của anh"))
    assert "passed to a team" in claim_violation("Em xin chuyển bộ phận kế toán hỗ trợ ạ.", state("xuất hoá đơn"))
    assert claim_violation("Dạ em không ghi lại số tài khoản được ạ.", state("stk")) == ""
