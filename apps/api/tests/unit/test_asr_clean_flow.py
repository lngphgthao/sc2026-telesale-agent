"""Behavior gates for the selected CLI recipe and shared entity finalization."""
from copy import deepcopy

import numpy as np
import pytest

from vectoriis.modules.speech.audio.diarization import cluster_embeddings, group_voice_windows, speech_regions
from vectoriis.modules.speech.audio.diarization import assign_roles
from vectoriis.modules.speech.audio.zipformer_engine import ZipFormerEngine, MODEL_FILES
from vectoriis.modules.speech.entity_extraction import attach_entities

PRODUCTS = (
    {"sku": "DEMO-X", "name": "Máy lọc Alpha X", "category": "demo"},
    {"sku": "DEMO-Y", "name": "Máy lọc Alpha Y", "category": "demo"},
)


def dialogue(*rows):
    return {"turns": [{"idx": i, "speaker": role, "text": text, "raw_text": text}
                      for i, (role, text) in enumerate(rows, 1)]}


def test_clean_centroids_do_not_force_a_short_ambiguous_voice():
    spans = [{"start": 0, "end": 2, "overlap_fraction": 0},
             {"start": 3, "end": 5, "overlap_fraction": 0},
             {"start": 6, "end": 6.4, "overlap_fraction": 0}]
    vectors = np.array([[1., 0.], [0., 1.], [2**-.5, 2**-.5]])
    labels = cluster_embeddings(vectors, spans, 2)
    assert labels[0] != labels[1]
    assert labels[2] is None
    assert cluster_embeddings(vectors, spans, 1) == [0, 0, 0]
    assert cluster_embeddings(vectors, [{**s, "overlap_fraction": 1.} for s in spans], 2) == [None] * 3


def test_unknown_windows_are_not_joined_or_given_an_opposite_role():
    spans = [{"start": 0, "end": 1, "speaker_id": None},
             {"start": 1, "end": 2, "speaker_id": None},
             {"start": 2, "end": 3, "speaker_id": 0},
             {"start": 3, "end": 4, "speaker_id": 0}]
    assert len(group_voice_windows(spans)) == 3
    parts = [{"speaker_id": 0, "text": "em chào chị"},
             {"speaker_id": None, "text": "chị muốn hỏi giá"}]
    assign_roles(parts)
    assert [x["speaker"] for x in parts] == ["A", None]
    assign_roles(parts, single_speaker_customer=True)
    assert [x["speaker"] for x in parts] == ["C", None]


def test_padding_stops_between_neighbor_voices_and_keeps_original_timestamps(tmp_path):
    engine = ZipFormerEngine(tmp_path)
    spans = [{"start": .1, "end": 1}, {"start": 1.1, "end": 2}]
    original = deepcopy(spans)
    assert engine.decode_interval(spans, 0, 3) == pytest.approx((0, 1.05))
    assert engine.decode_interval(spans, 1, 3) == pytest.approx((1.05, 2.16))
    assert spans == original
    overlap = [{"start": .1, "end": 1.2}, {"start": 1.1, "end": 2}]
    assert engine.decode_interval(overlap, 0, 3)[1] == 1.2
    assert engine.decode_interval(overlap, 1, 3)[0] == 1.1
    assert speech_regions(np.ones(17, dtype=bool), .165)[0]["end"] == .165


def test_file_decoder_uses_beam_four_without_hotwords(monkeypatch, tmp_path):
    import sherpa_onnx
    for name in MODEL_FILES:
        (tmp_path / name).write_bytes(b"test")
    seen = {}

    def create(**options):
        seen.update(options)
        return object()

    monkeypatch.delenv("ASR_DECODING_METHOD", raising=False)
    monkeypatch.delenv("ASR_MAX_ACTIVE_PATHS", raising=False)
    monkeypatch.setattr(sherpa_onnx.OfflineRecognizer, "from_transducer", create)
    ZipFormerEngine(tmp_path).load_model()
    assert seen["decoding_method"] == "modified_beam_search"
    assert seen["max_active_paths"] == 4
    assert not seen.get("hotwords_file")


def test_price_answer_is_linked_to_the_product_question_and_raw_text_is_immutable():
    d = dialogue(("A", "Máy lọc Alpha Y giá 7 triệu."),
                 ("C", "Còn mẫu ích giá bao nhiêu?"),
                 ("A", "Dạ là 6 triệu ạ."))
    raw = [t["raw_text"] for t in d["turns"]]
    attach_entities(d, products=PRODUCTS)
    assert d["entities"]["sku"] == "DEMO-X"
    assert d["entities"]["price_vnd"] == 6000000
    assert [t["raw_text"] for t in d["turns"]] == raw
    assert d["entity_relation_evidence"][-1]["sku"] == "DEMO-X"


def test_explicit_answer_model_overrides_question_and_competitor_is_separate():
    d = dialogue(("A", "Máy lọc Alpha X giá 6 triệu."),
                 ("C", "Mẫu ích giá bao nhiêu?"),
                 ("A", "Máy lọc Alpha Y giá 7 triệu ạ."),
                 ("C", "Bên kia giá 5 triệu."))
    attach_entities(d, products=PRODUCTS)
    assert d["entities"]["sku"] == "DEMO-Y"
    assert d["entities"]["price_vnd"] == 7000000
    assert d["entities"]["competitor_price_vnd"] == 5000000


def test_customer_questions_do_not_become_stock_or_free_exchange_claims():
    d = dialogue(("C", "Đổi size miễn phí không? Còn hàng không?"))
    attach_entities(d, products=PRODUCTS)
    assert "exchange_fee_vnd" not in d["entities"]
    assert "in_stock" not in d["entities"]


def test_agent_stock_and_free_exchange_statements_are_retained():
    d = dialogue(("A", "Đổi hàng lần đầu bên em miễn phí hoàn toàn ạ."),
                 ("A", "Dạ còn hàng ạ, anh cần hỏi thêm gì không?"))
    attach_entities(d, products=PRODUCTS)
    assert d["entities"]["exchange_fee_vnd"] == 0
    assert d["entities"]["in_stock"] is True


def test_date_year_requires_recording_metadata():
    d = dialogue(("A", "Khuyến mãi đến hết ngày 22 tháng 10."))
    attach_entities(d, products=PRODUCTS)
    assert "promo_expiry" not in d["entities"]
    attach_entities(d, call_date="2027-10-01", products=PRODUCTS)
    assert d["entities"]["promo_expiry"] == "2027-10-22"


def test_raw_money_is_available_when_itn_uses_mixed_digits_and_words():
    d = dialogue(("A", "Máy lọc Alpha X giá 6 triệu 450 nghìn."))
    d["turns"][0]["raw_text"] = "máy lọc alpha x giá sáu triệu bốn trăm năm mươi nghìn"
    attach_entities(d, products=PRODUCTS)
    assert d["entities"]["price_vnd"] == 6450000
    assert d["entity_relation_evidence"][-1]["source"] == "raw_text"
