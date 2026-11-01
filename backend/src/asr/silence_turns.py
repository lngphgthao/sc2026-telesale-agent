"""Split a mono recording at sustained pauses; pauses are not speaker proof."""

import numpy as np


def split_on_silence(audio: np.ndarray, sample_rate: int) -> list[dict]:
    """Return speech spans in seconds, preserving the original audio timeline."""
    if audio.ndim != 1 or sample_rate <= 0:
        raise ValueError("Cần audio mono và sample rate hợp lệ")
    frame = max(1, round(sample_rate * 0.02))
    usable = len(audio) // frame * frame
    if not usable:
        return []
    rms = np.sqrt(np.mean(audio[:usable].reshape(-1, frame).astype(np.float32) ** 2, axis=1))
    threshold = max(0.004, float(np.max(rms)) * 0.04)
    active = np.flatnonzero(rms >= threshold)
    if not len(active):
        return []
    groups = np.split(active, np.flatnonzero(np.diff(active) > 15) + 1)
    spans = []
    for group in groups:
        start = max(0, int(group[0] * frame - 0.08 * sample_rate))
        end = min(len(audio), int((group[-1] + 1) * frame + 0.08 * sample_rate))
        if end - start >= 0.2 * sample_rate:
            spans.append({"start": round(start / sample_rate, 2), "end": round(end / sample_rate, 2)})
    return spans
