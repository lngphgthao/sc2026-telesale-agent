"""Audio to hypothesis; deliberately does not read adjacent metadata files."""
from datetime import datetime
import json
from pathlib import Path
import re
import tempfile
import time

import soundfile as sf

from .audio_preprocess import preprocess_audio
from .build_turns import build_dialogue_turns
from .callback_time import attach_callbacks
from .entity_extraction import attach_entities
from .zipformer_engine import ZipFormerEngine


def transcribe_file(audio: Path, call_id: str, model_dir: Path,
                    recorded_at: str | None = None, *, num_threads: int = 4) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", call_id):
        raise ValueError("call_id must be 1-128 ASCII letters, digits, _ or -")
    call_date = None
    if recorded_at is not None:
        capture = datetime.fromisoformat(recorded_at)
        if capture.utcoffset() is None:
            raise ValueError("recorded_at must include a timezone offset")
        call_date = capture.date().isoformat()
    with tempfile.TemporaryDirectory(prefix="asr-") as work:
        processed = preprocess_audio(audio, Path(work) / "audio.wav")
        duration = sf.info(str(processed)).duration
        engine = ZipFormerEngine(model_dir, num_threads)
        engine.load_model()
        started = time.perf_counter()
        segments = engine.transcribe(processed)
        elapsed = time.perf_counter() - started
    dialogue = build_dialogue_turns(segments, transcript_id=call_id)
    if recorded_at is not None:
        dialogue.update(recorded_at=recorded_at, call_date=call_date)
    attach_entities(dialogue, call_date)
    attach_callbacks(dialogue, call_date)
    dialogue.update(audio_duration_seconds=round(duration, 3),
                    asr_time_seconds=round(elapsed, 3), segmentation_method="silence")
    if any(turn["speaker"] not in ("A", "C") for turn in dialogue["turns"]):
        dialogue["speaker_segments"] = dialogue.pop("turns")
    return dialogue


def write_hypothesis(dialogue: dict, output_dir: Path) -> tuple[Path, Path]:
    """Write a single-call object and an ID-keyed aggregate; refuse replacement.

    Use one writer per output directory. Existing calls require a new output directory.
    """
    call_id = dialogue["transcript_id"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", call_id):
        raise ValueError("Invalid call ID")
    output_dir = Path(output_dir)
    single = output_dir / "calls" / f"{call_id}.json"
    aggregate = output_dir / "hypotheses.json"
    calls = json.loads(aggregate.read_text(encoding="utf-8")) if aggregate.exists() else {}
    if not isinstance(calls, dict):
        raise ValueError("Aggregate JSON must be an object keyed by call ID")
    if call_id in calls or single.exists():
        raise FileExistsError(f"Call already exported: {call_id}")
    single.parent.mkdir(parents=True, exist_ok=True)
    with single.open("x", encoding="utf-8") as handle:
        json.dump(dialogue, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    calls[call_id] = dialogue
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output_dir,
                                     suffix=".tmp", delete=False) as handle:
        temp = Path(handle.name)
        json.dump(calls, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temp.replace(aggregate)
    return single, aggregate
