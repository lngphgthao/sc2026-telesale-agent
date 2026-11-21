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
from .corrections.engine import correct_dialogue
from .corrections.qwen_client import enabled as qwen_enabled
from .entity_extraction import attach_entities
from .zipformer_engine import ZipFormerEngine


def transcribe_file(audio: Path, call_id: str, model_dir: Path,
                    recorded_at: str | None = None, *, num_threads: int = 4,
                    segmentation_method: str = "silence",
                    vad_model_path: Path | None = None,
                    diarization: bool = False,
                    single_speaker_customer: bool = False,
                    diarization_threshold: float = 0.65,
                    diarization_min_duration_on: float = 0.3,
                    diarization_min_duration_off: float = 0.5,
                    audio_stream_index: int | None = None,
                    decoding_method: str | None = None,
                    max_active_paths: int | None = None,
                    decode_padding_seconds: float | None = None) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", call_id):
        raise ValueError("call_id must be 1-128 ASCII letters, digits, _ or -")
    call_date = None
    if recorded_at is not None:
        capture = datetime.fromisoformat(recorded_at)
        if capture.utcoffset() is None:
            raise ValueError("recorded_at must include a timezone offset")
        call_date = capture.date().isoformat()
    with tempfile.TemporaryDirectory(prefix="asr-") as work:
        processed = preprocess_audio(audio, Path(work) / "audio.wav",
                                     audio_stream_index=audio_stream_index)
        duration = sf.info(str(processed)).duration
        engine = ZipFormerEngine(model_dir, num_threads,
                                segmentation_method=segmentation_method,
                                vad_model_path=vad_model_path,
                                enable_diarization=diarization,
                                single_speaker_customer=single_speaker_customer,
                                diarization_threshold=diarization_threshold,
                                diarization_min_duration_on=diarization_min_duration_on,
                                diarization_min_duration_off=diarization_min_duration_off,
                                decoding_method=decoding_method, max_active_paths=max_active_paths,
                                decode_padding_seconds=decode_padding_seconds)
        engine.load_model()
        started = time.perf_counter()
        segments = engine.transcribe(processed)
        elapsed = time.perf_counter() - started
    dialogue = finalize_segments(segments, call_id, duration, elapsed, recorded_at,
                                 segmentation_method=segmentation_method,
                                 preserve_unknown_turns=diarization)
    dialogue["diarization_method"] = getattr(engine, "diarization_method", "none")
    if engine.diarization_method == "reverb_eres2net_vad_clean":
        dialogue["diarization_spans"] = engine.diarization_spans
    dialogue["processing_phases_seconds"] = {
        key: round(value, 4) for key, value in getattr(engine, "processing_phases", {}).items()
    }
    dialogue["asr_decoding"] = {
        "method": engine.decoding_method, "max_active_paths": engine.max_active_paths,
        "padding_seconds": engine.decode_padding_seconds,
    }
    return dialogue


def finalize_segments(segments: list[dict], call_id: str, duration: float,
                      elapsed: float, recorded_at: str | None = None, *,
                      segmentation_method: str = "silence",
                      preserve_unknown_turns: bool = False) -> dict:
    """Shared final ASR processing for file and microphone input."""
    call_date = datetime.fromisoformat(recorded_at).date().isoformat() if recorded_at else None
    dialogue = build_dialogue_turns(segments, transcript_id=call_id)
    if recorded_at is not None:
        dialogue.update(recorded_at=recorded_at, call_date=call_date)
    if qwen_enabled() and dialogue["turns"]:
        from .catalog import get_products

        products = get_products()
        correct_dialogue(dialogue, products)
        attach_entities(dialogue, call_date, products=products)
    else:
        attach_entities(dialogue, call_date)
    attach_callbacks(dialogue, call_date)
    dialogue.update(audio_duration_seconds=round(duration, 3),
                    asr_time_seconds=round(elapsed, 3), segmentation_method=segmentation_method)
    if not preserve_unknown_turns and any(turn["speaker"] not in ("A", "C") for turn in dialogue["turns"]):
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
