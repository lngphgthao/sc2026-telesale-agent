"""The optional Qwen selector must never destroy source ASR evidence."""

import json
from pathlib import Path

import pytest

from src.asr.build_turns import apply_domain_postprocessing
from src.asr.corrections import engine, qwen_client
from src.asr.pipeline import finalize_segments, write_hypothesis


@pytest.fixture(autouse=True)
def reset_qwen_cooldown(monkeypatch):
    monkeypatch.setattr(qwen_client, "_cooldown_until", 0.0)


@pytest.fixture
def products():
<<<<<<< Updated upstream
    catalog = Path(__file__).parents[3] / "BTC-cap-nhat-11-2026" / "catalog" / "products.json"
    return tuple(json.loads(catalog.read_text(encoding="utf-8"))["products"])
=======
    # Unit tests must not depend on an old local catalog export or live Supabase.
    return (
        {"sku":"SKU-SN-RUN1","name":"Giày chạy bộ RunLite 1","category":"giay"},
        {"sku":"SKU-SN-RUN2","name":"Giày chạy bộ RunLite 2 Pro","category":"giay"},
        {"sku":"SKU-SN-SOCK","name":"Tất thể thao 3 đôi","category":"giay"},
        {"sku":"SKU-AP-X","name":"Máy lọc không khí AirPure X","category":"may-loc"},
        {"sku":"SKU-AP-Y","name":"Máy lọc không khí AirPure Y","category":"may-loc"},
    )
>>>>>>> Stashed changes


def test_product_name_is_chosen_then_sku_is_resolved_without_editing_raw(monkeypatch, products, tmp_path):
    monkeypatch.setenv("ASR_QWEN_ENABLED", "true")
    monkeypatch.setattr("src.asr.catalog.get_products", lambda: products)
    seen = []

    def choose(text, choices):
        seen.append((text, choices))
        return "Giày chạy bộ RunLite 2 Pro"

    monkeypatch.setattr(qwen_client, "choose", choose)
    raw = "em muốn lấy run lait 2 pro size 38"
    result = finalize_segments([{"start": 0, "end": 2, "text": raw}], "qwen-test", 2, 0.1)
    turn = result["speaker_segments"][0]
    assert seen and "run lait hai pro" in seen[0][0]  # Input is rule-processed text.
    assert result["raw_text"] == turn["raw_text"] == raw
    assert "RunLite 2 Pro" in turn["text"]
    assert result["text"] == result["full_text"] == turn["text"]
    assert turn["entities"]["sku"] == "SKU-SN-RUN2"
    assert turn["asr_corrections"][0]["status"] == "accepted"
    single, _ = write_hypothesis(result, tmp_path)
    persisted = json.loads(single.read_text(encoding="utf-8"))
    assert persisted["raw_text"] == raw
    assert persisted["speaker_segments"][0]["asr_corrections"]


@pytest.mark.parametrize("answer", [None, "RunLite 9", "UNKNOWN"])
def test_invalid_or_uncertain_choice_keeps_processed_text(monkeypatch, products, answer):
    monkeypatch.setenv("ASR_QWEN_ENABLED", "true")
    monkeypatch.setattr(qwen_client, "choose", lambda _text, _choices: answer)
    text = "em muốn lấy run lait 2 pro size 38"
    corrected, trace = engine.correct_turn(text, products)
    assert corrected == text
    assert trace[0]["status"] == "kept"


def test_brand_only_and_ambiguous_sai_are_not_rewritten(monkeypatch, products):
    monkeypatch.setenv("ASR_QWEN_ENABLED", "true")
    monkeypatch.setattr(qwen_client, "choose", lambda *_: pytest.fail("Qwen should not be called"))
    assert engine.correct_turn("tôi muốn mua AirPure", products) == ("tôi muốn mua AirPure", [])
    assert apply_domain_postprocessing("bạn lấy sai sai giày cho tôi") == "bạn lấy sai sai giày cho tôi"
    assert apply_domain_postprocessing("sai giày thì sao") == "sai giày thì sao"
    assert engine.correct_turn("sai giày thì sao", products) == ("sai giày thì sao", [])
    assert engine.correct_turn("em muốn runlite 2 pro", products) == ("em muốn runlite 2 pro", [])
    assert not any(row[3]["sku"] == "SKU-SN-SOCK" for row in engine._product_candidates("RunLite 3", products))
    assert engine.correct_turn("chị có bé hai tuổi", products) == ("chị có bé hai tuổi", [])


def test_term_only_replaces_exact_span_when_model_confirms(monkeypatch, products):
    monkeypatch.setenv("ASR_QWEN_ENABLED", "true")
    monkeypatch.setattr(qwen_client, "choose", lambda text, choices: "upper" if "upper" in choices else None)
    text, trace = engine.correct_turn("giày có apple bằng vải", products)
    assert text == "giày có upper bằng vải"
    assert trace[-1]["kind"] == "term" and trace[-1]["span"] == "apple"


def test_duplicate_catalog_names_never_choose_a_sku_arbitrarily(monkeypatch, products):
    monkeypatch.setenv("ASR_QWEN_ENABLED", "true")
    duplicate = {**next(p for p in products if p["sku"] == "SKU-SN-RUN2"), "sku": "SKU-SECOND"}
    monkeypatch.setattr(qwen_client, "choose", lambda _text, _choices: duplicate["name"])
    text = "em muốn lấy run lait 2 pro"
    corrected, trace = engine.correct_turn(text, products + (duplicate,))
    assert corrected == text
    assert trace[0]["status"] == "kept"


def test_http_failure_keeps_text(monkeypatch):
    monkeypatch.setattr(qwen_client, "_base_url", lambda: "http://127.0.0.1:1")
    assert qwen_client.choose("run lai hai pro", ["Giày chạy bộ RunLite 2 Pro"]) is None


def test_qwen_client_sends_processed_text_and_rejects_non_choice(monkeypatch):
    monkeypatch.setenv("ASR_QWEN_URL", "http://127.0.0.1:8080")
    calls = []

    def fake_request(url, payload, timeout):
        calls.append((url, payload, timeout))
        return {"choices": [{"message": {"content": "Giày chạy bộ RunLite 2 Pro"}}]}

    monkeypatch.setattr(qwen_client, "_request", fake_request)
    choices = ["Giày chạy bộ RunLite 1", "Giày chạy bộ RunLite 2 Pro"]
    assert qwen_client.choose("runlite 2 pro", choices) == choices[1]
    assert "runlite 2 pro" in calls[0][1]["messages"][1]["content"]
    assert calls[0][0].endswith("/v1/chat/completions")
    monkeypatch.setattr(qwen_client, "_request", lambda *_: {"choices": [{"message": {"content": "RunLite 9"}}]})
    assert qwen_client.choose("runlite 2 pro", choices) is None


