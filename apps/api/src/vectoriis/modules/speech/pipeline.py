"""Audio to hypothesis; deliberately does not read adjacent metadata files."""
from datetime import datetime
from zoneinfo import ZoneInfo
import json
import os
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


def _call_date(recorded_at: str | None) -> str | None:
    if recorded_at is None:
        return None
    capture = datetime.fromisoformat(recorded_at)
    if capture.utcoffset() is None:
        raise ValueError("recorded_at must include a timezone offset")
    return capture.astimezone(ZoneInfo("Asia/Ho_Chi_Minh")).date().isoformat()


def transcribe_file(audio: Path, call_id: str, model_dir: Path,
                    recorded_at: str | None = None, *, num_threads: int = 4,
                    segmentation_method: str = "silero",
                    vad_model_path: Path | None = None,
                    diarization: bool = True,
                    single_speaker_customer: bool = False,
                    diarization_threshold: float = 0.65,
                    diarization_min_duration_on: float = 0.3,
                    diarization_min_duration_off: float = 0.5,
                    audio_stream_index: int | None = None,
                    decoding_method: str | None = None,
                    max_active_paths: int | None = None,
                    decode_padding_seconds: float | None = None,
                    asr_engine: ZipFormerEngine | None = None) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", call_id):
        raise ValueError("call_id must be 1-128 ASCII letters, digits, _ or -")
    call_date = _call_date(recorded_at)
    pipeline_started = time.perf_counter()
    # Chuẩn hóa file về mono 16 kHz trước khi chạy phân đoạn và nhận dạng.
    with tempfile.TemporaryDirectory(prefix="asr-") as work:
        preprocess_started = time.perf_counter()
        processed = preprocess_audio(audio, Path(work) / "audio.wav",
                                     audio_stream_index=audio_stream_index)
        preprocess_seconds = time.perf_counter() - preprocess_started
        duration = sf.info(str(processed)).duration
        engine = asr_engine if asr_engine is not None else ZipFormerEngine(model_dir, num_threads,
                                segmentation_method=segmentation_method,
                                vad_model_path=vad_model_path,
                                enable_diarization=diarization,
                                single_speaker_customer=single_speaker_customer,
                                diarization_threshold=diarization_threshold,
                                diarization_min_duration_on=diarization_min_duration_on,
                                diarization_min_duration_off=diarization_min_duration_off,
                                decoding_method=decoding_method, max_active_paths=max_active_paths,
                                decode_padding_seconds=decode_padding_seconds)
        if asr_engine is not None and (
                asr_engine.model_dir != Path(model_dir).resolve()
                or asr_engine.num_threads != num_threads
                or asr_engine.segmentation_method != segmentation_method
                or asr_engine.diarization_enabled != diarization
                or asr_engine.single_speaker_customer != single_speaker_customer):
            raise ValueError('Shared ASR engine configuration does not match this file request')
        # Chọn chính sách vùng nói: U1 là lớp nền, U3 thêm kiểm tra khác giọng.
        # Cờ 0 vẫn cho phép chạy lại E0/U1; đầu vào một khách bỏ qua hai lớp này.
        if (diarization and not single_speaker_customer
                and os.getenv("ASR_FILE_RECOVERY_ENABLED", "1") == "1"):
            from .audio.file_recovery_policy import SELECTED_POLICY
            engine.file_recovery_policy = (
                "U3" if os.getenv("ASR_FILE_ACOUSTIC_GATE_ENABLED", "1") == "1"
                else SELECTED_POLICY)
        model_started = time.perf_counter()
        engine.load_model()
        model_seconds = time.perf_counter() - model_started
        started = time.perf_counter()
        segments = engine.transcribe(processed)
        elapsed = time.perf_counter() - started
    postprocess_started = time.perf_counter()
    # Các đoạn đã có chữ/giọng mới được gom lượt, chuẩn hóa và trích entity.
    dialogue = finalize_segments(segments, call_id, duration, elapsed, recorded_at,
                                 segmentation_method=segmentation_method,
                                 preserve_unknown_turns=diarization)
    dialogue["diarization_method"] = getattr(engine, "diarization_method", "none")
    if engine.diarization_method in {"reverb_eres2net_vad_clean", "reverb_eres2net_speech_regions"}:
        dialogue["diarization_spans"] = engine.diarization_spans
    dialogue["processing_phases_seconds"] = {
        key: round(value, 4) for key, value in getattr(engine, "processing_phases", {}).items()
    }
    dialogue["processing_phases_seconds"].update(
        preprocess=preprocess_seconds, asr_model_load=model_seconds,
        postprocess=time.perf_counter()-postprocess_started,
        pipeline=time.perf_counter()-pipeline_started,
    )
    dialogue["decode_timings"] = list(getattr(engine, "decode_timings", []))
    dialogue["skipped_audio_regions"] = list(getattr(engine, "skipped_spans", []))
    dialogue["processing_phases_seconds"].update({
        "postprocess_"+key: value for key,value in dialogue.get("postprocessing_phases_seconds",{}).items()
    })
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
    call_date = _call_date(recorded_at)
    phases = {}
    # Giữ raw_text làm bằng chứng; text phục vụ hiển thị có thể được chuẩn hóa sau.
    started = time.perf_counter()
    dialogue = build_dialogue_turns(segments, transcript_id=call_id)
    phases["build_turns"] = time.perf_counter() - started
    if recorded_at is not None:
        dialogue.update(recorded_at=recorded_at, call_date=call_date)
    from .catalog import get_products
    started = time.perf_counter()
    products = get_products()
    phases["catalog"] = time.perf_counter() - started
    started = time.perf_counter()
    if qwen_enabled() and dialogue["turns"]:
        # Qwen chỉ hỗ trợ sửa chữ theo cấu hình; không quyết định người nói ở đây.
        correct_dialogue(dialogue, products)
    phases["qwen_correction"] = time.perf_counter() - started
    started = time.perf_counter()
    attach_entities(dialogue, call_date, products=products)
    phases["entities"] = time.perf_counter() - started
    started = time.perf_counter()
    attach_callbacks(dialogue, call_date)
    phases["callbacks"] = time.perf_counter() - started
    # Display text uses words; integer money/string phones remain entity values.
    from .build_turns import normalize_numeric_text
    started = time.perf_counter()
    product_names = [product["name"] for product in products]
    for turn in dialogue["turns"]:
        turn["text"] = normalize_numeric_text(turn["text"], product_names)
    phases["numeric_text"] = time.perf_counter() - started
    dialogue["postprocessing_phases_seconds"] = phases
    dialogue["text"] = dialogue["full_text"] = " ".join(
        turn["text"] for turn in dialogue["turns"]
    )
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
