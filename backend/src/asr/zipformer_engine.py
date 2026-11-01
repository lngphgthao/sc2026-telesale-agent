"""RNNT-only, local weights, silence segmentation; no sidecar metadata lookup."""
import math
from pathlib import Path

import soundfile as sf

from .role_inference import _assign_pause_roles
from .silence_turns import split_on_silence

MODEL_REPO = "hynt/Zipformer-30M-RNNT-6000h"
MODEL_REVISION = "ad6f873b5f5b6ed083821253a88d81afed2505c4"
MODEL_FILES = (
    "encoder-epoch-20-avg-10.int8.onnx",
    "decoder-epoch-20-avg-10.int8.onnx",
    "joiner-epoch-20-avg-10.int8.onnx",
    "config.json",  # This snapshot uses token lines despite the .json extension.
)


class ZipFormerEngine:
    def __init__(self, model_dir: Path, num_threads: int = 4):
        self.model_dir = Path(model_dir).resolve()
        if num_threads < 1:
            raise ValueError("num_threads must be positive")
        self.num_threads = num_threads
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
        results = []
        for span in split_on_silence(audio, sr):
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
            results.append({**span, "text": text, "confidence": confidence})
        _assign_pause_roles(results)
        return results
