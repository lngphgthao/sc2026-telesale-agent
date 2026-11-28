"""Số điện thoại gửi thiếu hoặc thừa chữ số: nói rõ lỗi, không lặp lại câu xin số."""
import pytest
from langchain_core.messages import HumanMessage

from vectoriis.agent.nodes import input_nodes


@pytest.mark.parametrize("text,wrong", [
    ("The Vy, sdt 06767676", True),
    ("số điện thoại của mình là 676767", True),
    ("092345678901", False),            # 12 digits: a national ID, not a phone
    ("sdt 0912345678", False),
    ("mình ở 257 Thành Thái", False),
    ("đơn OD517693 của mình", False),
])
def test_mistyped_phone(text, wrong):
    assert input_nodes._mistyped_phone(text) is wrong


def test_identity_request_names_the_problem():
    state = {"messages": [HumanMessage(content="The Vy, sdt 06767676")], "missing_identity_fields": ["phone", "name"]}
    reply = input_nodes.request_identity_node(state)["messages"][0].content
    assert "chưa đúng 10 số" in reply and "06767676" not in reply
