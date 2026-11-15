"""Reverb speech regions, ERes2Net embeddings and conservative two-voice clustering.

Only audio is consumed here. Reference transcripts and speaker labels are never read.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from threading import RLock
from time import perf_counter

import numpy as np

from .vad import split_with_silero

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
    return [int(label) if i in reliable_set or
            (similarities[i, label] >= 0.25 and margins[i] >= 0.08) else None
            for i, label in enumerate(selected)]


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
             num_speakers: int, num_threads: int, timings: dict) -> list[dict]:
    if not len(audio) or np.max(np.abs(audio)) < 1e-5:
        return []
    start = perf_counter()
    models = _models(str(segmentation.resolve()), str(embedding.resolve()), num_threads)
    timings["diarization_model_load"] = perf_counter() - start
    with models.lock:
        start = perf_counter()
        speech, overlap = models.probabilities(audio)
        timings["segmentation"] = perf_counter() - start
        start = perf_counter()
        vad_spans = split_with_silero(audio, SAMPLE_RATE, vad_model)
        vad_mask = np.zeros(len(speech), dtype=bool)
        for span in vad_spans:
            vad_mask[max(0, int(span["start"] * 100)):
                     min(len(vad_mask), int(span["end"] * 100) + 1)] = True
        timings["vad"] = perf_counter() - start
        spans = []
        for region in speech_regions(speech & vad_mask, len(audio) / SAMPLE_RATE):
            for begin in range(round(region["start"] * 100), round(region["end"] * 100), 300):
                end = min(begin + 300, round(region["end"] * 100))
                if end - begin >= 10:
                    spans.append({"start": begin / 100, "end": min(len(audio) / SAMPLE_RATE, end / 100),
                                  "overlap_fraction": float(overlap[begin:end].mean())})
        if not spans:
            return []
        start = perf_counter()
        vectors = np.stack([models.embed(audio[round(s["start"] * SAMPLE_RATE):
                                               round(s["end"] * SAMPLE_RATE)]) for s in spans])
        timings["embedding"] = perf_counter() - start
    start = perf_counter()
    labels = cluster_embeddings(vectors, spans, num_speakers)
    timings["clustering"] = perf_counter() - start
    return [{**span, "speaker_id": label} for span, label in zip(spans, labels)]


def group_voice_windows(spans: list[dict], max_gap: float = 0.35) -> list[dict]:
    """Decode adjacent confident windows as one utterance, without cutting words."""
    grouped = []
    for span in spans:
        previous = grouped[-1] if grouped else None
        if (previous and span.get("speaker_id") is not None
                and previous["speaker_id"] == span["speaker_id"]
                and 0 <= span["start"] - previous["end"] <= max_gap):
            previous["end"] = span["end"]
        else:
            grouped.append({k: span[k] for k in ("start", "end", "speaker_id")})
    return grouped
