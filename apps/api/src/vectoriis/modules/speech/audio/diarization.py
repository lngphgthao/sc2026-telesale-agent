"""Reverb/Silero/ERes2Net voice clustering, role assignment and turn grouping.

Acoustic clustering consumes audio only, without reference transcripts or labels.
"""
from __future__ import annotations

import os
from functools import lru_cache
from threading import RLock
from time import perf_counter
from vectoriis.paths import REPO_ROOT
from pathlib import Path

import numpy as np

from .role_inference import AGENT_CUE, CUSTOMER_CUE
from .vad import split_with_silero
from .speech_turns import candidate_regions, voice_windows, conservative_labels, region_turns
from .speech_turns import refine_voice_boundaries
from .speech_turns import SAME_VOICE_MAX_GAP, continuation_decision


SAMPLE_RATE = 16000


def speech_regions(mask: np.ndarray, duration: float) -> list[dict]:
    """Retain the original timeline and pad speech regions by 80 ms."""
    active = np.flatnonzero(mask)
    if not len(active):
        return []
    regions = []
    for group in np.split(active, np.flatnonzero(np.diff(active) > 30) + 1):
        if len(group) >= 10:
            regions.append({"start": max(0, int(group[0]) - 8) / 100,
                            "end": min(duration, (int(group[-1]) + 9) / 100)})
    return regions


def normalize(vector: np.ndarray) -> np.ndarray:
    return vector / max(float(np.linalg.norm(vector)), 1e-12)


def cluster_embeddings(embeddings: np.ndarray, spans: list[dict], num_speakers: int) -> list[int | None]:
    """Short/overlapping windows do not establish a voice centroid."""
    if num_speakers == 1 or len(embeddings) < 2:
        return [0] * len(embeddings)
    from scipy.cluster.hierarchy import cut_tree, linkage
    from scipy.spatial.distance import pdist

    durations = np.array([s["end"] - s["start"] for s in spans])
    overlaps = np.array([s["overlap_fraction"] for s in spans])
    reliable = np.flatnonzero((durations >= 1.5) & (overlaps < 0.1))
    if len(reliable) < 2:
        # Insufficient clean evidence to assert two distinct voices.
        return [None] * len(embeddings)
    distances = pdist(embeddings[reliable], metric="cosine")
    if not np.isfinite(distances).all():
        return [None] * len(embeddings)
    labels = cut_tree(linkage(distances, method="average"), n_clusters=2).ravel()
    centers = []
    for label in (0, 1):
        indexes = reliable[labels == label]
        weights = np.minimum(durations[indexes], 4.0) * (1 - overlaps[indexes])
        centers.append(normalize(np.average(embeddings[indexes], axis=0, weights=weights)))
    similarities = embeddings @ np.stack(centers).T
    selected = similarities.argmax(axis=1)
    margins = np.abs(similarities[:, 0] - similarities[:, 1])
    reliable_set = set(reliable.tolist())
    labels = [int(label) if i in reliable_set or
              (similarities[i, label] >= 0.25 and margins[i] >= 0.08) else None
              for i, label in enumerate(selected)]
    return resolve_short_windows(labels, similarities, spans)


def resolve_short_windows(labels: list[int | None], similarities: np.ndarray,
                          spans: list[dict]) -> list[int | None]:
    """Resolve only tiny uncertain windows with matching acoustic neighbors.

    Both adjacent voices must agree, pauses must be short, and the embedding
    must support that voice. No transcript text or expected turn count is used.
    """
    resolved = labels.copy()
    for i in range(1, len(labels)-1):
        left, label, right = labels[i-1:i+2]
        if label is not None or left is None or left != right:
            continue
        span = spans[i]
        if (span["end"]-span["start"] > 0.7 or span.get("overlap_fraction", 0) >= 0.1
                or not 0 <= span["start"]-spans[i-1]["end"] <= 0.35
                or not 0 <= spans[i+1]["start"]-span["end"] <= 0.35):
            continue
        own = similarities[i, left]
        other = similarities[i, 1-left]
        if own >= 0.25 and own-other >= -0.03:
            resolved[i] = left
    return resolved


