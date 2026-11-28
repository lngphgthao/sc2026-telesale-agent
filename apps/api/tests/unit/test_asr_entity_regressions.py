"""Regression tests for numeric values, contextual evidence and conservative turns."""
from copy import deepcopy

import pytest

from vectoriis.modules.speech.build_turns import build_dialogue_turns, normalize_numeric_text, _parse_vi_number, number_to_words
from vectoriis.modules.speech.entity_extraction import attach_entities, extract_turn_entities
from vectoriis.modules.speech.entity_primitives import extract_entities
from vectoriis.modules.speech.audio.diarization import group_voice_windows

def dialogue(*rows):
    return {"turns": [{"idx": n, "speaker": role, "raw_text": text, "text": text}
                      for n, (role, text) in enumerate(rows, 1)]}

@pytest.mark.parametrize("value", [0, 100, 1000, 2040000, 2990000, 7990000, 109000, 1010000])
def test_numeric_round_trip_does_not_change_value(value):
    assert _parse_vi_number(number_to_words(value)) == value

def test_zero_hundreds_and_zero_thousands_remain_zero():
    assert _parse_vi_number("hai triệu không trăm bốn mươi nghìn") == 2040000
    assert _parse_vi_number("không nghìn") == 0

@pytest.mark.parametrize("raw, expected", [
    ("giá bảy triệu chín trăm chín mươi nghìn đồng", 7990000),
    ("giá hai triệu không trăm bốn mươi nghìn đồng", 2040000),
    ("giá 7.990.000 đồng", 7990000),
    ("giá 6 triệu 450 nghìn", 6450000),
])
def test_full_text_chain_preserves_the_entire_amount(raw, expected, asr_catalog):
    d = build_dialogue_turns([{"text": raw, "speaker": "A"}], "regression")
    t = d["turns"][0]
    assert t["raw_text"] == raw
    assert extract_turn_entities(t["text"], raw, products=())[0]["price_vnd"] == expected
    assert normalize_numeric_text(t["text"]) == t["text"]

def test_saving_and_competitor_amount_cannot_replace_sale_price():
    d = dialogue(("A", "Giá bán bốn triệu bảy trăm chín mươi nghìn đồng."),
                 ("A", "Tiết kiệm một trăm lẻ chín nghìn đồng."),
                 ("C", "Bên kia giá bốn triệu đồng."))
    attach_entities(d, products=())
    assert d["entities"]["price_vnd"] == 4790000
    assert d["entities"]["saving_vnd"] == 109000
    assert d["entities"]["competitor_price_vnd"] == 4000000
    assert d["entity_relation_evidence"][1]["role"] == "saving_vnd"
    assert d["entity_relation_evidence"][1]["evidence_text"]

def test_budget_answer_inherits_only_previous_question():
    d = dialogue(("A", "Ngân sách anh khoảng bao nhiêu?"),
                 ("C", "Khoảng năm triệu thôi em."),
                 ("A", "Giá bán bốn triệu tám trăm chín mươi nghìn đồng."))
    attach_entities(d, products=())
    assert d["entities"]["budget_vnd"] == 5000000
    assert d["entities"]["price_vnd"] == 4890000

def test_uncued_amount_is_not_a_sale_price():
    assert "price_vnd" not in extract_turn_entities("xe đẩy hai triệu", products=())[0]

def test_regional_zero_needs_a_digit_sequence_and_phone_is_never_padded():
    assert extract_entities("số hông chín ba hông một ba hai hông năm chín")["phone"] == "0930132059"
    assert "phone" not in extract_entities("số hông chín ba hông một ba hai hông năm")
    assert "phone" not in extract_entities("số điện thoại của chị Hồng là gì")
    assert "phone" not in extract_entities("1234567890")
    assert "phone" not in extract_entities("090123456789")

def test_conflicting_phone_numbers_are_not_guessed():
    d = dialogue(("C", "Số 0901234567."), ("C", "Số 0907654321."))
    attach_entities(d, products=())
    assert "phone" not in d["entities"]

def test_sizes_share_generic_schema_but_retain_exchange_relation():
    d = dialogue(("C", "Đã nhận size bốn mươi."), ("C", "Muốn đổi sang size bốn mươi mốt."))
    attach_entities(d, products=())
    assert d["entities"]["size"] == "41"
    assert d["entities"]["size_old"] == 40
    assert d["entities"]["size_new"] == 41
    assert extract_turn_entities("muốn đổi sang size L", products=())[0]["size"] == "L"

def test_extension_fields_need_explicit_utterance_evidence():
    e, _ = extract_turn_entities("Dạ warranty months của sản phẩm là hai mươi tư.", products=())
    assert e["warranty_months"] == 24
    assert "warranty_months" not in extract_turn_entities("Máy lọc Alpha X.", products=())[0]

def test_grouping_preserves_unknown_voice_and_full_pause_boundaries():
    spans = [{"start": 0, "end": 1, "speaker_id": 0},
             {"start": 1.5, "end": 2, "speaker_id": 0},
             {"start": 3, "end": 4, "speaker_id": 0},
             {"start": 4.1, "end": 4.3, "speaker_id": None},
             {"start": 4.4, "end": 5, "speaker_id": 0}]
    original = deepcopy(spans)
    out = group_voice_windows(spans)
    assert len(out) == 4
    assert out[0]["end"] == 2
    assert spans == original

def test_empty_segments_do_not_leave_turn_index_holes(asr_catalog):
    d = build_dialogue_turns([{"text": ""}, {"text": "xin chào"}], "index")
    assert [t["idx"] for t in d["turns"]] == [1]

def test_short_window_needs_both_voice_and_embedding_support():
    import numpy as np
    from vectoriis.modules.speech.audio.diarization import resolve_short_windows
    spans = [{"start":0,"end":2},{"start":2,"end":2.3},{"start":2.5,"end":4}]
    sim = np.array([[.8,.2],[.5,.51],[.8,.2]])
    assert resolve_short_windows([0,None,0],sim,spans) == [0,0,0]
    assert resolve_short_windows([0,None,1],sim,spans) == [0,None,1]
    sim[1] = [.1,.9]
    assert resolve_short_windows([0,None,0],sim,spans) == [0,None,0]
    sim[1] = [.5,.51]
    spans[1]["overlap_fraction"] = .5
    assert resolve_short_windows([0,None,0],sim,spans) == [0,None,0]

def test_customer_address_not_overwritten_by_trailing_order_readback():
    d = dialogue(("C", "Địa chỉ là số bảy mươi tám đường Trần Phú nhé."),
                 ("A", "Giao tới số bảy mươi tám đường Trần Phú một máy lọc giá sáu triệu đồng."))
    attach_entities(d, products=())
    assert d["entities"]["address"] == "số 78 đường Trần Phú"

def test_competing_shop_price_is_not_our_sale_price():
    d = dialogue(("A", "Giá hai triệu chín trăm chín mươi nghìn đồng."),
                 ("C", "Bên cửa hàng khác họ bảo giá hai triệu sáu trăm chín mươi nghìn đồng."))
    attach_entities(d,products=())
    assert d["entities"]["price_vnd"] == 2990000
    assert d["entities"]["competitor_price_vnd"] == 2690000
