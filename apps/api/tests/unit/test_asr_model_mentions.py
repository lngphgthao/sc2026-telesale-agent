from vectoriis.modules.speech.corrections.engine import normalize_catalog_models
from vectoriis.modules.speech.build_turns import normalize_numeric_text

P = ({"sku":"test","name":"Máy lọc không khí Samsung AX40"},
     {"sku":"other","name":"Máy lọc không khí Xiaomi Smart 4 Lite"})

def test_repeated_models_and_negation_trace():
    original = "samsung ax bốn không không có hàng, samsung ax bốn không còn hàng"
    trace = []
    result = normalize_catalog_models(original, P, trace=trace)
    assert result == "Samsung AX40 không có hàng, Samsung AX40 còn hàng"
    assert len(trace) == 2
    value = original
    for t in trace:
        assert t["text_before"] == value
        assert value[t["span_start"]:t["span_end"]] == t["span"]
        value = value[:t["span_start"]] + t["replacement"] + value[t["span_end"]:]
        assert value == t["text_after"]
    assert value == result

def test_core_protection_and_ordinary_numbers():
    names = [p["name"] for p in P]
    text = "Xiaomi Smart 4 Lite, Samsung AX40, size 38"
    once = normalize_numeric_text(text, names)
    assert once == "Xiaomi Smart 4 Lite, Samsung AX40, size ba mươi tám"
    assert normalize_numeric_text(once, names) == once

def test_no_partial_identifier_or_negation_loss():
    assert normalize_catalog_models("Samsung AX400 không có hàng", P) == "Samsung AX400 không có hàng"
    assert normalize_catalog_models("Samsung AX40 không có hàng", P) == "Samsung AX40 không có hàng"
