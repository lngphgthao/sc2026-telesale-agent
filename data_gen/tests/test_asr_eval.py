"""Kiểm tra chuẩn hóa, tham chiếu và biến thể ASR."""

from __future__ import annotations

import json
from pathlib import Path

from data_gen.generation.gen_dialogue import make_asr_turns
from data_gen.tests.helpers import ROOT
from data_gen.transcripts.asr_eval import (
    cer as asr_cer,
    entity_scores,
    extract_entities,
    normalize_for_entities,
    wer as asr_wer,
)
from data_gen.transcripts.corpus import _asr_reference_dialogue


def test_team_asr_reference_uses_btc_dialogue_turn_shape_and_transcript_text() -> None:
    transcript = {
        "transcript_id": "T-2",
        "source_scenario_id": "SC-1",
        "region_accent": "bac",
        "ground_truth_facts": {"price_vnd": 4890000},
        "audio_noisy": False,
        "turns": [
            {"speaker": "customer", "text": "Giá 4.890.000đ ạ."},
            {"speaker": "agent", "text": "Dạ vâng."},
        ],
    }
    dialogue = _asr_reference_dialogue(transcript, Path("T-2.wav"))
    btc = json.loads((ROOT / "data/asr/ground_truth.json").read_text(encoding="utf-8"))
    assert set(dialogue) == set(btc["dialogues"][0])
    assert dialogue["turns"][0]["speaker"] == "C"
    assert dialogue["turns"][0]["entities"]["price_vnd"] == 4890000
    assert dialogue["full_text"] == "Giá 4.890.000đ ạ. Dạ vâng."


def test_asr_normalization_matches_spoken_and_numeric_price_forms() -> None:
    expected = {"price_vnd": 4890000}
    spoken = "bốn triệu tám trăm chín mươi"
    numeric = "4.890.000đ"
    assert normalize_for_entities(spoken, expected) == normalize_for_entities(
        numeric, expected
    )
    assert asr_wer(spoken, numeric, expected) == 0
    assert asr_cer(spoken, numeric, expected) == 0
    assert entity_scores(expected, spoken)["price_vnd"] is True
    assert extract_entities(spoken) == {}  # Không sao chép dự đoán từ bản tham chiếu.


def test_asr_text_variant_is_deterministic_and_aligned_with_clean_turns() -> None:
    clean = [
        "Xin chào, mình muốn hỏi.",
        "Mẫu này còn hàng không?",
        "Giá hiện tại thế nào?",
        "Mình sẽ cân nhắc.",
    ]
    asr = make_asr_turns(clean, seed=7, dry_run=True)
    assert len(asr) == len(clean)
    assert asr == make_asr_turns(clean, seed=7, dry_run=True)
    assert asr[0] == "xin chào mình muốn hỏi"
