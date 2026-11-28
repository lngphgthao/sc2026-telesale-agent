"""Online Zipformer recognition of mono 16 kHz float32 PCM chunks."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import os

import numpy as np

REPO = "hynt/Zipformer-30M-RNNT-Streaming-6000h"
REVISION = "c122fdc"
SUFFIX = "epoch-31-avg-11-chunk-32-left-128.fp16.onnx"
FILES = tuple(f"{part}-{SUFFIX}" for part in ("encoder", "decoder", "joiner")) + ("config.json",)
SAMPLE_RATE = 16000


@lru_cache(maxsize=2)
def load_recognizer(model_dir: str):
    import sherpa_onnx

    directory = Path(model_dir).resolve()
    method = os.getenv("ASR_DECODING_METHOD", "modified_beam_search")
    paths = int(os.getenv("ASR_MAX_ACTIVE_PATHS", "4"))
    if method not in {"greedy_search", "modified_beam_search"} or paths < 1:
        raise ValueError("Invalid streaming ASR decoding configuration")
    for name in FILES:
        if not (directory / name).is_file():
            raise FileNotFoundError(directory / name)
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=str(directory / "config.json"),
        encoder=str(directory / FILES[0]),
        decoder=str(directory / FILES[1]),
        joiner=str(directory / FILES[2]),
        num_threads=2, sample_rate=SAMPLE_RATE, feature_dim=80,
        decoding_method=method, max_active_paths=paths, provider="cpu",
    )


class StreamingSession:
    def __init__(self, model_dir: str):
        self.recognizer = load_recognizer(model_dir)
        self.stream = self.recognizer.create_stream()
        self.samples = 0

    def accept(self, data: bytes) -> str:
        if not data or len(data) % 4:
            raise ValueError("Expected nonempty float32 PCM frames")
        audio = np.frombuffer(data, dtype="<f4")
        if not np.isfinite(audio).all():
            raise ValueError("Invalid audio samples")
        self.samples += len(audio)
        self.stream.accept_waveform(SAMPLE_RATE, audio)
        self._decode()
        return self.text

    def finish(self) -> str:
        self.stream.input_finished()
        self._decode()
        return self.text

    def _decode(self) -> None:
        while self.recognizer.is_ready(self.stream):
            self.recognizer.decode_stream(self.stream)

    @property
    def text(self) -> str:
        result = self.recognizer.get_result(self.stream)
        return (result if isinstance(result, str) else result.text).strip().lower()
