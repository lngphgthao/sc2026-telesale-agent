import base64
import hashlib
import hmac
import time

import numpy as np

from src.api.routers.transcriptions import _valid_stream_ticket
from src.asr.streaming import recognizer


def test_streaming_session_decodes_chunks_and_flushes(monkeypatch):
    class Stream:
        def accept_waveform(self, sample_rate, audio):
            assert sample_rate == 16000
            assert len(audio) == 1600

        def input_finished(self):
            self.finished = True

    class Model:
        def create_stream(self):
            return Stream()

        def is_ready(self, stream):
            return False

        def get_result(self, stream):
            return "xin chào"

    monkeypatch.setattr(recognizer, "load_recognizer", lambda _path: Model())
    session = recognizer.StreamingSession("unused")
    assert session.accept(np.zeros(1600, dtype="<f4").tobytes()) == "xin chào"
    assert session.samples == 1600
    assert session.finish() == "xin chào"


def test_stream_ticket_expires_and_checks_signature(monkeypatch):
    monkeypatch.setenv("BACKEND_INTERNAL_TOKEN", "test-secret")
    expiry = int(time.time()) + 40
    payload = base64.urlsafe_b64encode(f"{expiry}:nonce".encode()).decode().rstrip("=")
    signature = hmac.new(b"test-secret", payload.encode(), hashlib.sha256).hexdigest()
    assert _valid_stream_ticket(f"{payload}.{signature}")
    assert not _valid_stream_ticket(f"{payload}.wrong")
    old = base64.urlsafe_b64encode(f"{expiry - 120}:nonce".encode()).decode().rstrip("=")
    old_sig = hmac.new(b"test-secret", old.encode(), hashlib.sha256).hexdigest()
    assert not _valid_stream_ticket(f"{old}.{old_sig}")


def test_streaming_loads_beam_four_and_keeps_stateful_online_model(monkeypatch, tmp_path):
    import sherpa_onnx
    for name in recognizer.FILES:
        (tmp_path / name).write_bytes(b"model")
    options = {}

    def create(**kwargs):
        options.update(kwargs)
        return object()

    monkeypatch.setattr(sherpa_onnx.OnlineRecognizer, "from_transducer", create)
    monkeypatch.delenv("ASR_DECODING_METHOD", raising=False)
    monkeypatch.delenv("ASR_MAX_ACTIVE_PATHS", raising=False)
    recognizer.load_recognizer.cache_clear()
    try:
        model = recognizer.load_recognizer(str(tmp_path))
        assert recognizer.load_recognizer(str(tmp_path)) is model
        assert options["decoding_method"] == "modified_beam_search"
        assert options["max_active_paths"] == 4
    finally:
        recognizer.load_recognizer.cache_clear()
