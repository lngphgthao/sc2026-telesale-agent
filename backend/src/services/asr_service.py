"""ASR local bằng faster-whisper (M1 bắt buộc chạy local), nạp model một lần."""

from __future__ import annotations

import os
from dataclasses import dataclass
from threading import Lock
from typing import Any, List, Optional

_model: Optional[Any] = None
_model_lock = Lock()


@dataclass
class Transcript:
    text: str
    segments: List[dict]
    duration_ms: int
    model: str


def model_name() -> str:
    return os.getenv("ASR_MODEL", "small")


def _get_model() -> Any:
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                try:
                    from faster_whisper import WhisperModel
                except ImportError as error:
                    raise RuntimeError("faster-whisper is not installed.") from error
                # ASR_MODEL là tên model (small, large-v3, ...) hoặc thư mục model local.
                _model = WhisperModel(
                    model_name(),
                    device=os.getenv("ASR_DEVICE", "cpu"),
                    compute_type=os.getenv("ASR_COMPUTE_TYPE", "int8"),
                )
    return _model


def transcribe(audio_path: str, language: str = "vi") -> Transcript:
    """Nhận dạng một file audio; cùng tham số với ``data_gen/transcripts/asr_eval.py``."""
    segments, info = _get_model().transcribe(audio_path, language=language, vad_filter=True)
    items = [
        {
            "start_ms": int(segment.start * 1000),
            "end_ms": int(segment.end * 1000),
            "text": segment.text.strip(),
        }
        for segment in segments
    ]
    label = os.path.basename(model_name().rstrip("/\\"))
    return Transcript(
        text=" ".join(item["text"] for item in items if item["text"]).strip(),
        segments=items,
        duration_ms=int(float(getattr(info, "duration", 0) or 0) * 1000),
        model=f"faster-whisper-{label}",
    )
