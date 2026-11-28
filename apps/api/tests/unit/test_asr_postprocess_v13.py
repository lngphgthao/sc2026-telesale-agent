"""General rules and negative controls; no dialogue IDs or reference data."""
from vectoriis.modules.speech.build_turns import _parse_vi_number, build_dialogue_turns
from vectoriis.modules.speech.corrections.engine import _best_span, normalize_catalog_models
from vectoriis.modules.speech.entity_extraction import attach_entities, extract_turn_entities

PRODUCTS = ({"sku": "demo", "name": "Máy lọc không khí Samsung AX40"},)

def dialogue(rows):
    d = {"turns": [{"idx": i, "speaker": role, "text": text, "raw_text": text}
                   for i, (role, text) in enumerate(rows, 1)]}
    attach_entities(d, products=PRODUCTS)
    return d

def test_complete_model_span_and_negation():
    text = "samsung ax bốn không không có hàng"
    _, start, end = _best_span(text, "Samsung AX40")
    assert text[start:end] == "samsung ax bốn không"
    assert normalize_catalog_models(text, PRODUCTS) == "Samsung AX40 không có hàng"
    assert normalize_catalog_models("Samsung AX40 không có hàng", PRODUCTS) == "Samsung AX40 không có hàng"

def test_malformed_number_is_not_added():
    assert _parse_vi_number("ba mươi tám một") is None
    assert _parse_vi_number("ba mươi tám") == 38
    assert _parse_vi_number("bảy triệu chín trăm chín mươi nghìn") == 7990000
    assert _parse_vi_number("một triệu không trăm linh năm nghìn") == 1005000

def test_requested_size_survives_inventory():
    d = dialogue([("C", "tôi muốn đổi sang size ba mươi tám"),
                  ("A", "em kiểm tra size ba mươi chín")])
    assert d["entities"]["size"] == "38"
    assert d["entities"]["size_new"] == 38

def test_address_readback_agreement_and_conflict():
    d = dialogue([("C", "địa chỉ là số tám mươi sáu Trần Phú ạ"),
                  ("A", "địa chỉ là số tám mươi sáu đường Trần Phú")])
    assert d["entities"]["address"] == "số 86 đường Trần Phú"
    d = dialogue([("C", "địa chỉ là số tám đường Trần Phú"),
                  ("A", "địa chỉ là số chín đường Trần Phú")])
    assert "address" not in d["entities"]
    assert any(w["field"] == "address" for w in d["entity_warnings"])

def test_context_answers_and_phone_no_digit_repair():
    d = dialogue([("C", "bảo hành bao lâu"), ("A", "hai mươi tư tháng")])
    assert d["entities"]["warranty_months"] == 24
    d = dialogue([("A", "cho em xin số điện thoại"),
                  ("C", "hồng chín một năm tám tám một ba chín chín")])
    assert d["entities"]["phone"] == "0915881399"
    d = dialogue([("A", "cho em xin số điện thoại"),
                  ("C", "không chín một năm tám một ba chín chín")])
    assert "phone" not in d["entities"]
    d = dialogue([("A", "chị thích màu gì"), ("C", "hồng")])
    assert "phone" not in d["entities"]

def test_gift_does_not_select_main_sku():
    products = ({"sku":"x","name":"AirPure X"},{"sku":"y","name":"AirPure Y"})
    e, _ = extract_turn_entities("AirPure Y tặng màng lọc khi mua AirPure X/Y", products=products)
    assert e["sku"] == "y"

def test_model_identifier_protected_before_number_rendering(asr_catalog):
    d = build_dialogue_turns([{"text":"máy lọc không khí Samsung AX40 không có hàng"}], "control")
    assert "ax40 không có hàng" in d["text"].lower()
