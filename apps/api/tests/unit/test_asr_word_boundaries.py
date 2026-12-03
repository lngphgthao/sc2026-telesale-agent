"""Context-bound spelling corrections and negative controls."""
import pytest
from vectoriis.modules.speech.build_turns import apply_domain_postprocessing

@pytest.mark.parametrize("source,expected", [
    ("alô chị muốn hỏi", "alo chị muốn hỏi"),
    ("a lô em nghe", "alo em nghe"),
    ("dạ, alô chị", "dạ, alo chị"),
    ("shop chịu phí sip hai chiều", "shop chịu phí ship hai chiều"),
    ("sip một chiều", "ship một chiều"),
    ("runlite 2 procis bốn mươi màu đen", "runlite 2 pro size bốn mươi màu đen"),
    ("run lai hai prosize 39", "runlite 2 pro size 39"),
])
def test_contextual_corrections(source, expected):
    actual = apply_domain_postprocessing(source)
    assert actual == expected
    assert apply_domain_postprocessing(actual) == actual

@pytest.mark.parametrize("text", [
    "giao thức sip",
    "sip server đang chạy",
    "tôi nói từ alô trong câu",
    "runlite 2 procis không rõ",
    "procis bốn mươi",
])
def test_negative_controls(text):
    assert apply_domain_postprocessing(text) == text


def test_karofi_context_and_sku():
    from vectoriis.modules.speech.entity_extraction import extract_turn_entities
    products = ({"sku": "SKU-WF-RO9", "name": "Máy lọc nước RO Karofi 9 lõi"},)
    text = apply_domain_postprocessing("dạ máy kazo phi chín lõi bên em")
    assert text == "dạ máy karofi chín lõi bên em"
    from vectoriis.modules.speech.corrections.engine import normalize_catalog_models
    text = normalize_catalog_models(text, products)
    entities, _ = extract_turn_entities(text, products=products)
    assert entities["sku"] == "SKU-WF-RO9"
    assert apply_domain_postprocessing("máy lọc nước kazo phi còn hàng") == "máy lọc nước karofi còn hàng"
    assert apply_domain_postprocessing("kazo phi") == "kazo phi"
    assert apply_domain_postprocessing("máy kazo phi không rõ mẫu") == "máy kazo phi không rõ mẫu"


@pytest.mark.parametrize("phrase", [
    "máy lọc nước carophy chín lỗi",
    "máy lọc nước carophy chín lõi",
    "máy lọc nước RO carophy 9 lõi",
])
def test_microphone_carophy_full_name_and_sku(phrase):
    from vectoriis.modules.speech.entity_extraction import extract_turn_entities
    source = f"bên em có {phrase} không"
    text = apply_domain_postprocessing(source)
    assert text == "bên em có máy lọc nước ro karofi 9 lõi không"
    assert apply_domain_postprocessing(text) == text
    products = ({"sku": "SKU-WF-RO9", "name": "Máy lọc nước RO Karofi 9 lõi"},)
    entities, _ = extract_turn_entities(text, products=products)
    assert entities["sku"] == "SKU-WF-RO9"


@pytest.mark.parametrize("text", [
    "carophy", "máy lọc nước carophy còn hàng",
    "máy lọc nước carophy mười lõi", "máy lọc không khí carophy 9 lõi",
])
def test_carophy_requires_complete_nine_stage_context(text):
    assert apply_domain_postprocessing(text) == text
