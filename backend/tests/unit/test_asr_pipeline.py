import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from src.asr.pipeline import transcribe_file, write_hypothesis
from src.asr.role_inference import _assign_pause_roles
from src.asr.audio_preprocess import preprocess_audio


@pytest.fixture(autouse=True)
def offline_catalog(monkeypatch):
    monkeypatch.setenv("ASR_QWEN_ENABLED", "false")
    monkeypatch.setattr("src.asr.entity_extraction.get_products", lambda: ())


def test_role_without_evidence_stays_unknown():
    segments = [{"text": "ừ được rồi", "start": 0, "end": 1}]
    _assign_pause_roles(segments)
    assert segments[0]["speaker"] is None
    assert segments[0]["role_source"] == "unknown"


@pytest.mark.parametrize("recorded_at, expected", [
    (None, None), ("2026-11-01T23:30:00-05:00", "2026-11-02"),
])
def test_pipeline_ignores_tts_sidecar_and_anchors_callback(tmp_path, recorded_at, expected):
    audio = tmp_path / "new.wav"
    sf.write(audio, np.zeros(16000), 16000)
    audio.with_suffix(".json").write_text(json.dumps({
        "speaker_turns": [{"speaker": "A", "start": 0, "end": 1}],
        "recorded_at": "1999-01-01T00:00:00+07:00",
    }))
    segments = [{"start": 0, "end": 1, "text": "hẹn gọi lại ngày mai lúc ba giờ chiều",
                 "speaker": None, "role_source": "unknown", "confidence": 0.8}]
    with patch("src.asr.pipeline.ZipFormerEngine") as engine:
        engine.return_value.transcribe.return_value = segments
        engine.return_value.diarization_method = "none"
        engine.return_value.decoding_method = "modified_beam_search"
        engine.return_value.max_active_paths = 4
        engine.return_value.decode_padding_seconds = 0.16
        result = transcribe_file(audio, "new", Path("unused"), recorded_at)
    assert "turns" not in result
    assert result["speaker_segments"][0]["speaker"] is None
    assert result["callback"]["date"] == expected
    assert result["callback"]["time"] == "15:00"
    assert result["raw_text"] == segments[0]["text"]
    if recorded_at is None:
        assert "call_date" not in result
        assert result["callback"]["status"] == "unresolved"
    single, aggregate = write_hypothesis(result, tmp_path / "out")
    assert aggregate.name == "hypotheses.json"
    assert json.loads(single.read_text(encoding="utf-8")) == result
    assert json.loads(aggregate.read_text(encoding="utf-8")) == {"new": result}
    with pytest.raises(FileExistsError):
        write_hypothesis(result, tmp_path / "out")

    next_call = {**result, "transcript_id": "next"}
    write_hypothesis(next_call, tmp_path / "out")
    assert json.loads(aggregate.read_text(encoding="utf-8")) == {"new": result, "next": next_call}


def test_timestamp_validation_and_audio_conversion(tmp_path):
    audio = tmp_path / "stereo.wav"
    sf.write(audio, np.zeros((48000, 2)), 48000)
    with pytest.raises(ValueError, match="timezone"):
        transcribe_file(audio, "test", tmp_path, "2026-11-01T12:00:00")
    converted = preprocess_audio(audio, tmp_path / "mono.wav")
    info = sf.info(converted)
    assert (info.samplerate, info.channels, info.subtype) == (16000, 1, "PCM_16")
    with pytest.raises(ValueError):
        preprocess_audio(audio, audio)


def test_entity_primitives():
    from src.asr.entity_extraction import extract_turn_entities
    entities, _ = extract_turn_entities(
        "giá ưu đãi một triệu năm trăm nghìn đồng số điện thoại không chín một hai ba bốn năm sáu bảy tám"
    )
    assert entities["price_vnd"] == 1500000
    assert entities["phone"] == "0912345678"


def test_conflicting_phone_and_order_id_keep_the_latest_scalar_value():
    from src.asr.entity_extraction import attach_entities

    turns = [{"idx": index, "speaker": "C", "text": text, "raw_text": text} for index, text in enumerate((
        "mã đơn OD598120, số điện thoại 0901234567",
        "à nhầm mã đơn OD612044, gọi số 0912345678",
    ), 1)]
    dialogue = {"turns": turns}
    attach_entities(dialogue, products=())
    assert dialogue["entities"]["phone"] == "0912345678"
    assert dialogue["entities"]["order_id"] == "OD612044"
