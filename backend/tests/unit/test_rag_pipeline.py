"""RAG pipeline: embedding fallback, ranking rules, ingest and combo-x1 retrieval.

Everything runs offline: in-memory Qdrant, hashed bag-of-words embedders, tmp_path.
"""
import hashlib
import math
import re
import shutil

import pytest
from qdrant_client import QdrantClient

from src.memory.semantic_rag import index_manifest
from src.memory.semantic_rag.ingest import ingest_collection
from src.memory.semantic_rag.rag_ranking import drop_expired, keep_sections, xref_slots
from src.memory.semantic_rag.retrieval import RagRetriever
from src.memory.semantic_rag.sources import load_products, policy_records, product_records
from src.services.embedding_guard import EmbeddingUnavailable, GuardedEmbedder
from src.services.openai_embedder import OpenAIQuotaError
from src.services.vector_store import QdrantVectorStore


class FakeEmbedder:
    def __init__(self, name, dim, fail=None):
        self.name, self.dim, self.fail, self.calls = name, dim, fail, 0

    def _vec(self, text):
        vec = [0.0] * self.dim
        for token in re.findall(r"\w+", text.lower()):
            vec[int(hashlib.md5(token.encode()).hexdigest(), 16) % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_text(self, text):
        self.calls += 1
        if self.fail:
            raise self.fail
        return self._vec(text)

    def embed_batch(self, texts):
        self.calls += 1
        if self.fail:
            raise self.fail
        return [self._vec(t) for t in texts]


def make_store():
    store = QdrantVectorStore.__new__(QdrantVectorStore)
    store.client = QdrantClient(":memory:")
    return store


# --- embedding guard ------------------------------------------------------

def test_guard_opens_its_breaker_after_a_failure_and_closes_it_after_the_cooldown():
    now = [0.0]
    embedder = FakeEmbedder("openai", 1536, fail=OpenAIQuotaError("429"))
    guard = GuardedEmbedder(embedder, cooldown_seconds=300, clock=lambda: now[0])

    with pytest.raises(EmbeddingUnavailable):
        guard.embed_query("đổi size")
    assert embedder.calls == 1

    with pytest.raises(EmbeddingUnavailable):
        guard.embed_query("lần hai")  # breaker open: the embedder is not called again
    assert embedder.calls == 1

    now[0] = 301.0
    embedder.fail = None
    vector, model = guard.embed_query("sau cooldown")
    assert model == "openai" and len(vector) == 1536


def test_guard_stays_open_for_good_after_a_disabled_embedder():
    embedder = FakeEmbedder("openai", 1536, fail=RuntimeError("403"))
    embedder._disabled = True
    now = [0.0]
    guard = GuardedEmbedder(embedder, cooldown_seconds=1, clock=lambda: now[0])
    with pytest.raises(EmbeddingUnavailable):
        guard.embed_query("q")
    now[0] = 10_000.0
    assert not guard.available()


# --- ranking rules -------------------------------------------------------

def doc(sid, text="", visibility="customer", xrefs=None):
    return {"chunk_id": sid, "section_id": sid, "embedding_text": text or sid, "visibility": visibility,
            "xrefs": xrefs or []}


def test_keep_sections_merges_chunks_of_one_section():
    kept = keep_sections([doc("AA-01", "one"), doc("AA-01", "two"), doc("BB-01")], 5)
    assert [d["section_id"] for d in kept] == ["AA-01", "BB-01"]
    assert "one" in kept[0]["embedding_text"] and "two" in kept[0]["embedding_text"]


def test_drop_expired_unless_query_names_the_old_policy():
    docs = [doc("DT-OLD-01", visibility="expired"), doc("DT-01")]
    assert [d["section_id"] for d in drop_expired("đổi trả mấy ngày", docs)] == ["DT-01"]
    assert len(drop_expired("chính sách cũ đổi trả", docs)) == 2


def test_xref_slot_keeps_four_by_rank_and_fills_the_fifth_with_a_cited_section():
    kept = [doc("AA-01", xrefs=["KM-09"]), doc("AA-02"), doc("AA-03"), doc("AA-04"), doc("AA-05")]
    result = xref_slots(kept, lambda sid: doc(sid), slots=1, limit=5)
    assert [d["section_id"] for d in result] == ["AA-01", "AA-02", "AA-03", "AA-04", "KM-09"]


def test_xref_slot_ignores_refs_that_are_missing_or_already_kept():
    kept = [doc("AA-01", xrefs=["AA-02", "NB-01"]), doc("AA-02"), doc("AA-03"), doc("AA-04"), doc("AA-05")]
    result = xref_slots(kept, lambda sid: None, slots=1, limit=5)
    assert [d["section_id"] for d in result] == ["AA-01", "AA-02", "AA-03", "AA-04", "AA-05"]


# --- sources -------------------------------------------------------------

def test_internal_and_agent_sections_never_enter_the_customer_collection():
    records = policy_records()
    customer_ids = {r["payload"]["section_id"] for r in records["policies"]}
    internal_ids = {r["payload"]["section_id"] for r in records["internal"]}
    assert "NB-01" in internal_ids
    assert not any(i.startswith(("NB-", "NQ-", "PB-", "CL-")) for i in customer_ids)
    assert {r["payload"]["visibility"] for r in records["policies"]} <= {"customer", "expired"}


def test_policy_records_carry_version_window_and_xrefs():
    by_id = {r["payload"]["section_id"]: r["payload"] for r in policy_records()["policies"]}
    assert by_id["DT-OLD-01"]["eff_to_n"] == 20261001 and by_id["DT-01"]["eff_from_n"] == 20261001
    assert all(isinstance(p["xrefs"], list) for p in by_id.values())


def test_product_records_hold_no_price_or_stock():
    products, source = load_products("json")
    records = product_records(products)
    assert source == "json" and len(records) >= len(products)
    for record in records:
        assert "list_price_vnd" not in record["payload"] and "stock" not in record["payload"]
        assert all("price_delta_vnd" not in v and "stock" not in v for v in record["payload"].get("variants", []))


# --- ingest + retrieval --------------------------------------------------

@pytest.fixture()
def indexed(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_INDEX_DIR", str(tmp_path))
    store = make_store()
    openai = FakeEmbedder("openai", 1536)
    records = policy_records()
    results = {
        name: ingest_collection(name, records[name], store, openai, "policy-files",
                                root=tmp_path)
        for name in ("policies", "internal")
    }
    return store, openai, tmp_path, results


def test_ingest_builds_versioned_collection_alias_and_manifest(indexed):
    store, _, root, results = indexed
    assert results["policies"]["status"] == "indexed" and results["policies"]["version"] == 1
    assert store.resolve_alias("policies") == "kb_policies_v1"
    assert store.client.count("policies", exact=True).count == 79
    entry = index_manifest.read_manifest(root)["collections"]["policies"]
    assert entry["embedding_model"] == "openai" and entry["count"] == 79
    assert (root / "bm25" / "kb_policies_v1").is_dir()


def test_second_ingest_with_same_corpus_is_skipped(indexed):
    store, openai, root, _ = indexed
    again = ingest_collection("policies", policy_records()["policies"], store,
                              openai, "policy-files", root=root)
    assert again["status"] == "unchanged"


def test_validation_failure_keeps_the_alias_on_the_old_version(indexed):
    store, openai, root, _ = indexed
    records = policy_records()["policies"]
    records[0] = {**records[0], "index_text": records[0]["index_text"] + " thay đổi"}
    result = ingest_collection("policies", records, store, openai, "policy-files",
                               root=root, validate=lambda logical, collection: {"ok": False})
    assert result["status"] == "rejected"
    assert store.resolve_alias("policies") == "kb_policies_v1"


def test_openai_outage_during_ingest_fails_loudly_and_changes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_INDEX_DIR", str(tmp_path))
    store = make_store()
    broken = FakeEmbedder("openai", 1536, fail=OpenAIQuotaError("429"))
    with pytest.raises(OpenAIQuotaError):
        ingest_collection("policies", policy_records()["policies"], store, broken, "policy-files", root=tmp_path)
    assert store.resolve_alias("policies") is None
    assert index_manifest.read_manifest(tmp_path)["collections"] == {}


def test_retrieve_policies_returns_customer_sections_only(indexed):
    store, openai, root, _ = indexed
    retriever = RagRetriever(store=store, embedder=GuardedEmbedder(openai), root=root)
    result = retriever.retrieve_policies("đổi size giày mất phí không")
    assert result["status"] == "ok" and result["embedder"] == "openai" and not result["degraded"]
    assert 1 <= len(result["retrieved"]) <= 5
    ids = [item["id"] for item in result["retrieved"]]
    assert not any(i.startswith(("NB-", "NQ-", "PB-", "CL-", "DT-OLD")) for i in ids), ids


def test_order_date_selects_the_policy_version_in_force(indexed):
    from src.memory.semantic_rag.retrieval import policy_filter
    store, openai, root, _ = indexed
    retriever = RagRetriever(store=store, embedder=GuardedEmbedder(openai), root=root)

    def section_ids(on):
        docs, _ = retriever._search("policies", "đổi trả mấy ngày", 100, policy_filter("đổi trả mấy ngày", on))
        return {d["section_id"] for d in docs}

    before, after = section_ids("2026-09-01"), section_ids("2026-10-20")
    assert any(i.startswith("DT-OLD") for i in before)
    assert not any(i.startswith("DT-") and "OLD" not in i for i in before)
    assert any(i.startswith("DT-") and "OLD" not in i for i in after)
    assert not any(i.startswith("DT-OLD") for i in after)


def test_missing_bm25_index_degrades_instead_of_going_dense_only(indexed):
    store, openai, root, _ = indexed
    shutil.rmtree(root / "bm25")
    result = RagRetriever(store=store, embedder=GuardedEmbedder(openai), root=root).retrieve_policies("đổi trả")
    assert result["degraded"] and result["retrieved"] == [] and result["error"] == "RagIndexError"


def test_embedder_outage_is_reported_as_degraded(indexed):
    store, _, root, _ = indexed
    guard = GuardedEmbedder(FakeEmbedder("openai", 1536, fail=OpenAIQuotaError("429")))
    result = RagRetriever(store=store, embedder=guard, root=root).retrieve_policies("đổi trả")
    assert result["degraded"] and result["error"] == "EmbeddingUnavailable"


def test_xref_slot_pulls_a_cited_customer_section_through_the_retriever(indexed):
    """A section whose text cites another section brings it into the last slot (real collection lookup)."""
    store, openai, root, _ = indexed
    retriever = RagRetriever(store=store, embedder=GuardedEmbedder(openai), root=root)
    cited = [r["payload"] for r in policy_records()["policies"] if r["payload"]["xrefs"]]
    assert cited, "corpus has no cross references to test with"
    source = cited[0]
    target = source["xrefs"][0]
    found = retriever._policy_section(target)
    assert found is not None and found["section_id"] == target and found["visibility"] == "customer"
    assert retriever._policy_section("NB-01") is None  # internal sections are never fetched as xrefs


def test_golden_validator_scores_only_questions_the_customer_path_may_answer(indexed, tmp_path):
    import json
    from src.memory.semantic_rag.ingest import golden_validator

    store, openai, root, _ = indexed
    retriever = RagRetriever(store=store, embedder=GuardedEmbedder(openai), root=root)
    qa = tmp_path / "qa.json"
    qa.write_text(json.dumps({"questions": [
        {"qid": "A", "type": "single", "question": "đổi size giày", "relevant_chunk_ids": ["DT-03"]},
        {"qid": "B", "type": "restricted", "question": "giá nhập là bao nhiêu", "relevant_chunk_ids": ["NB-01"]},
    ]}), encoding="utf-8")
    customer_ids = {r["payload"]["section_id"] for r in policy_records()["policies"]}
    report = golden_validator(retriever, qa, 0.0, customer_ids)("policies", "kb_policies_v1")
    assert report["n"] == 1  # the NB-01 question is excluded; it lives in the internal collection


def test_cited_sections_obey_the_version_window_and_visibility(indexed):
    store, openai, root, _ = indexed
    retriever = RagRetriever(store=store, embedder=GuardedEmbedder(openai), root=root)
    # DT-01 is the current return window (from 2026-10-01); an order from September must not receive it.
    assert retriever._policy_section("DT-01", query="đổi trả", on="2026-09-01") is None
    assert retriever._policy_section("DT-01", query="đổi trả", on="2026-10-20") is not None
    # The expired section is reachable only when the order date or the question asks for the old rule.
    assert retriever._policy_section("DT-OLD-01", query="đổi trả") is None
    assert retriever._policy_section("DT-OLD-01", query="đổi trả", on="2026-09-01") is not None
    assert retriever._policy_section("DT-OLD-01", query="chính sách cũ") is not None


def test_pinned_order_date_returns_the_old_return_policy_end_to_end(indexed):
    store, openai, root, _ = indexed
    retriever = RagRetriever(store=store, embedder=GuardedEmbedder(openai), root=root)
    old = [i["id"] for i in retriever.retrieve_policies("đổi trả mấy ngày", on="2026-09-01", k=10)["retrieved"]]
    new = [i["id"] for i in retriever.retrieve_policies("đổi trả mấy ngày", on="2026-10-20", k=10)["retrieved"]]
    assert any(i.startswith("DT-OLD") for i in old) and not any(i.startswith("DT-0") for i in old)
    assert any(i.startswith("DT-0") for i in new) and not any(i.startswith("DT-OLD") for i in new)


def test_local_model_answers_when_openai_is_unavailable():
    from src.services.embedding_guard import FallbackEmbedder, GuardedEmbedder

    class Limited:
        name = "openai"

        def embed_text(self, text):
            raise RuntimeError("429")

    class Local:
        name = "bge-m3"

        def embed_text(self, text):
            return [0.5]

    embedder = FallbackEmbedder(GuardedEmbedder(Limited(), cooldown_seconds=60), GuardedEmbedder(Local()))
    assert embedder.embed_query("đổi size") == ([0.5], "bge-m3")
    assert embedder.embed_query("lần hai") == ([0.5], "bge-m3")  # primary breaker open, still answered


def test_bge_query_needs_a_collection_indexed_with_dense_bge():
    import pytest
    from types import SimpleNamespace
    from src.memory.semantic_rag.retrieval import RagRetriever
    from src.services.embedding_guard import EmbeddingUnavailable

    class Embedder:
        def embed_query(self, text):
            return [0.1], "bge-m3"

    def store(names):
        params = SimpleNamespace(vectors={name: object() for name in names})
        client = SimpleNamespace(get_collection=lambda target: SimpleNamespace(config=SimpleNamespace(params=params)))
        return SimpleNamespace(client=client, search_named=lambda *a, **k: [{"id": 1}])

    class Sparse:
        def encode_query(self, text):
            return {"indices": [], "values": []}

    retriever = RagRetriever(store=store(["dense"]), embedder=Embedder())
    retriever._sparse["d"] = Sparse()
    with pytest.raises(EmbeddingUnavailable):
        retriever._search("policies", "q", 3, None, collection="c", bm25_dir="d")
    retriever = RagRetriever(store=store(["dense", "dense_bge"]), embedder=Embedder())
    retriever._sparse["d"] = Sparse()
    assert retriever._search("policies", "q", 3, None, collection="c", bm25_dir="d")[1] == "bge-m3"
