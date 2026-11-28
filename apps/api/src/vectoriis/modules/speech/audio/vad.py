"""Optional Silero speech segmentation over mono 16 kHz PCM."""

from __future__ import annotations

from vectoriis.paths import REPO_ROOT
from pathlib import Path
from contextlib import contextmanager
from contextvars import ContextVar

import numpy as np

SAMPLE_RATE = 16000
WINDOW_SIZE = 512
PADDING_SECONDS = 0.16
DEFAULT_VAD = REPO_ROOT / ".models" / "silero-vad" / "silero_vad.onnx"
_BATCH_DETECTORS = ContextVar('asr_batch_vad_detectors', default=None)


@contextmanager
def reuse_silero_detectors():
    """Reuse weights in a sequential batch, resetting speech state per file.

    Outside this scoped batch the existing per-file behavior is unchanged.
    """
    token = _BATCH_DETECTORS.set({})
    try:
        yield
    finally:
        _BATCH_DETECTORS.reset(token)


def split_with_silero(audio: np.ndarray, sample_rate: int, model_path: Path, *,
                      padding_seconds: float = PADDING_SECONDS) -> list[dict]:
    if sample_rate != SAMPLE_RATE or audio.ndim != 1:
        raise ValueError("Silero VAD requires mono 16 kHz audio")
    if not np.isfinite(padding_seconds) or not 0 <= padding_seconds <= 0.5:
        raise ValueError("Invalid VAD padding")
    path = Path(model_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    import sherpa_onnx

    config = sherpa_onnx.VadModelConfig()
    config.silero_vad.model = str(path)
    config.silero_vad.window_size = WINDOW_SIZE
    config.silero_vad.threshold = 0.25
    config.silero_vad.min_silence_duration = 0.35
    config.silero_vad.min_speech_duration = 0.2
    config.silero_vad.max_speech_duration = 30
    config.sample_rate = SAMPLE_RATE
    pool = _BATCH_DETECTORS.get()
    detector = pool.get(str(path)) if pool is not None else None
    if detector is None:
        detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=35)
        if pool is not None:
            pool[str(path)] = detector
    else:
        detector.reset()
    raw_spans = []

    def collect() -> None:
        while not detector.empty():
            segment = detector.front
            start = max(0, int(segment.start) - round(padding_seconds * SAMPLE_RATE))
            end = min(len(audio), int(segment.start) + len(segment.samples)
                      + round(padding_seconds * SAMPLE_RATE))
            if end > start:
                raw_spans.append((start, end))
            detector.pop()

    for offset in range(0, len(audio), WINDOW_SIZE):
        chunk = audio[offset:offset + WINDOW_SIZE]
        if len(chunk) < WINDOW_SIZE:
            chunk = np.pad(chunk, (0, WINDOW_SIZE - len(chunk)))
        detector.accept_waveform(np.asarray(chunk, dtype=np.float32))
        collect()
    detector.flush()
    collect()
    merged = []
    for start, end in raw_spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return [{"start": start / SAMPLE_RATE, "end": end / SAMPLE_RATE}
            for start, end in merged]