class _Models:
    def __init__(self, segmentation: str, embedding: str, num_threads: int):
        import onnxruntime as ort
        import sherpa_onnx

        options = ort.SessionOptions()
        options.intra_op_num_threads = num_threads
        options.inter_op_num_threads = 1
        self.segmentation = ort.InferenceSession(segmentation, sess_options=options,
                                               providers=["CPUExecutionProvider"])
        metadata = self.segmentation.get_modelmeta().custom_metadata_map
        if (metadata.get("model_author") != "Revai"
                or metadata.get("sample_rate") != "16000" or metadata.get("num_classes") != "7"
                or metadata.get("receptive_field_shift") != "270"
                or metadata.get("receptive_field_size") != "991"):
            raise ValueError("Clean diarization requires the Reverb checkpoint; update "
                             "ASR_DIARIZATION_SEGMENTATION_MODEL and rerun setup")
        self.embedding = sherpa_onnx.SpeakerEmbeddingExtractor(
            sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=embedding, num_threads=num_threads))
        self.lock = RLock()

    def probabilities(self, audio: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        frames = int(np.ceil(len(audio) / 160))
        speech, overlap, weights = (np.zeros(frames) for _ in range(3))
        # Sum speaker-count probabilities, which do not depend on local label order.
        for start in range(0, max(1, len(audio) - 160000 + 16000), 16000):
            waveform = audio[start:start + 160000]
            waveform = np.pad(waveform, (0, 160000 - len(waveform)))
            logits = self.segmentation.run(None, {"x": waveform[None, None]})[0][0]
            probabilities = np.exp(logits)
            probabilities /= probabilities.sum(axis=-1, keepdims=True)
            times = (start + 495.5 + np.arange(len(probabilities)) * 270) / SAMPLE_RATE
            left = max(0, int(np.ceil(times[0] * 100)))
            right = min(frames, int(np.floor(times[-1] * 100)) + 1)
            if right <= left:
                continue
            grid = np.arange(left, right) / 100
            speech[left:right] += np.interp(grid, times, 1 - probabilities[:, 0])
            overlap[left:right] += np.interp(grid, times, probabilities[:, 4:].sum(axis=-1))
            weights[left:right] += 1
        valid = weights > 0
        speech[valid] /= weights[valid]
        overlap[valid] /= weights[valid]
        return speech > 0.5, overlap > 0.5

    def embed(self, audio: np.ndarray) -> np.ndarray:
        if len(audio) < 6400:
            audio = np.pad(audio, (0, 6400 - len(audio)))
        stream = self.embedding.create_stream()
        stream.accept_waveform(SAMPLE_RATE, np.ascontiguousarray(audio, dtype=np.float32))
        stream.input_finished()
        return normalize(np.asarray(self.embedding.compute(stream)))


@lru_cache(maxsize=2)
def _models(segmentation: str, embedding: str, num_threads: int) -> _Models:
    return _Models(segmentation, embedding, num_threads)


def separate(audio: np.ndarray, segmentation: Path, embedding: Path, vad_model: Path,
             num_speakers: int, num_threads: int, timings: dict,
             file_recovery_policy: str | None = None) -> list[dict]:
    if not len(audio) or np.max(np.abs(audio)) < 1e-5:
        return []
    start = perf_counter()
    models = _models(str(segmentation.resolve()), str(embedding.resolve()), num_threads)
    timings["diarization_model_load"] = perf_counter() - start
    with models.lock:
        start = perf_counter()
        speech, overlap = models.probabilities(audio)
        # Reverb cung cấp mặt nạ tiếng nói/chồng tiếng; Silero tạo vùng ứng viên.
        timings["segmentation"] = perf_counter() - start
        start = perf_counter()
        if file_recovery_policy is None:
            vad_spans = split_with_silero(audio, SAMPLE_RATE, vad_model, padding_seconds=0.0)
            recovery_options = {}
        else:
            from .file_recovery_policy import adaptive_regions, SELECTED_POLICY
            if file_recovery_policy not in (SELECTED_POLICY, "U3") or num_speakers != 2:
                raise ValueError("File recovery requires the selected two-speaker policy")
            vad_spans, adaptive_gate = adaptive_regions(
                audio, SAMPLE_RATE, vad_model, split_with_silero, padding_seconds=0.0)
            recovery_options = {"recover_reverb": not adaptive_gate}
        timings["vad"] = perf_counter() - start
        if file_recovery_policy == "U3":
            # Lọc cầu recovery trước phép hợp vùng. U3 chỉ dùng bằng chứng âm học.
            from .file_recovery_policy import filter_recovery
            def recovery_filter(raw_regions):
                return filter_recovery(raw_regions, vad_spans, speech, overlap,
                                       len(audio) / SAMPLE_RATE, audio, SAMPLE_RATE,
                                       models, num_speakers, cluster_embeddings)
            recovery_options["recovery_filter"] = recovery_filter
        regions = candidate_regions(vad_spans, speech, len(audio) / SAMPLE_RATE,
                                    audio=audio, sample_rate=SAMPLE_RATE, **recovery_options)
        spans = voice_windows(regions, overlap)
        # Cửa sổ embedding là bằng chứng nội bộ, không tự trở thành lượt thoại.
        if not spans:
            return []
        start = perf_counter()
        vectors = np.stack([models.embed(audio[round(s["start"] * SAMPLE_RATE):
                                               round(s["end"] * SAMPLE_RATE)]) for s in spans])
        timings["embedding"] = perf_counter() - start
    start = perf_counter()
    labels = cluster_embeddings(vectors, spans, num_speakers)
    labels = conservative_labels(vectors, spans, labels, num_speakers)
    # Nhãn cụm 0/1 chưa phải vai A/C; vai chỉ được suy sau khi ASR có chữ.
    timings["clustering"] = perf_counter() - start
    return refine_voice_boundaries(region_turns(regions, spans, labels), audio, SAMPLE_RATE)


def group_voice_windows(spans: list[dict], max_gap: float = SAME_VOICE_MAX_GAP) -> list[dict]:
    """Decode adjacent confident windows as one utterance, without cutting words."""
    grouped = []
    for span in spans:
        if "turn_group_id" in span or span.get("short_turn_candidate"):
            grouped.append(span.copy())
            continue
        previous = grouped[-1] if grouped else None
        if (previous and span.get("speaker_id") is not None
                and not previous.get("short_turn_candidate")
                and previous["speaker_id"] == span["speaker_id"]
                and 0 <= span["start"] - previous["end"] <= max_gap):
            previous["end"] = span["end"]
        else:
            grouped.append({k: span[k] for k in ("start", "end", "speaker_id")})
    return grouped


MODEL_ROOT = REPO_ROOT / ".models" / "speaker-diarization"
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
            timings: dict | None = None,
            file_recovery_policy: str | None = None) -> list[dict]:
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
    from .vad import DEFAULT_VAD

    segmentation, embedding = model_paths()
    vad_model = Path(vad_model_path or os.getenv("ASR_VAD_MODEL_PATH", str(DEFAULT_VAD)))
    for path in (segmentation, embedding, vad_model):
        if not path.is_file() or path.stat().st_size == 0:
            raise FileNotFoundError(f"Diarization model missing: {path}")
    return separate(np.ascontiguousarray(audio, dtype=np.float32), segmentation,
                    embedding, vad_model, num_speakers, num_threads,
                    timings if timings is not None else {},
                    **({"file_recovery_policy": file_recovery_policy}
                       if file_recovery_policy is not None else {}))


