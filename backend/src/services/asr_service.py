"""ASR local bằng Zipformer RNNT (sherpa-onnx, ``src.asr``); M1 bắt buộc chạy local."""

from __future__ import annotations

import os
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import List

MODEL_LABEL = "zipformer-30m-rnnt"


@dataclass
class Transcript:
    text: str
    segments: List[dict]
    duration_ms: int
    model: str


def transcribe(audio_path: str, language: str = "vi") -> Transcript:
    """Nhận dạng một file audio; ``language`` bị bỏ qua vì model chỉ hỗ trợ tiếng Việt."""
    model_dir = os.getenv("ASR_MODEL_DIR")
    if not model_dir:
        raise RuntimeError("ASR_MODEL_DIR is not set.")
    try:
        # Import trễ để API vẫn khởi động khi thiếu soundfile/sherpa-onnx.
        from src.asr.pipeline import transcribe_file

        # shortcut: transcribe_file nạp lại model mỗi request (~1 s); cache engine nếu p95 latency vượt ngưỡng.
        dialogue = transcribe_file(Path(audio_path), uuid.uuid4().hex, Path(model_dir))
    except (ImportError, FileNotFoundError, subprocess.CalledProcessError) as error:
        raise RuntimeError("Local ASR failed.") from error
    turns = dialogue.get("turns") or dialogue.get("speaker_segments") or []
    return Transcript(
        text=dialogue["text"].strip(),
        segments=[
            {
                "start_ms": int(turn["start"] * 1000),
                "end_ms": int(turn["end"] * 1000),
                "text": turn["text"],
            }
            for turn in turns
        ],
        duration_ms=int(dialogue["audio_duration_seconds"] * 1000),
        model=MODEL_LABEL,
    )
