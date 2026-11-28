"""Generate dense text embeddings with the OpenAI API (text-embedding-3-small)."""

import os
import threading
import time
from collections import OrderedDict
from typing import Any, List, Optional

import requests

from vectoriis.agent.timing import timed, timing_span

from vectoriis.settings import load_env_files

load_env_files()

API_URL = "https://api.openai.com/v1/embeddings"
DEFAULT_MODEL = "text-embedding-3-small"
DEFAULT_DIMENSION = 1536
DEFAULT_TIMEOUT_SECONDS = 120
MAX_BATCH_SIZE = 256


class OpenAIQuotaError(RuntimeError):
    """OpenAI rejected the request with HTTP 429 (rate limit or quota)."""


class OpenAIDenseEmbedder:
    name = "openai"

    def __init__(
        self,
        model_name: Optional[str] = None,
        api_key: Optional[str] = None,
        max_attempts: Optional[int] = None,
    ):
        # None keeps the policy (2 attempts in a turn, 6 outside one).
        # The embedding router passes 1 so a quota error falls back at once.
        self.max_attempts = max_attempts
        self.model_name = model_name or os.getenv("OPENAI_EMBEDDING_MODEL", DEFAULT_MODEL)
        self.api_key = os.getenv("OPENAI_API_KEY") if api_key is None else api_key
        self.dimension = int(os.getenv("OPENAI_EMBEDDING_DIMENSION", str(DEFAULT_DIMENSION)))
        self.timeout = float(os.getenv("OPENAI_EMBEDDING_TIMEOUT", str(DEFAULT_TIMEOUT_SECONDS)))
        self._disabled = False
        # Query vectors repeat within a call (policy topic, playbook, retries), so keep recent ones.
        self._cache_size = int(os.getenv("OPENAI_EMBEDDING_CACHE_SIZE", "512"))
        self._cache: "OrderedDict[str, List[float]]" = OrderedDict()
        self._inflight: dict[str, threading.Event] = {}
        self._cache_lock = threading.Lock()
        self.session = requests.Session()

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        from vectoriis.agent.runtime import current_turn
        runtime = current_turn.get()
        max_attempts = self.max_attempts or (2 if runtime else 6)
        base_delay = 2.0
        started = time.perf_counter()

        for attempt in range(max_attempts):
            timeout = self.timeout
            if runtime:
                timeout = min(timeout, float(os.getenv("OPENAI_EMBEDDING_INTERACTIVE_TIMEOUT", "8")), runtime.remaining())
                if timeout <= 0:
                    raise TimeoutError("OpenAI embedding exceeds the remaining turn budget.")
            try:
                with timing_span("embedding.http") as span:
                    response = self.session.post(
                        API_URL,
                        headers={"Authorization": f"Bearer {self.api_key}"},
                        json=payload,
                        timeout=timeout,
                    )
                    if response.status_code >= 400:
                        span["status"] = "error"
            except requests.Timeout:
                if attempt == max_attempts - 1 or runtime and runtime.remaining() <= base_delay:
                    raise TimeoutError(
                        f"OpenAI embedding request timed out after {timeout:g}s."
                    ) from None
                with timing_span("embedding.backoff"):
                    time.sleep(base_delay * (2 ** attempt))
                continue
            except requests.RequestException as exc:
                if attempt == max_attempts - 1 or runtime and runtime.remaining() <= base_delay:
                    raise RuntimeError(
                        f"OpenAI embedding request failed ({type(exc).__name__})."
                    ) from None
                with timing_span("embedding.backoff"):
                    time.sleep(base_delay * (2 ** attempt))
                continue

            if response.status_code in [429, 500, 502, 503, 504]:
                if attempt < max_attempts - 1:
                    sleep_time = base_delay * (2 ** attempt)
                    try:
                        sleep_time = max(sleep_time, float(response.headers.get("retry-after", 0)))
                    except (TypeError, ValueError):
                        pass
                    if runtime:
                        runtime.provider_events.append({"provider": "openai", "model": self.model_name, "stage": "embedding",
                                                        "status": "failed", "http_status": response.status_code,
                                                        "code": "rate_limit" if response.status_code == 429 else "provider_unavailable",
                                                        "retry_after_seconds": sleep_time, "duration_ms": int((time.perf_counter() - started) * 1000)})
                        if sleep_time >= runtime.remaining():
                            raise RuntimeError(f"OpenAI embedding HTTP {response.status_code}; retry-after exceeds the turn budget.")
                    with timing_span("embedding.backoff"):
                        time.sleep(sleep_time)
                    continue

            if response.status_code in (401, 403):
                self._disabled = True
            if response.status_code == 404:
                raise RuntimeError(
                    f"OpenAI embedding model '{self.model_name}' was not found "
                    "(HTTP 404). Check OPENAI_EMBEDDING_MODEL."
                )
            if response.status_code == 429:
                raise OpenAIQuotaError("OpenAI embedding API returned HTTP 429.")
            if response.status_code != 200:
                raise RuntimeError(
                    f"OpenAI embedding API returned HTTP {response.status_code}."
                )
            return response.json()

    def _embed_many(self, texts: List[str]) -> List[List[float]]:
        response = self._post({
            "model": self.model_name,
            "input": texts,
            "dimensions": self.dimension,
            "encoding_format": "float",
        })
        items = sorted(response.get("data", []), key=lambda item: item.get("index", 0))
        vectors = [item.get("embedding", []) for item in items]
        if len(vectors) != len(texts):
            raise ValueError(f"OpenAI returned {len(vectors)} embeddings for {len(texts)} inputs.")
        for vector in vectors:
            if len(vector) != self.dimension:
                raise ValueError(
                    f"OpenAI returned {len(vector)} dimensions; expected {self.dimension}."
                )
        return vectors

    @timed("embedding.dense")
    def embed_text(self, text: str) -> List[float]:
        """Generate an embedding for one text string; identical texts share one API request."""
        self._ensure_ready()
        if self._cache_size <= 0:
            return self._embed_many([text])[0]
        key = f"{self.model_name}|{self.dimension}|{text}"
        while True:
            with self._cache_lock:
                cached = self._cache.get(key)
                if cached is not None:
                    self._cache.move_to_end(key)
                    return list(cached)
                waiting = self._inflight.get(key)
                if waiting is None:
                    self._inflight[key] = threading.Event()
                    break
            waiting.wait(timeout=self.timeout)
        try:
            vector = self._embed_many([text])[0]
            with self._cache_lock:
                self._cache[key] = vector
                while len(self._cache) > self._cache_size:
                    self._cache.popitem(last=False)
            return list(vector)
        finally:
            with self._cache_lock:
                self._inflight.pop(key).set()

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Generate embeddings for multiple texts, MAX_BATCH_SIZE per API request."""
        self._ensure_ready()
        vectors: List[List[float]] = []
        for start in range(0, len(texts), MAX_BATCH_SIZE):
            vectors.extend(self._embed_many(texts[start:start + MAX_BATCH_SIZE]))
        return vectors

    def _ensure_ready(self) -> None:
        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY is not configured.")
        if self._disabled:
            raise RuntimeError(
                "OpenAI embedding is disabled after an HTTP 401/403 response."
            )
