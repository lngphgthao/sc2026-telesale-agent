"""Local BGE-M3 dense embeddings.

Used when ``RAG_EMBEDDER=bge``, or as the query fallback when ``RAG_BGE_FALLBACK=1``
and OpenAI embeddings are unavailable. Vectors are 1024-d and only match a
``dense_bge`` vector indexed with the same model.
On a 4 GB GPU the model runs in FP16 (about 1.2 GB) and keeps batches small.
"""
from __future__ import annotations

import os
import threading
import time
from vectoriis.paths import REPO_ROOT
from pathlib import Path
from typing import List, Optional

DEFAULT_MODEL = "BAAI/bge-m3"
DEFAULT_DIMENSION = 1024
VECTOR_NAME = "dense_bge"
# FP16 safetensors copy made by scripts/prepare_bge_fp16.py: same weights, much less RAM to load.
LOCAL_FP16 = REPO_ROOT / ".models" / "bge-m3-fp16"


class BgeM3DenseEmbedder:
    name = "bge-m3"
    vector_name = VECTOR_NAME

    def __init__(self, model_name: Optional[str] = None, device: Optional[str] = None,
                 batch_size: Optional[int] = None, max_length: Optional[int] = None):
        self.model_name = model_name or os.getenv("BGE_M3_MODEL", DEFAULT_MODEL)
        self.device = device or os.getenv("BGE_M3_DEVICE") or None
        # torch has no "gpu" device type.
        if self.device and self.device.strip().lower().startswith("gpu"):
            self.device = "cuda" + self.device.strip()[3:]
        self.batch_size = batch_size or int(os.getenv("BGE_M3_BATCH_SIZE", "8"))
        self.max_length = max_length or int(os.getenv("BGE_M3_MAX_LENGTH", "512"))
        self.dimension = DEFAULT_DIMENSION
        self._model = None
        self._lock = threading.Lock()
        self._encode_lock = threading.Lock()
        self.last_used = 0.0

    def _load(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    import torch
                    from sentence_transformers import SentenceTransformer

                    device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
                    # Load the weights straight into FP16 on CUDA: an FP32 copy (2.3 GB) does not fit
                    # beside the desktop on a 4 GB card.
                    kwargs = {"torch_dtype": torch.float16} if device.startswith("cuda") else {}
                    source = self.model_name
                    if source == DEFAULT_MODEL and device.startswith("cuda") and (LOCAL_FP16 / "model.safetensors").is_file():
                        source = str(LOCAL_FP16)
                    model = SentenceTransformer(source, device=device, model_kwargs=kwargs)
                    model.max_seq_length = self.max_length
                    self._model = model
        return self._model

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        model = self._load()
        with self._encode_lock:
            vectors = model.encode(
                list(texts), batch_size=self.batch_size, normalize_embeddings=True,
                convert_to_numpy=True, show_progress_bar=False,
            )
            self.last_used = time.monotonic()
        return [[float(x) for x in row] for row in vectors]

    def embed_text(self, text: str) -> List[float]:
        return self.embed_batch([text])[0]


def primary_is_bge() -> bool:
    """RAG_EMBEDDER=bge makes BGE-M3 the only query and index embedder; OpenAI is not called."""
    return os.getenv("RAG_EMBEDDER", "openai").strip().lower() in {"bge", "bge-m3", "bge_m3"}


def enabled() -> bool:
    """Index and use `dense_bge` vectors: as the primary model, or as the Gemini fallback (RAG_BGE_FALLBACK=1)."""
    return primary_is_bge() or os.getenv("RAG_BGE_FALLBACK", "0").strip().lower() in {"1", "true", "yes", "on"}


IDLE_BEFORE_NUDGE_SECONDS = 1.5


def nudge() -> None:
    """Wake an idle GPU in the background before a search needs it.

    A laptop GPU lowers its clock within seconds of idling: the first query embedding of a turn
    then took about 0.9 s instead of 0.07 s. Called when a turn starts and when the planner starts,
    one model call ahead of the tools. Never blocks; does nothing before the model is loaded."""
    embedder = _shared
    if (embedder is None or embedder._model is None or not str(embedder._model.device).startswith("cuda")
            or time.monotonic() - embedder.last_used < IDLE_BEFORE_NUDGE_SECONDS):
        return
    embedder.last_used = time.monotonic()
    threading.Thread(target=embedder.embed_text, args=(".",), daemon=True).start()


def warm() -> None:
    """Load the model and run one query so the first customer turn does not pay for it."""
    embedder = shared_bge()
    embedder.embed_text("khởi động")


_shared: Optional[BgeM3DenseEmbedder] = None
_shared_lock = threading.Lock()


def shared_bge() -> BgeM3DenseEmbedder:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = BgeM3DenseEmbedder()
        return _shared
