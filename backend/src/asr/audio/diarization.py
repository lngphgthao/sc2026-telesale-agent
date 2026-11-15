"""Offline sherpa-onnx speaker segmentation before Zipformer decoding."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from .role_inference import AGENT_CUE, CUSTOMER_CUE


MODEL_ROOT = Path(__file__).resolve().parents[4] / ".models" / "speaker-diarization"
SEGMENTATION_MODEL = MODEL_ROOT / "sherpa-onnx-reverb-diarization-v1" / "model.onnx"
EMBEDDING_MODEL = MODEL_ROOT / "3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx"


def model_paths() -> tuple[Path, Path]:
    return (Path(os.getenv("ASR_DIARIZATION_SEGMENTATION_MODEL", str(SEGMENTATION_MODEL))).expanduser(),
            Path(os.getenv("ASR_DIARIZATION_EMBEDDING_MODEL", str(EMBEDDING_MODEL))).expanduser())


def diarize(audio: np.ndarray, sample_rate: int = 16000, *,
            num_speakers: int = 2,
            cluster_threshold: float = 0.65,
            min_duration_on: float = 0.3,
            min_duration_off: float = 0.5,
            num_threads: int = 4,
            vad_model_path: Path | None = None,
            timings: dict | None = None) -> list[dict]:
    """Reverb + ERes2Net + Silero + reliable-window clustering.

    Threshold/duration arguments remain for old callers; this fixed-count recipe
    uses its tested speech-region settings rather than the native clustering knobs.
    """
    if num_speakers not in (1, 2):
        raise ValueError("Diarization supports only one or two speakers")
    if sample_rate != 16000 or audio.ndim != 1 or not np.isfinite(audio).all():
        raise ValueError("Diarization requires finite mono 16 kHz audio")
    if (not 0 < cluster_threshold < 1 or min_duration_on < 0
            or min_duration_off < 0 or num_threads < 1):
        raise ValueError("Invalid diarization clustering or duration setting")
    from .clean_diarization import separate
    from .download_vad import DEFAULT as DEFAULT_VAD

    segmentation, embedding = model_paths()
    vad_model = Path(vad_model_path or os.getenv("ASR_VAD_MODEL_PATH", str(DEFAULT_VAD)))
    for path in (segmentation, embedding, vad_model):
        if not path.is_file() or path.stat().st_size == 0:
            raise FileNotFoundError(f"Diarization model missing: {path}")
    return separate(np.ascontiguousarray(audio, dtype=np.float32), segmentation,
                    embedding, vad_model, num_speakers, num_threads,
                    timings if timings is not None else {})


def merge_adjacent_voice_segments(segments: list[dict], max_gap: float = 0.35) -> list[dict]:
    """Form dialogue turns without hiding skipped speech or uncertain voice changes."""
    merged: list[dict] = []
    for segment in segments:
        part = {key: segment[key] for key in ("start", "end", "text", "confidence", "speaker_id")}
        for key in ("decode_start", "decode_end"):
            if key in segment:
                part[key] = segment[key]
        previous = merged[-1] if merged else None
        can_join = (previous is not None
                    and segment.get("speaker_id") is not None
                    and previous["speaker_id"] == segment["speaker_id"]
                    and previous.get("speaker") == segment.get("speaker")
                    and previous.get("role_source") == segment.get("role_source")
                    and previous["end"] <= segment["start"]
                    and segment["start"] - previous["end"] <= max_gap
                    and previous["asr_segments"][-1]["utterance_index"] + 1
                    == segment["utterance_index"])
        part["utterance_index"] = segment["utterance_index"]
        if can_join:
            previous["end"] = segment["end"]
            if "decode_end" in segment:
                previous["decode_end"] = segment["decode_end"]
            previous["text"] += " " + segment["text"]
            previous["asr_segments"].append(part)
            previous["confidence"] = round(sum(item["confidence"] for item in previous["asr_segments"])
                                           / len(previous["asr_segments"]), 4)
        else:
            merged.append({**segment, "asr_segments": [part]})
    for segment in merged:
        for part in segment["asr_segments"]:
            part.pop("utterance_index")
        segment.pop("utterance_index", None)
    return merged


def assign_roles(segments: list[dict], *, single_speaker_customer: bool = False) -> None:
    """Anchor voice clusters to A/C only from unambiguous lexical evidence."""
    evidence: dict[int, set[str]] = {}
    for segment in segments:
        text = segment["text"]
        agent, customer = bool(AGENT_CUE.search(text)), bool(CUSTOMER_CUE.search(text))
        role = "A" if agent and not customer else "C" if customer and not agent else None
        segment.update(speaker=None, role_source="unknown")
        if role and segment.get("speaker_id") is not None:
            evidence.setdefault(segment["speaker_id"], set()).add(role)
    clusters = {segment["speaker_id"] for segment in segments if segment.get("speaker_id") is not None}
    if single_speaker_customer and len(clusters) == 1:
        for segment in segments:
            if segment.get("speaker_id") is not None:
                segment.update(speaker="C", role_source="declared_customer_only")
        return
    resolved = {cluster: next(iter(roles)) for cluster, roles in evidence.items() if len(roles) == 1}
    # If contradictory anchors occur within a cluster, or multiple voices imply
    # the same role, do not guess a speaker-to-role mapping.
    if any(len(roles) != 1 for roles in evidence.values()) or len(set(resolved.values())) != len(resolved):
        return
    if len(clusters) == 2 and len(resolved) == 1:
        other = next(iter(clusters - resolved.keys()))
        resolved[other] = "C" if next(iter(resolved.values())) == "A" else "A"
    for segment in segments:
        role = resolved.get(segment["speaker_id"])
        if role:
            segment.update(speaker=role, role_source="voice_cluster_anchored")