def merge_adjacent_voice_segments(segments: list[dict], max_gap: float = 0.35) -> list[dict]:
    """Form dialogue turns without hiding skipped speech or uncertain voice changes."""
    merged: list[dict] = []
    for segment in segments:
        part = {key: segment[key] for key in ("start", "end", "text", "confidence", "speaker_id")}
        for key in ("decode_start", "decode_end", "turn_group_id", "region_id",
                    "boundary_reason", "voice_reason", "chunk_reason", "pause_before_seconds",
                    "merge_reason", "joined_regions", "voice_evidence", "boundary_adjustment_seconds",
                    "short_turn_candidate", "protection_reason", "boundary_lock_before",
                    "boundary_lock_after", "pause_evidence_before", "pause_evidence_after"):
            if key in segment:
                part[key] = segment[key]
        for key in ("speech_start", "speech_end", "speech_evidence", "vad_supported", "short_response_confirmed"):
            if key in segment:
                part[key] = segment[key]
        previous = merged[-1] if merged else None
        can_join = (previous is not None
                    and segment.get("speaker_id") is not None
                    and previous["speaker_id"] == segment["speaker_id"]
                    and previous.get("speaker") == segment.get("speaker")
                    and previous.get("role_source") == segment.get("role_source")
                    and previous["end"] <= segment["start"]
                    and (segment["start"] - previous["end"] <= max_gap
                         or (segment.get("speaker") in {"A", "C"}
                             and segment["start"] - previous["end"] <= SAME_VOICE_MAX_GAP
                             and min(previous["end"]-previous["start"],
                                     segment["end"]-segment["start"]) <= 0.7))
                    and previous["asr_segments"][-1]["utterance_index"] + 1
                    == segment["utterance_index"])
        if "turn_group_id" in segment:
            # Only undo model-length chunking, including a parent with unknown voice.
            # Independent regions and skipped/empty decoder chunks stay separate.
            can_join = (previous is not None
                        and previous.get("turn_group_id") == segment["turn_group_id"]
                        and previous.get("speaker_id") == segment.get("speaker_id")
                        and abs(previous["end"] - segment["start"]) < 1e-6
                        and previous["asr_segments"][-1]["utterance_index"] + 1
                        == segment["utterance_index"])
        same_parent = (previous is not None and "turn_group_id" in segment
                       and previous.get("turn_group_id") == segment["turn_group_id"])
        if "speech_evidence" in segment and previous and not same_parent:
            join, reason = continuation_decision(previous, segment)
            segment["boundary_decision"] = reason
            can_join = (join and previous["asr_segments"][-1]["utterance_index"] + 1 == segment["utterance_index"])
        elif not (same_parent and segment.get("speech_evidence")) and (segment.get("short_turn_candidate")
                or segment.get("boundary_lock_before")
                or (previous and (previous.get("short_turn_candidate")
                                  or previous.get("boundary_lock_after")))):
            can_join = False
        part["utterance_index"] = segment["utterance_index"]
        if can_join:
            previous["end"] = segment["end"]
            previous["speech_end"] = segment.get("speech_end", segment["end"])
            previous["boundary_decision"] = segment.get("boundary_decision", "same_parent_chunks")
            previous["boundary_lock_after"] = segment.get("boundary_lock_after",False)
            previous["pause_evidence_after"] = segment.get("pause_evidence_after")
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
