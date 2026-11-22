"""RNNT ASR with optional offline voice clustering; no sidecar metadata lookup."""
import math
import json
import sys
from pathlib import Path

import soundfile as sf

from .role_inference import _assign_pause_roles
from .silence_turns import split_on_silence
from .audio_quality import measure_audio_quality
from .vad import split_with_silero
from .diarization import diarize, assign_roles, merge_adjacent_voice_segments

MODEL_REPO = "hynt/Zipformer-30M-RNNT-6000h"
MODEL_REVISION = "ad6f873b5f5b6ed083821253a88d81afed2505c4"
MODEL_FILES = (
    "encoder-epoch-20-avg-10.int8.onnx",
    "decoder-epoch-20-avg-10.int8.onnx",
    "joiner-epoch-20-avg-10.int8.onnx",
    "config.json",  # This snapshot uses token lines despite the .json extension.
)


class ZipFormerEngine:
    def __init__(self, model_dir: Path, num_threads: int = 4, *,
                 segmentation_method: str = "silence", vad_model_path: Path | None = None,
                 enable_diarization: bool = False,
                 single_speaker_customer: bool = False,
                 diarization_threshold: float = 0.65,
                 diarization_min_duration_on: float = 0.3,
                 diarization_min_duration_off: float = 0.5):
        self.model_dir = Path(model_dir).resolve()
        if num_threads < 1:
            raise ValueError("num_threads must be positive")
        self.num_threads = num_threads
        if segmentation_method not in {"silence", "silero"}:
            raise ValueError("segmentation_method must be silence or silero")
        if segmentation_method == "silero" and vad_model_path is None:
            raise ValueError("vad_model_path is required for Silero VAD")
        self.segmentation_method = segmentation_method
        self.vad_model_path = Path(vad_model_path) if vad_model_path else None
        if single_speaker_customer and not enable_diarization:
            raise ValueError("single_speaker_customer requires diarization")
        self.diarization_enabled = enable_diarization
        self.single_speaker_customer = single_speaker_customer
        if not 0 < diarization_threshold < 1 or diarization_min_duration_on < 0 or diarization_min_duration_off < 0:
            raise ValueError("Invalid diarization clustering or duration setting")
        self.diarization_threshold = diarization_threshold
        self.diarization_min_duration_on = diarization_min_duration_on
        self.diarization_min_duration_off = diarization_min_duration_off
        self.diarization_method = "none"
        self.diarization_spans: list[dict] = []
        self.recognizer = None

    def load_model(self):
        if self.recognizer is not None:
            return
        import sherpa_onnx

        for name in MODEL_FILES:
            if not (self.model_dir / name).is_file():
                raise FileNotFoundError(self.model_dir / name)
        encoder, decoder, joiner, tokens = [str(self.model_dir / n) for n in MODEL_FILES]
        self.recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            tokens=tokens, encoder=encoder, decoder=decoder, joiner=joiner,
            num_threads=self.num_threads, sample_rate=16000, feature_dim=80,
            decoding_method="greedy_search", provider="cpu",
        )

    def transcribe(self, audio_path: Path):
        self.load_model()
        audio, sr = sf.read(str(audio_path), dtype="float32")
        if sr != 16000 or audio.ndim != 1:
            raise ValueError("ASR requires mono 16 kHz WAV")
        print("ASR audio quality: " + json.dumps(measure_audio_quality(audio, sr)), file=sys.stderr)
        results = []
        if self.diarization_enabled:
            spans = diarize(audio, sr, cluster_threshold=self.diarization_threshold,
                            min_duration_on=self.diarization_min_duration_on,
                            min_duration_off=self.diarization_min_duration_off)
            self.diarization_spans = [span.copy() for span in spans]
            if not spans:
                self.diarization_method = "fallback_silence"
                spans = (split_with_silero(audio, sr, self.vad_model_path)
                         if self.segmentation_method == "silero" else split_on_silence(audio, sr))
            else:
                self.diarization_method = "sherpa_onnx"
                # Split long spans within each voice, including a single-voice file.
                utterances = []
                for span in spans:
                    start = max(0, int(span["start"] * sr))
                    end = min(len(audio), int(span["end"] * sr))
                    if end <= start:
                        continue
                    subspans = split_on_silence(audio[start:end], sr)
                    if not subspans:
                        subspans = [{"start": 0.0, "end": (end - start) / sr}]
                    utterances.extend({"start": start / sr + part["start"],
                                       "end": start / sr + part["end"],
                                       "speaker_id": span["speaker_id"]} for part in subspans)
                spans = sorted(utterances, key=lambda span: span["start"])
        else:
            spans = (split_with_silero(audio, sr, self.vad_model_path)
                     if self.segmentation_method == "silero" else split_on_silence(audio, sr))
        for utterance_index, span in enumerate(spans):
            start, end = int(span["start"] * sr), min(int(span["end"] * sr), len(audio))
            if end - start < 1600:
                continue
            stream = self.recognizer.create_stream()
            stream.accept_waveform(sr, audio[start:end])
            self.recognizer.decode_stream(stream)
            text = stream.result.text.strip().lower()
            if not text:
                continue
            log_probs = stream.result.ys_log_probs
            confidence = round(math.exp(max(-10.0, min(0.0, sum(log_probs) / len(log_probs)))), 4) if log_probs else 0.85
            results.append({**span, "text": text, "confidence": confidence,
                            "utterance_index": utterance_index})
        if self.diarization_method == "sherpa_onnx":
            assign_roles(results, single_speaker_customer=self.single_speaker_customer)
            return merge_adjacent_voice_segments(results)
        else:
            _assign_pause_roles(results)
            for segment in results:
                segment.pop("utterance_index", None)
        return results
