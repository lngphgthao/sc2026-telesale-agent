"""RNNT ASR with optional offline voice clustering; no sidecar metadata lookup."""
import math
import json
import sys
import os
from time import perf_counter
from pathlib import Path

import soundfile as sf

from .role_inference import _assign_pause_roles
from .silence_turns import split_on_silence
from .audio_quality import measure_audio_quality
from .vad import split_with_silero
from .diarization import diarize, assign_roles, merge_adjacent_voice_segments
from .diarization import group_voice_windows
from .speech_turns import asr_chunks, mark_short_response, speech_evidence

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
                 diarization_min_duration_off: float = 0.5,
                 decoding_method: str | None = None,
                 max_active_paths: int | None = None,
                 decode_padding_seconds: float | None = None):
        self.model_dir = Path(model_dir).resolve()
        if num_threads < 1:
            raise ValueError("num_threads must be positive")
        self.num_threads = num_threads
        self.decoding_method = decoding_method or os.getenv("ASR_DECODING_METHOD", "modified_beam_search")
        self.max_active_paths = int(max_active_paths if max_active_paths is not None
                                    else os.getenv("ASR_MAX_ACTIVE_PATHS", "4"))
        self.decode_padding_seconds = float(decode_padding_seconds if decode_padding_seconds is not None
                                            else os.getenv("ASR_DECODE_PADDING_SECONDS", "0.16"))
        if (self.decoding_method not in {"greedy_search", "modified_beam_search"}
                or self.max_active_paths < 1 or not math.isfinite(self.decode_padding_seconds)
                or not 0 <= self.decode_padding_seconds <= 0.5):
            raise ValueError("Invalid ASR decoding or padding configuration")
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
        self.processing_phases: dict[str, float] = {}
        self.recognizer = None
        self.file_recovery_policy = None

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
            decoding_method=self.decoding_method, max_active_paths=self.max_active_paths, provider="cpu",
        )

    def transcribe(self, audio_path: Path):
        self.load_model()
        audio, sr = sf.read(str(audio_path), dtype="float32")
        if sr != 16000 or audio.ndim != 1:
            raise ValueError("ASR requires mono 16 kHz WAV")
        print("ASR audio quality: " + json.dumps(measure_audio_quality(audio, sr)), file=sys.stderr)
        results = []
        self.processing_phases = {}
        self.decode_timings = []
        self.skipped_spans = []
        if self.diarization_enabled:
            # Xác định vùng/giọng trước; mỗi vùng sau đó được đưa vào ASR offline.
            recovery_options = ({"file_recovery_policy": self.file_recovery_policy}
                                if getattr(self, "file_recovery_policy", None) else {})
            spans = diarize(audio, sr, cluster_threshold=self.diarization_threshold,
                            num_speakers=1 if self.single_speaker_customer else 2,
                            min_duration_on=self.diarization_min_duration_on,
                            min_duration_off=self.diarization_min_duration_off,
                            num_threads=self.num_threads, vad_model_path=self.vad_model_path,
                            timings=self.processing_phases, **recovery_options)
            self.diarization_spans = [span.copy() for span in spans]
            if not spans:
                self.diarization_method = "reverb_eres2net_speech_regions"
                return []
            else:
                self.diarization_method = "reverb_eres2net_speech_regions"
                spans = asr_chunks(group_voice_windows(spans), audio, sr)
        else:
            spans = (split_with_silero(audio, sr, self.vad_model_path)
                     if self.segmentation_method == "silero" else split_on_silence(audio, sr))
        asr_started = perf_counter()
        for utterance_index, span in enumerate(spans):
            target_start = max(span["start"], span.get("speech_start", span["start"]))
            target_end = min(span["end"], span.get("speech_end", span["end"]))
            evidence = speech_evidence(audio, sr, target_start, target_end,
                                       vad_supported=span.get("vad_supported", not self.diarization_enabled))
            if evidence["status"] != "speech":
                self.skipped_spans.append(dict(span, skip_reason=evidence["status"], speech_evidence=evidence))
                self.decode_timings.append(dict(segment_index=utterance_index, start=span["start"],
                                                end=span["end"], seconds=0., skip_reason=evidence["status"]))
                continue
            span = dict(span, speech_start=target_start, speech_end=target_end, speech_evidence=evidence)
            left, right = self.decode_interval(spans, utterance_index, len(audio) / sr)
            # Padding chỉ mở rộng audio giải mã, không thay biên lời nói mục tiêu.
            start, end = round(left * sr), min(round(right * sr), len(audio))
            if end - start < 1600:
                continue
            decode_started = perf_counter()
            stream = self.recognizer.create_stream()
            # Mỗi đoạn có stream mới; trạng thái giải mã không nối sang đoạn kế.
            stream.accept_waveform(sr, audio[start:end])
            self.recognizer.decode_stream(stream)
            decode_seconds = perf_counter() - decode_started
            self.decode_timings.append(dict(
                segment_index=utterance_index, start=span["start"], end=span["end"],
                decode_start=left, decode_end=right, seconds=decode_seconds,
            ))
            text = stream.result.text.strip().lower()
            if not text:
                continue
            log_probs = stream.result.ys_log_probs
            confidence = round(math.exp(max(-10.0, min(0.0, sum(log_probs) / len(log_probs)))), 4) if log_probs else 0.85
            result = {**span, "text": text, "confidence": confidence,
                            "decode_start": left, "decode_end": right,
                            "utterance_index": utterance_index}
            mark_short_response(result)
            results.append(result)
        self.processing_phases["asr"] = perf_counter() - asr_started
        if self.diarization_method == "reverb_eres2net_speech_regions":
            assign_roles(results, single_speaker_customer=self.single_speaker_customer)
            # Gán A/C từ cụm giọng và cue, rồi ghép các phần thuộc cùng lượt.
            return merge_adjacent_voice_segments(results)
        else:
            _assign_pause_roles(results)
            for segment in results:
                segment.pop("utterance_index", None)
        return results

    def decode_interval(self, spans: list[dict], index: int, duration: float) -> tuple[float, float]:
        """Expand only the decoder input; speaker timestamps retain their meaning."""
        span = spans[index]
        left = max(0.0, span["start"] - self.decode_padding_seconds)
        right = min(duration, span["end"] + self.decode_padding_seconds)
        if index and spans[index - 1]["end"] <= span["start"]:
            left = max(left, (spans[index - 1]["end"] + span["start"]) / 2)
        elif index:
            left = span["start"]
        if index + 1 < len(spans) and span["end"] <= spans[index + 1]["start"]:
            right = min(right, (span["end"] + spans[index + 1]["start"]) / 2)
        elif index + 1 < len(spans):
            right = span["end"]
        return left, right
