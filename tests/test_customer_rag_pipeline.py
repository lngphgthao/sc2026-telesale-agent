"""Real Qdrant filtering for the shared customer/benchmark retrieval pipeline."""
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient, models

from vectoriis.integrations.qdrant.vector_store import QdrantVectorStore
from vectoriis.modules.knowledge.rag.retrieval import RagRetriever
from vectoriis.modules.knowledge.rag.question_pipeline import retrieve_sections


@pytest.fixture
def customer_index(monkeypatch):
    store = object.__new__(QdrantVectorStore)
    store.client = QdrantClient(":memory:")
    store.create_model_collection("policies", {"dense_bge": 2})
    payloads = [
        ("VC-01", "customer", True, 20261001, 99999999, "giao hàng mất bao lâu"),
        ("DT-01", "customer", True, 20261001, 99999999, "đổi trả hàng như thế nào"),
        ("DT-OLD-01", "expired", False, 20260101, 20261001, "đổi trả chính sách cũ"),
        ("NB-01", "internal", True, 20260101, 99999999, "giá nhập nội bộ"),
        ("PB-01", "agent", True, 20260101, 99999999, "hướng dẫn nhân viên"),
    ]
    store.client.upsert("policies", [models.PointStruct(
        id=i, vector={"dense_bge": [1.0, 0.1 * i],
                      "sparse": models.SparseVector(indices=[1], values=[1.0])},
        payload={"chunk_id": sid, "section_id": sid, "visibility": visibility,
                 "is_active": active, "eff_from_n": start, "eff_to_n": end,
                 "embedding_text": text},
    ) for i, (sid, visibility, active, start, end, text) in enumerate(payloads, 1)])
    retriever = RagRetriever(store=store, embedder=SimpleNamespace(
        embed_query=lambda _: ([1.0, 0.0], "bge-m3")))
    monkeypatch.setattr(retriever, "_sparse_for", lambda _: SimpleNamespace(
        encode_query=lambda _: {"indices": [1], "values": [1.0]}))
    calls = []
    original = store.client.query_points

    def query_points(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    monkeypatch.setattr(store.client, "query_points", query_points)
    yield retriever, calls
    store.client.close()


@pytest.mark.parametrize("query,on,expected", [
    ("Giao hàng mất bao lâu và đổi trả hàng như thế nào", None, {"VC-01", "DT-01"}),
    ("Chính sách cũ giao hàng và đổi trả hàng như thế nào", None,
     {"VC-01", "DT-01", "DT-OLD-01"}),
    ("Giao hàng mất bao lâu và đổi trả hàng như thế nào", "2026-09-15", {"DT-OLD-01"}),
    ("Giao hàng mất bao lâu và đổi trả hàng như thế nào", "2026-10-01", {"VC-01", "DT-01"}),
])
def test_all_clause_searches_preserve_customer_scope_and_effective_date(customer_index, query, on, expected):
    retriever, calls = customer_index
    result = retriever.retrieve_policies(query, on=on, collection="policies", bm25_dir="unused")
    assert result["status"] == "ok"
    assert result["embedder"] == "bge-m3"
    assert {doc["id"] for doc in result["retrieved"]} == expected
    # Main query and two clauses, each with hybrid and dense reranking searches.
    assert len(calls) == 6
    assert all(call["collection_name"] == "policies" for call in calls)
    assert all(call["query_filter"] is not None for call in calls)


def test_clause_retrieval_reserves_evidence_for_both_intents_and_merges_sections():
    calls = []

    def search(query, limit):
        calls.append((query, limit))
        if query == "Giao hàng mất bao lâu":
            return [{"chunk_id": "VC-01#1", "embedding_text": "giao trong 3 ngày"}]
        if query == "đổi trả hàng như thế nào":
            return [{"chunk_id": "DT-01", "embedding_text": "đổi trong 7 ngày"}]
        return [{"chunk_id": "VC-01#2", "embedding_text": "phí giao 30000"}]

    docs = retrieve_sections("Giao hàng mất bao lâu và đổi trả hàng như thế nào", search)
    assert len(calls) == 3
    assert [doc["chunk_id"] for doc in docs] == ["VC-01#1", "DT-01"]
    assert "phí giao 30000" in docs[0]["embedding_text"]


def test_unavailable_embedding_returns_degraded_without_evidence(customer_index, monkeypatch):
    from vectoriis.integrations.embeddings.embedding_guard import EmbeddingUnavailable
    retriever, _ = customer_index

    def fail(_):
        raise EmbeddingUnavailable("offline")

    monkeypatch.setattr(retriever.embedder, "embed_query", fail)
    result = retriever.retrieve_policies("đổi trả", collection="policies", bm25_dir="unused")
    assert result["degraded"] is True
    assert result["retrieved"] == []
