import pytest

from src.services import asr_service


def _dialogue(key):
    return {
        "transcript_id": "x",
        "text": " em muốn mua size 42 ",
        "audio_duration_seconds": 2.5,
        key: [{"start": 0.25, "end": 1.5, "text": "em muốn mua size 42", "speaker": None}],
    }


@pytest.mark.parametrize("key", ["turns", "speaker_segments"])
def test_transcribe_maps_dialogue_to_transcript(monkeypatch, tmp_path, key):
    seen = {}

    def fake_transcribe_file(audio, call_id, model_dir, **options):
        seen.update(audio=audio, model_dir=model_dir)
        assert options["diarization"] is False
        return _dialogue(key)

    monkeypatch.setenv("ASR_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr("src.asr.pipeline.transcribe_file", fake_transcribe_file)

    transcript = asr_service.transcribe(str(tmp_path / "a.wav"))

    assert transcript == asr_service.Transcript(
        text="em muốn mua size 42",
        segments=[{"start_ms": 250, "end_ms": 1500, "text": "em muốn mua size 42",
                   "speaker": "C", "role_source": "declared_customer_upload"}],
        duration_ms=2500,
        model="zipformer-30m-rnnt",
    )
    assert seen["model_dir"] == tmp_path


def test_transcribe_requires_model_dir(monkeypatch):
    monkeypatch.delenv("ASR_MODEL_DIR", raising=False)
    with pytest.raises(RuntimeError, match="ASR_MODEL_DIR"):
        asr_service.transcribe("a.wav")


def test_transcribe_wraps_missing_weights(monkeypatch, tmp_path):
    def missing(*_args, **_kwargs):
        raise FileNotFoundError(tmp_path / "encoder.onnx")

    monkeypatch.setenv("ASR_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr("src.asr.pipeline.transcribe_file", missing)
    with pytest.raises(RuntimeError, match="Local ASR failed"):
        asr_service.transcribe("a.wav")
