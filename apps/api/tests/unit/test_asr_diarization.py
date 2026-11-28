"""Diarization keeps voice identity separate from uncertain agent/customer roles."""
from __future__ import annotations

import numpy as np
import pytest
import soundfile as sf

from vectoriis.modules.speech.audio import diarization
from vectoriis.modules.speech.audio.zipformer_engine import ZipFormerEngine
from vectoriis.modules.speech.build_turns import build_dialogue_turns
from vectoriis.modules.speech.pipeline import finalize_segments
from vectoriis.api.schemas import TranscriptionResponse
from vectoriis.modules.speech import service as asr_service


@pytest.fixture(autouse=True)
def local_catalog(monkeypatch):
    """Voice/turn unit tests must not require a live product database."""
    monkeypatch.setattr("vectoriis.modules.speech.catalog.get_products", lambda: ())


def test_role_mapping_uses_voice_clusters_and_clear_text_anchors():
    segments = [
        {"speaker_id": 7, "text": "dạ em chào anh, em có thể giúp gì ạ"},
        {"speaker_id": 3, "text": "anh muốn hỏi về máy lọc không khí"},
        {"speaker_id": 7, "text": "dạ mẫu này còn hàng ạ"},
        {"speaker_id": 3, "text": "ừ để tôi xem thêm"},
    ]
    diarization.assign_roles(segments)
    assert [s["speaker"] for s in segments] == ["A", "C", "A", "C"]
    assert all(s["role_source"] == "voice_cluster_anchored" for s in segments)
    dialogue = build_dialogue_turns(segments, "voice-test")
    assert [s["speaker_id"] for s in dialogue["turns"]] == [7, 3, 7, 3]


def test_diarization_is_explicitly_opted_in(tmp_path):
    assert not ZipFormerEngine(tmp_path).diarization_enabled
    assert ZipFormerEngine(tmp_path, enable_diarization=True).diarization_enabled


def test_role_mapping_preserves_unknown_on_conflict_or_no_anchor():
    segments = [
        {"speaker_id": 1, "text": "em chào anh"},
        {"speaker_id": 1, "text": "anh muốn hỏi giá"},
        {"speaker_id": 2, "text": "ừ được rồi"},
    ]
    diarization.assign_roles(segments)
    assert [s["speaker"] for s in segments] == [None, None, None]
    assert all(s["role_source"] == "unknown" for s in segments)


