"""ASR local bằng Zipformer RNNT (sherpa-onnx, ``vectoriis.modules.speech``); M1 bắt buộc chạy local."""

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
    diarization_method: str = "none"


def transcribe(audio_path: str, language: str = "vi") -> Transcript:
    """Nhận dạng một file audio; ``language`` bị bỏ qua vì model chỉ hỗ trợ tiếng Việt."""
    model_dir = os.getenv("ASR_MODEL_DIR")
    if not model_dir:
        raise RuntimeError("ASR_MODEL_DIR is not set.")
    try:
        # Import trễ để API vẫn khởi động khi thiếu soundfile/sherpa-onnx.
        from vectoriis.modules.speech.pipeline import transcribe_file

        # shortcut: transcribe_file nạp lại model mỗi request (~1 s); cache engine nếu p95 latency vượt ngưỡng.
        segmentation = os.getenv("ASR_SEGMENTATION_METHOD", "silence").strip().lower()
        # transcribe_file defaults to Silero, which needs a VAD model: say "silence" explicitly.
        options = {"segmentation_method": "silence"}
        if segmentation == "silero":
            vad_path = os.getenv("ASR_VAD_MODEL_PATH", "").strip()
            if not vad_path:
                raise RuntimeError("ASR_VAD_MODEL_PATH is required for Silero VAD.")
            options = {"segmentation_method": "silero", "vad_model_path": Path(vad_path)}
        elif segmentation != "silence":
            raise RuntimeError("Invalid ASR_SEGMENTATION_METHOD.")
        # UI uploads are customer-only input; never run offline diarization here.
        options["diarization"] = False
        dialogue = transcribe_file(Path(audio_path), uuid.uuid4().hex, Path(model_dir), **options)
    except (ImportError, FileNotFoundError, ValueError, subprocess.CalledProcessError) as error:
        raise RuntimeError("Local ASR failed.") from error
    turns = dialogue.get("turns") or dialogue.get("speaker_segments") or []
    return Transcript(
        text=dialogue["text"].strip(),
        segments=[
            {
                "start_ms": int(turn["start"] * 1000),
                "end_ms": int(turn["end"] * 1000),
                "text": turn["text"],
                "speaker": "C",
                "role_source": "declared_customer_upload",
            }
            for turn in turns
        ],
        duration_ms=int(dialogue["audio_duration_seconds"] * 1000),
        model=MODEL_LABEL,
        diarization_method=dialogue.get("diarization_method", "none"),
    )
