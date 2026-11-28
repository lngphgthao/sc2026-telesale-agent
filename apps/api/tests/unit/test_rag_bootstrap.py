"""Bootstrap against real in-memory Qdrant and BM25, without embedding APIs."""
import json
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient

from vectoriis.modules.knowledge.rag import index_manifest, ingest
from vectoriis.integrations.qdrant.vector_store import QdrantVectorStore


class Embedder:
    model_name = "test-embedding"
    dimension = 3

    def __init__(self):
        self.calls = 0

    def embed_batch(self, texts):
        self.calls += 1
        return [[1.0, 0.0, 0.0] for _ in texts]


@pytest.fixture
def index(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_EMBEDDING_MODEL", "test-embedding")
    monkeypatch.setenv("OPENAI_EMBEDDING_DIMENSION", "3")
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-real-key")
    monkeypatch.setenv("RAG_COLLECTION_PREFIX", "")
    store = object.__new__(QdrantVectorStore)
    store.client = QdrantClient(":memory:")
    records = [{"key": "faq::1", "index_text": "shipping delivery policy", "payload": {"text": "delivery"}}]
    embedder = Embedder()
    yield tmp_path, store, records, embedder
    store.close()


def build(index, **kwargs):
    root, store, records, embedder = index
    return ingest.ingest_collection("policies", records, store, embedder, "test", root=root, **kwargs)


def test_relocated_legacy_manifest_uses_current_index_root(tmp_path):
    entry = {"collection": "kb_policies_v3", "bm25_dir": "D:\\old-machine\\bm25\\kb_policies_v3"}
    (tmp_path / "manifest.json").write_text(json.dumps({"collections": {"policies": entry}}))
    restored = index_manifest.read_manifest(tmp_path)["collections"]["policies"]
    assert restored["bm25_dir"] == str(tmp_path / "bm25" / "kb_policies_v3")


def test_healthy_index_is_reused_and_manifest_is_portable(index):
    root, store, _, embedder = index
    assert build(index)["status"] == "indexed"
    calls = embedder.calls
    assert build(index)["status"] == "unchanged"
    assert embedder.calls == calls
    raw = json.loads((root / "manifest.json").read_text())
    assert raw["collections"]["policies"]["bm25_dir"] == "bm25/kb_policies_v1"


@pytest.mark.parametrize("damage", ["collection", "alias", "count", "bm25"])
def test_same_corpus_repairs_missing_or_damaged_index(index, damage):
    root, store, _, _ = index
    build(index)
    if damage == "collection":
        store.client.delete_collection("kb_policies_v1")
    elif damage == "alias":
        from qdrant_client import models
        store.client.update_collection_aliases(change_aliases_operations=[
            models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name="policies"))])
    elif damage == "count":
        from vectoriis.integrations.qdrant.vector_store import get_deterministic_uuid
        store.client.delete("kb_policies_v1", [get_deterministic_uuid("policies::faq::1")])
    else:
        (root / "bm25/kb_policies_v1/vocab.index.json").write_text("not json")
    assert build(index)["status"] == "indexed"
    assert store.resolve_alias("policies") == "kb_policies_v2"


def test_model_change_rebuilds_and_does_not_reuse_old_embeddings(index, monkeypatch):
    _, store, _, embedder = index
    build(index)
    calls = embedder.calls
    monkeypatch.setenv("OPENAI_EMBEDDING_MODEL", "different-model")
    embedder.model_name = "different-model"
    assert build(index)["status"] == "indexed"
    assert embedder.calls > calls
    assert store.resolve_alias("policies") == "kb_policies_v2"


def test_force_rebuild_keeps_live_collection_when_manifest_is_lost(index):
    root, store, _, _ = index
    build(index)
    (root / "manifest.json").unlink()
    assert build(index, force=True)["collection_name"] != "kb_policies_v1"
    assert store.client.count("kb_policies_v1", exact=True).count == 1


def test_rejected_rebuild_does_not_publish_or_replace_manifest(index):
    root, store, _, _ = index
    build(index)
    before = (root / "manifest.json").read_bytes()
    assert build(index, force=True, validate=lambda *_: {"ok": False})["status"] == "rejected"
    assert store.resolve_alias("policies") == "kb_policies_v1"
    assert (root / "manifest.json").read_bytes() == before


def test_manifest_write_failure_restores_previous_alias(index, monkeypatch):
    root, store, _, _ = index
    build(index)
    before = (root / "manifest.json").read_bytes()

    def failed_write(*args):
        raise OSError("simulated disk error")

    monkeypatch.setattr(index_manifest, "write_manifest", failed_write)
    with pytest.raises(OSError, match="simulated disk error"):
        build(index, force=True)
    assert store.resolve_alias("policies") == "kb_policies_v1"
    assert (root / "manifest.json").read_bytes() == before


def test_bge_only_readiness_does_not_require_openai_key(index, monkeypatch):
    from vectoriis.api.routers import health
    from vectoriis.integrations.embeddings import bge_embedder

    root, store, _, _ = index
    monkeypatch.setenv("RAG_EMBEDDER", "bge")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    bge = SimpleNamespace(name="bge-m3", model_name="BAAI/bge-m3", dimension=1024,
                          max_length=512, batch_size=8, vector_name="dense_bge",
                          embed_batch=lambda texts: [[1.0] + [0.0] * 1023 for _ in texts])
    monkeypatch.setattr(bge_embedder, "shared_bge", lambda: bge)
    def no_openai(*args):
        raise AssertionError("BGE indexing must never call OpenAI embeddings")
    monkeypatch.setattr(index[3], "embed_batch", no_openai)
    build(index)
    monkeypatch.setenv("RAG_INDEX_DIR", str(root))
    monkeypatch.setattr("vectoriis.bootstrap.get_shared_connections", lambda: SimpleNamespace(vector_store=store))
    # Readiness needs all three logical collections.
    for logical in ("products", "internal"):
        ingest.ingest_collection(logical, index[2], store, index[3], "test", root=root)
    assert health.rag_readiness()["ready"] is True
