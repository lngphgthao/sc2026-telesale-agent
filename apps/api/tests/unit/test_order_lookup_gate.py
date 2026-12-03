"""A customer asking about their own order needs no order code: their verified phone is the target."""
from vectoriis.agent.guardrails import lookup_gate

PHONE = "0965384535"
IDENTIFIED = {"customer_id": "C032", "needs_identity": False, "customer_info": {"phone": PHONE}}


def _question(query):
    return {"kind": "order", "query": query, "topic": "faq"}


def test_order_question_without_code_targets_the_verified_phone():
    assert lookup_gate.lookup_args(_question("Đơn hàng của mình đang đến đâu rồi"), IDENTIFIED) == {"customer_phone": PHONE}


def test_order_code_in_the_question_wins():
    assert lookup_gate.lookup_args(_question("đơn OD301177 đến đâu"), IDENTIFIED) == {"order_id": "OD301177"}


def test_two_order_codes_are_not_guessed():
    assert lookup_gate.lookup_args(_question("đơn OD301177 hay OD188213"), IDENTIFIED) is None


def test_unidentified_customer_gets_no_target():
    assert lookup_gate.lookup_args(_question("đơn của mình đâu"), {"needs_identity": True}) is None
    assert lookup_gate.lookup_args(_question("đơn của mình đâu"), {"customer_id": "C1", "needs_identity": False}) is None


def test_gate_lets_the_phone_lookup_through_and_blocks_other_targets():
    state = {**IDENTIFIED, "lookup_questions": [_question("Đơn hàng của mình đang đến đâu rồi")]}
    assert not lookup_gate.missing_lookup_identifier("order.status", {"customer_phone": PHONE}, state)
    assert lookup_gate.missing_lookup_identifier("order.status", {"customer_phone": "0900000000"}, state)


def test_confirmation_wording_counts_as_an_order_question():
    for text in ("Shop xác nhận giúp mình đơn đã đặt chưa", "Mình đã đặt rồi, confirm giúp mình nhé", "đơn của mình đến đâu rồi"):
        questions = lookup_gate.lookup_questions([{"kind": "order", "query": text}], text)
        assert questions, text
    assert not lookup_gate.lookup_questions([{"kind": "order", "query": "giá bao nhiêu"}], "giá bao nhiêu")
