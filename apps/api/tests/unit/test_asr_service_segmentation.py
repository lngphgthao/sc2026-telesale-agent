"""The upload endpoint must pass the configured segmentation to transcribe_file."""
from pathlib import Path

import pytest

from vectoriis.modules.speech import pipeline, service


def _fake(captured):
    def run(audio, call_id, model_dir, **options):
        captured.update(options)
        return {"text": " xin chào ", "turns": [], "audio_duration_seconds": 1.0}
    return run


def test_silence_mode_is_explicit(monkeypatch):
    captured = {}
    monkeypatch.setenv("ASR_MODEL_DIR", "m")
    monkeypatch.setenv("ASR_SEGMENTATION_METHOD", "silence")
    monkeypatch.setattr(pipeline, "transcribe_file", _fake(captured))
    service.transcribe("a.wav")
    assert captured["segmentation_method"] == "silence"
    assert "vad_model_path" not in captured


def test_silero_mode_passes_vad_path(monkeypatch):
    captured = {}
    monkeypatch.setenv("ASR_MODEL_DIR", "m")
    monkeypatch.setenv("ASR_SEGMENTATION_METHOD", "silero")
    monkeypatch.setenv("ASR_VAD_MODEL_PATH", "v.onnx")
    monkeypatch.setattr(pipeline, "transcribe_file", _fake(captured))
    service.transcribe("a.wav")
    assert captured["segmentation_method"] == "silero"
    assert captured["vad_model_path"] == Path("v.onnx")


def test_configuration_value_error_becomes_runtime_error(monkeypatch):
    def boom(*args, **kwargs):
        raise ValueError("vad_model_path is required for Silero VAD")
    monkeypatch.setenv("ASR_MODEL_DIR", "m")
    monkeypatch.setenv("ASR_SEGMENTATION_METHOD", "silence")
    monkeypatch.setattr(pipeline, "transcribe_file", boom)
    with pytest.raises(RuntimeError):
        service.transcribe("a.wav")
