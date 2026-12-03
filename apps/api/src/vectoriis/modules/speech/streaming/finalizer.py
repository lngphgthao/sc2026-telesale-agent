"""Bounded microphone finalization. Native jobs retain their slot after caller timeout."""
from __future__ import annotations

import asyncio
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
import logging
import math
import os
from pathlib import Path
from threading import BoundedSemaphore, Lock
import time

import numpy as np

LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)
HISTORY_TTL_S = 600.0


@dataclass(frozen=True)
class StreamSettings:
    offline: bool = False
    tail_s: float = 1.0
    max_sessions: int = 2
    concurrency: int = 1
    short_s: float = 30.0
    padding_s: float = .2
    threads: int = 4
    raw_deadline_s: float = .9
    idle_s: float = 20.0
    max_audio_s: float = 120.0
    wall_s: float = 180.0

    @classmethod
    def from_env(cls):
        def number(name, default):
            value = float(os.getenv(name, str(default)))
            if not math.isfinite(value):
                raise ValueError(f'{name} must be finite')
            return value
        def integer(name, default):
            return int(os.getenv(name, str(default)))
        enabled = os.getenv('ASR_FINAL_OFFLINE', '0').lower()
        if enabled not in {'0', '1', 'true', 'false'}:
            raise ValueError('ASR_FINAL_OFFLINE must be 0 or 1')
        value = cls(offline=enabled in {'1', 'true'}, tail_s=number('ASR_STREAM_TAIL_PAD_S', 1),
            max_sessions=integer('ASR_STREAM_MAX_SESSIONS', 2), concurrency=integer('ASR_FINAL_MAX_CONCURRENCY', 1),
            short_s=number('ASR_FINAL_SHORT_MAX_S', 30), padding_s=number('ASR_FINAL_PADDING_S', .2),
            threads=integer('ASR_FINAL_OFFLINE_THREADS', 4), raw_deadline_s=number('ASR_FINAL_RAW_DEADLINE_MS', 900)/1000,
            idle_s=number('ASR_STREAM_IDLE_TIMEOUT_S', 20), max_audio_s=number('ASR_STREAM_MAX_AUDIO_S', 120),
            wall_s=number('ASR_STREAM_MAX_WALL_S', 180))
        if not (0 <= value.tail_s <= 1.5 and 1 <= value.max_sessions <= 2 and value.concurrency == 1
                and 0 < value.short_s <= 30 and 0 <= value.padding_s <= .5 and 1 <= value.threads <= 4
                and 0 < value.raw_deadline_s < 1 and 0 < value.idle_s <= value.wall_s
                and 0 < value.max_audio_s <= 120 and value.wall_s <= 180):
            raise ValueError('Invalid streaming ASR limits or deadlines')
        return value


_model_lock = Lock()


@lru_cache(maxsize=1)
def load_offline_recognizer(model_dir: str, threads: int = 4):
    directory = Path(model_dir).resolve()
    files = {p: directory/f'{p}-epoch-20-avg-10.int8.onnx' for p in ('encoder', 'decoder', 'joiner')}
    for path in [directory/'config.json', *files.values()]:
        if not path.is_file():
            raise FileNotFoundError(path)
    import sherpa_onnx
    return sherpa_onnx.OfflineRecognizer.from_transducer(
        tokens=str(directory/'config.json'),
        **{p: str(path) for p, path in files.items()},
        sample_rate=16000, feature_dim=80, num_threads=threads,
        decoding_method='modified_beam_search', max_active_paths=4, provider='cpu')


def decode_offline(recognizer, audio: np.ndarray, padding_s: float = .2) -> str:
    """Mode d, also callable directly for deterministic accuracy checks."""
    stream = recognizer.create_stream()
    pad = round(16000*padding_s)
    stream.accept_waveform(16000, np.pad(audio, (pad, pad)))
    recognizer.decode_stream(stream)
    return stream.result.text.strip().lower()


class OfflineFinalizer:
    def __init__(self):
        self._slot = BoundedSemaphore(1)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='asr-final')
        self._model = None
        self._history = [deque(maxlen=100) for _ in range(3)]
        self._history_lock = Lock()
        self._pending = set()
        self._pending_lock = Lock()

    def warm(self, model_dir: str, threads: int):
        with _model_lock:
            self._model = load_offline_recognizer(model_dir, threads)

    def estimate(self, duration: float, active: int) -> float:
        bucket = 0 if duration <= 5 else 1 if duration <= 15 else 2
        with self._history_lock:
            now = time.monotonic()
            samples = self._history[bucket]
            while samples and now - samples[0][0] >= HISTORY_TTL_S:
                samples.popleft()
            history = sorted(elapsed for _, elapsed in samples)
        observed = (history[math.ceil(.95*len(history))-1] if len(history) >= 20 else max(history)) if history else 0
        return (1.25 if active > 1 else 1)*max(.04+.026*duration, 1.1*observed)

    async def choose(self, audio, fallback: str, stopped_at: float, active: int, settings: StreamSettings):
        duration = len(audio)/16000
        estimate = self.estimate(duration, active)
        result = dict(text=fallback, mode='a', reason='disabled', estimate_s=estimate, offline_s=0.0)
        if not settings.offline:
            return result
        if duration > settings.short_s:
            return dict(result, reason='long_audio')
        if self._model is None:
            return dict(result, reason='model_unavailable')
        remaining = settings.raw_deadline_s-(time.perf_counter()-stopped_at)
        if estimate >= remaining:
            return dict(result, reason='budget')
        if not self._slot.acquire(blocking=False):
            return dict(result, reason='busy')
        def work():
            start = time.perf_counter()
            try:
                return decode_offline(self._model, audio, settings.padding_s)
            finally:
                elapsed = time.perf_counter()-start
                with self._history_lock:
                    self._history[0 if duration <= 5 else 1 if duration <= 15 else 2].append((time.monotonic(), elapsed))
                self._slot.release()
                LOGGER.info('asr_offline_job audio_s=%.3f service_ms=%.3f', duration, elapsed*1000)
        try:
            future = self._executor.submit(work)
        except BaseException:
            self._slot.release()
            raise
        with self._pending_lock:
            self._pending.add(future)
        def completed(done):
            with self._pending_lock:
                self._pending.discard(done)
            if done.exception() is not None:
                LOGGER.warning('asr_offline_job failed error_type=%s', type(done.exception()).__name__)
        future.add_done_callback(completed)
        start = time.perf_counter()
        wrapped = asyncio.wrap_future(future)
        wrapped.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        try:
            text = await asyncio.wait_for(asyncio.shield(wrapped), max(0, settings.raw_deadline_s-(start-stopped_at)))
            return dict(result, text=text or fallback, mode='d' if text else 'a', reason='offline' if text else 'empty', offline_s=time.perf_counter()-start)
        except asyncio.TimeoutError:
            return dict(result, reason='timeout', offline_s=time.perf_counter()-start)
        except Exception:
            return dict(result, reason='offline_error', offline_s=time.perf_counter()-start)


FINALIZER = OfflineFinalizer()