def test_undeclared_single_voice_remains_unknown_and_evaluable(monkeypatch):
    monkeypatch.setenv("ASR_QWEN_ENABLED", "false")
    monkeypatch.setattr("vectoriis.modules.speech.pipeline.attach_entities", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("vectoriis.modules.speech.pipeline.attach_callbacks", lambda *_args, **_kwargs: None)
    segments = [{"speaker_id": 0, "text": "ừ được rồi", "start": 0.0,
                 "end": 1.0, "confidence": 0.8}]
    diarization.assign_roles(segments)
    assert segments[0]["speaker"] is None
    dialogue = finalize_segments(segments, "one-voice", 1.0, 0.1,
                                 preserve_unknown_turns=True)
    assert dialogue["turns"][0]["speaker"] is None
    assert dialogue["turns"][0]["speaker_id"] == 0


@pytest.mark.parametrize("num_speakers", [1, 2])
def test_diarizer_validates_models_and_uses_clean_recipe(monkeypatch, tmp_path, num_speakers):
    segmentation, embedding, vad = [tmp_path / name for name in ("seg.onnx", "emb.onnx", "vad.onnx")]
    for path in (segmentation, embedding, vad):
        path.write_bytes(b"model")
    monkeypatch.setattr(diarization, "model_paths", lambda: (segmentation, embedding))

    def separate(audio, seg, emb, vad_path, count, threads, timings):
        assert (seg, emb, vad_path, count, threads) == (segmentation, embedding, vad, num_speakers, 4)
        timings["embedding"] = 0.01
        return [{"start": 0.0, "end": 0.6, "speaker_id": 0}]

    monkeypatch.setattr("vectoriis.modules.speech.audio.diarization.separate", separate)
    timings = {}
    assert diarization.diarize(np.zeros(16000, dtype="float32"), num_speakers=num_speakers,
                              vad_model_path=vad, timings=timings)[0]["speaker_id"] == 0
    assert timings["embedding"] == 0.01
    with pytest.raises(ValueError, match="16 kHz"):
        diarization.diarize(np.zeros(16000), 44100)
    with pytest.raises(ValueError, match="one or two"):
        diarization.diarize(np.zeros(16000), num_speakers=3)


def test_zipformer_decodes_each_diarized_span_and_preserves_voice_id(monkeypatch, tmp_path):
    audio = tmp_path / "call.wav"
    waveform = np.zeros(32000, dtype="float32")
    waveform[1600:11200] = 0.2
    waveform[17600:27200] = 0.2
    sf.write(audio, waveform, 16000)
    def separate_call(_audio, _sr, **options):
        assert options["num_speakers"] == 2
        return [{"start": 0.0, "end": 0.8, "speaker_id": 2},
                {"start": 1.0, "end": 1.8, "speaker_id": 1}]
    monkeypatch.setattr("vectoriis.modules.speech.audio.zipformer_engine.diarize", separate_call)
    monkeypatch.setattr("vectoriis.modules.speech.audio.zipformer_engine.assign_roles", diarization.assign_roles)

    class Recognizer:
        def __init__(self):
            self.count = 0

        def create_stream(self):
            return type("Stream", (), {"accept_waveform": lambda self, sr, samples: None,
                                       "result": None})()

        def decode_stream(self, stream):
            self.count += 1
            stream.result = type("Result", (), {"text": (
                "dạ em chào anh" if self.count == 1 else "anh muốn hỏi giá"),
                "ys_log_probs": []})()

    engine = ZipFormerEngine(tmp_path, enable_diarization=True)
    engine.recognizer = Recognizer()
    results = engine.transcribe(audio)
    assert [r["speaker_id"] for r in results] == [2, 1]
    assert [r["speaker"] for r in results] == ["A", "C"]
    assert [r["start"] for r in results] == pytest.approx([0.0, 1.0], abs=0.03)


def test_single_voice_cluster_keeps_voice_id_and_declared_customer_role(monkeypatch, tmp_path):
    audio = tmp_path / "call.wav"
    waveform = np.zeros(32000, dtype="float32")
    waveform[1600:11200] = 0.2
    waveform[17600:27200] = 0.2
    sf.write(audio, waveform, 16000)
    def separate_customer(_audio, _sr, **options):
        assert options["num_speakers"] == 1
        return [{"start": 0.0, "end": 2.0, "speaker_id": 0}]
    monkeypatch.setattr("vectoriis.modules.speech.audio.zipformer_engine.diarize", separate_customer)

    class Recognizer:
        def create_stream(self):
            return type("Stream", (), {"accept_waveform": lambda self, sr, samples: None,
                                       "result": None})()

        def decode_stream(self, stream):
            stream.result = type("Result", (), {"text": "xin chào", "ys_log_probs": []})()

    engine = ZipFormerEngine(tmp_path, enable_diarization=True,
                             single_speaker_customer=True)
    engine.recognizer = Recognizer()
    turns = engine.transcribe(audio)
    assert engine.diarization_method == "reverb_eres2net_speech_regions"
    assert len(turns) == 1
    assert len(turns[0]["asr_segments"]) == 1
    assert all(turn["speaker_id"] == 0 for turn in turns)
    assert all(turn["speaker"] == "C" for turn in turns)
    assert all(turn["role_source"] == "declared_customer_only" for turn in turns)


def test_adjacent_voice_parts_form_one_turn_but_preserve_speech_boundaries():
    parts = [
        {"start": 0.0, "end": 0.6, "speaker_id": 0, "speaker": "C",
         "role_source": "voice_cluster_anchored", "text": "cho tôi hỏi", "confidence": 0.8,
         "utterance_index": 0},
        {"start": 0.75, "end": 1.4, "speaker_id": 0, "speaker": "C",
         "role_source": "voice_cluster_anchored", "text": "giá sản phẩm", "confidence": 0.9,
         "utterance_index": 1},
        {"start": 1.45, "end": 2.0, "speaker_id": 1, "speaker": "A",
         "role_source": "voice_cluster_anchored", "text": "dạ có ạ", "confidence": 0.8,
         "utterance_index": 2},
        {"start": 2.1, "end": 2.5, "speaker_id": 0, "speaker": "C",
         "role_source": "voice_cluster_anchored", "text": "cảm ơn", "confidence": 0.8,
         "utterance_index": 3},
    ]
    merged = diarization.merge_adjacent_voice_segments(parts)
    assert [part["speaker_id"] for part in merged] == [0, 1, 0]
    assert merged[0]["text"] == "cho tôi hỏi giá sản phẩm"
    assert [(part["start"], part["end"]) for part in merged[0]["asr_segments"]] == [
        (0.0, 0.6), (0.75, 1.4)]
    assert [turn["idx"] for turn in build_dialogue_turns(merged, "sample")["turns"]] == [1, 2, 3]


def test_voice_merge_does_not_bridge_unrecognized_or_long_or_overlapping_audio():
    base = {"speaker_id": 0, "speaker": None, "role_source": "unknown",
            "text": "xin chào", "confidence": 0.8}
    parts = [
        {**base, "start": 0.0, "end": 0.5, "utterance_index": 0},
        {**base, "start": 0.6, "end": 1.0, "utterance_index": 2},
        {**base, "start": 1.5, "end": 1.8, "utterance_index": 3},
        {**base, "start": 1.7, "end": 2.1, "utterance_index": 4},
    ]
    assert len(diarization.merge_adjacent_voice_segments(parts)) == 4


def test_file_api_declares_customer_without_diarization(monkeypatch, tmp_path):
    monkeypatch.setenv("ASR_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("ASR_SEGMENTATION_METHOD", "silence")
    seen = {}

    def fake_transcribe(*_args, **kwargs):
        seen.update(kwargs)
        return {
        "text": "anh muốn hỏi giá", "audio_duration_seconds": 2,
        "diarization_method": "none",
        "speaker_segments": [{"start": 0.2, "end": 1.5, "text": "anh muốn hỏi giá",
                              "speaker": None, "role_source": "unknown"}],
        }

    monkeypatch.setattr("vectoriis.modules.speech.pipeline.transcribe_file", fake_transcribe)
    transcript = asr_service.transcribe(str(tmp_path / "call.wav"))
    assert seen["diarization"] is False
    assert transcript.diarization_method == "none"
    assert transcript.segments[0]["speaker"] == "C"
    response = TranscriptionResponse.model_validate({
        "transcription_id": "test", "text": transcript.text,
        "segments": transcript.segments, "duration_ms": transcript.duration_ms,
        "model": transcript.model, "processing_ms": 5,
        "diarization_method": transcript.diarization_method,
    })
    assert response.segments[0].speaker == "C"
    assert response.segments[0].role_source == "declared_customer_upload"
