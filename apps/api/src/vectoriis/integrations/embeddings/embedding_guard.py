"""Query embedding with a circuit breaker around OpenAI.

A quota error, timeout or other failure opens the breaker, so the next calls fail at once
instead of spending the turn budget on a service that is not answering. Retrieval turns that
failure into a `degraded` result.
"""

import logging
import math
import os
import time
from typing import Any, Callable, List, Optional, Tuple

logger = logging.getLogger(__name__)

DEFAULT_COOLDOWN_SECONDS = 300.0


class EmbeddingUnavailable(RuntimeError):
    """The embedder failed, or its breaker is open."""


class GuardedEmbedder:
    """`embedder` exposes `.name` and `.embed_text`."""

    def __init__(
        self,
        embedder: Any,
        cooldown_seconds: Optional[float] = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.embedder = embedder
        self.cooldown = float(
            cooldown_seconds
            if cooldown_seconds is not None
            else os.getenv("RAG_EMBEDDING_COOLDOWN_SECONDS", str(DEFAULT_COOLDOWN_SECONDS))
        )
        self._clock = clock
        self._open_until = 0.0

    @property
    def name(self) -> str:
        return getattr(self.embedder, "name", "embedder")

    def available(self) -> bool:
        return self._clock() >= self._open_until

    def embed_query(self, text: str) -> Tuple[List[float], str]:
        """Return (vector, embedder name) for one query."""
        if not self.available():
            raise EmbeddingUnavailable("embedder breaker is open")
        try:
            return self.embedder.embed_text(text), self.name
        except Exception as exc:  # quota, timeout, 403, network
            # An HTTP 403 disables the embedding client for good; keep the breaker open with it.
            permanent = bool(getattr(self.embedder, "_disabled", False))
            self._open_until = math.inf if permanent else self._clock() + self.cooldown
            logger.warning("embedding failed (%s); breaker open", type(exc).__name__)
            raise EmbeddingUnavailable(f"embedding failed ({type(exc).__name__})") from None


class FallbackEmbedder:
    """OpenAI first; when its breaker is open or it fails, the local model answers the query.

    The returned name tells the caller which named vector in the collection to search."""

    def __init__(self, primary: GuardedEmbedder, secondary: Optional[GuardedEmbedder] = None):
        self.primary = primary
        self.secondary = secondary

    @property
    def name(self) -> str:
        return self.primary.name

    def available(self) -> bool:
        return self.primary.available() or bool(self.secondary and self.secondary.available())

    def embed_query(self, text: str) -> Tuple[List[float], str]:
        try:
            return self.primary.embed_query(text)
        except EmbeddingUnavailable:
            if self.secondary is None:
                raise
            logger.warning("OpenAI embedding unavailable; using the local fallback model")
            return self.secondary.embed_query(text)


def default_embedder(interactive: bool = True):
    """OpenAI with one attempt inside a turn, so a quota error is reported at once.

    With RAG_BGE_FALLBACK=1 a local BGE-M3 model answers when OpenAI is rate limited."""
    from vectoriis.integrations.embeddings.bge_embedder import enabled, primary_is_bge, shared_bge
    from vectoriis.integrations.embeddings.openai_embedder import OpenAIDenseEmbedder

    if primary_is_bge():
        return GuardedEmbedder(shared_bge(), cooldown_seconds=60.0)
    primary = GuardedEmbedder(OpenAIDenseEmbedder(max_attempts=1 if interactive else None))
    if not enabled():
        return primary
    return FallbackEmbedder(primary, GuardedEmbedder(shared_bge(), cooldown_seconds=60.0))
