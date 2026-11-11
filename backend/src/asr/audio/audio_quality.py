"""Signal diagnostics for ASR input; does not modify samples."""

from __future__ import annotations

import numpy as np


def measure_audio_quality(audio: np.ndarray, sample_rate: int) -> dict[str, float]:
    if audio.ndim != 1 or sample_rate <= 0:
        raise ValueError("Expected mono audio and a positive sample rate")
    if len(audio) == 0:
        return {"peak": 0.0, "rms": 0.0, "near_clipped_fraction": 0.0,
                "quiet_frame_fraction": 1.0}
    signal = audio.astype(np.float64, copy=False)
    if not np.isfinite(signal).all():
        raise ValueError("Audio contains non-finite samples")
    frame = max(1, round(sample_rate * 0.02))
    frame_rms = [np.sqrt(np.mean(signal[start:start + frame] ** 2))
                 for start in range(0, len(signal), frame)]
    return {
        "peak": round(float(np.max(np.abs(signal))), 4),
        "rms": round(float(np.sqrt(np.mean(signal ** 2))), 4),
        "near_clipped_fraction": round(float(np.mean(np.abs(signal) >= 0.98)), 4),
        "quiet_frame_fraction": round(float(np.mean(np.asarray(frame_rms) < 0.004)), 4),
    }
