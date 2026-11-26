"""BGE-M3 is loaded at startup both as primary embedder and as the OpenAI fallback."""
import pytest

from src.api.main import warm_local_embedder
from src.services import bge_embedder


@pytest.mark.parametrize("embedder, fallback, loads", [
    ("openai", "0", False), ("openai", "1", True), ("bge", "0", True),
])
def test_startup_warmup_follows_the_embedder_settings(monkeypatch, embedder, fallback, loads):
    calls = []
    monkeypatch.setenv("RAG_EMBEDDER", embedder)
    monkeypatch.setenv("RAG_BGE_FALLBACK", fallback)
    monkeypatch.setattr(bge_embedder, "warm", lambda: calls.append(1))
    warm_local_embedder()
    assert bool(calls) is loads


def test_a_missing_model_does_not_stop_startup(monkeypatch):
    monkeypatch.setenv("RAG_BGE_FALLBACK", "1")
    monkeypatch.setattr(bge_embedder, "warm", lambda: (_ for _ in ()).throw(OSError("no weights")))
    warm_local_embedder()
