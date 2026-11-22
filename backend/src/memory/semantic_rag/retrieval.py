"""Question-level retrieval over the versioned Qdrant collections (`combo-x1`).

Dense vector: OpenAI. Sparse
vector: BM25S, always loaded strictly so a missing artifact is an error rather
than a silent dense-only search.
"""
import logging
import os
from typing import Any, Dict, List, Optional

from qdrant_client import models

from src.graph.timing import timed
from src.memory.semantic_rag import index_manifest
from src.memory.semantic_rag.rag_ranking import (
    drop_expired, keep_sections, mentions_old_policy, section_docs, section_id_of, xref_slots,
)
from src.services.bm25s_embedder import BM25SparseEmbedder
from src.services.embedding_guard import EmbeddingUnavailable, GuardedEmbedder

logger = logging.getLogger(__name__)

DENSE = "dense"


def _env_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if value > 0 else default


# Chunks kept after RRF, and the per-branch prefetch multiple (see docs/rag-architecture.md).
POOL = _env_int("RAG_POLICY_POOL", 30)
PREFETCH_FACTOR = _env_int("RAG_PREFETCH_FACTOR", 5)


class RagIndexError(RuntimeError):
    """The index is missing or does not match the manifest."""


def _match_any(key: str, values: List[str]) -> models.FieldCondition:
    return models.FieldCondition(key=key, match=models.MatchAny(any=values))


def _match(key: str, value: Any) -> models.FieldCondition:
    return models.FieldCondition(key=key, match=models.MatchValue(value=value))


def policy_filter(query: str, on: Optional[str]) -> models.Filter:
    """Customer-visible sections. With a date, only the version in force that day."""
    must: List[Any] = []
    if on:
        day = int(str(on)[:10].replace("-", ""))
        must += [
            models.FieldCondition(key="eff_from_n", range=models.Range(lte=day)),
            models.FieldCondition(key="eff_to_n", range=models.Range(gt=day)),
            _match_any("visibility", ["customer", "expired"]),
        ]
    elif mentions_old_policy(query):
        must.append(_match_any("visibility", ["customer", "expired"]))
    else:
        must += [_match("visibility", "customer"), _match("is_active", True)]
    return models.Filter(must=must)


def _eligible(payload: Dict[str, Any], query: str, on: Optional[str]) -> bool:
    """Python mirror of `policy_filter` for payloads fetched by id."""
    visibility = payload.get("visibility")
    if on:
        day = int(str(on)[:10].replace("-", ""))
        return (visibility in ("customer", "expired")
                and payload.get("eff_from_n", 0) <= day < payload.get("eff_to_n", 99999999))
    if mentions_old_policy(query):
        return visibility in ("customer", "expired")
    return visibility == "customer" and bool(payload.get("is_active", True))


class RagRetriever:
    def __init__(self, store: Any = None, embedder: Optional[GuardedEmbedder] = None, root=None):
        if store is None:
            from src.config import get_shared_connections
            store = get_shared_connections().vector_store
        if embedder is None:
            from src.services.embedding_guard import default_embedder
            embedder = default_embedder()
        self.store = store
        self.embedder = embedder
        self.root = root
        self._sparse: Dict[str, BM25SparseEmbedder] = {}

    # -- index lookup ---------------------------------------------------
    def _entry(self, logical: str) -> Dict[str, Any]:
        entry = index_manifest.read_manifest(self.root).get("collections", {}).get(logical)
        if not entry:
            raise RagIndexError(f"no '{logical}' index in the manifest; run the ingest CLI")
        return entry

    def _sparse_for(self, bm25_dir: str) -> BM25SparseEmbedder:
        if bm25_dir not in self._sparse:
            try:
                self._sparse[bm25_dir] = BM25SparseEmbedder(index_dir=bm25_dir, strict=True)
            except Exception as exc:
                raise RagIndexError(f"BM25 index unavailable ({type(exc).__name__})") from None
        return self._sparse[bm25_dir]

    @timed("retrieval.search")
    def _search(self, logical: str, query: str, top_k: int, query_filter: models.Filter,
                collection: Optional[str] = None, bm25_dir: Optional[str] = None):
        entry = None if collection else self._entry(logical)
        target = collection or index_manifest.alias_name(logical)
        sparse = self._sparse_for(bm25_dir or entry["bm25_dir"])
        vector, model = self.embedder.embed_query(query)
        dense_name = DENSE
        if model == "bge-m3":
            dense_name = "dense_bge"
            if not self._has_vector(target, dense_name):
                raise EmbeddingUnavailable("collection has no dense_bge vector; re-run the ingest CLI with RAG_BGE_FALLBACK=1")
        docs = self.store.search_named(
            target, dense_name, vector, sparse.encode_query(query), top_k, query_filter,
            prefetch_factor=PREFETCH_FACTOR)
        return docs, model

    def _has_vector(self, target: str, vector_name: str) -> bool:
        """Whether the live collection was indexed with this named dense vector (cached per target)."""
        cache = self.__dict__.setdefault("_vector_names", {})
        if target not in cache:
            try:
                params = self.store.client.get_collection(target).config.params.vectors
                cache[target] = set(params) if isinstance(params, dict) else set()
            except Exception:
                return False
        return vector_name in cache[target]

    # -- policies -------------------------------------------------------
    def _policy_section(self, section_id: str, collection: Optional[str] = None,
                        query: str = "", on: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Fetch a cited section if the customer may hear it under the same rules as a search hit."""
        target = collection or index_manifest.alias_name("policies")
        rows = self.store.payloads_by_field(target, "section_id", section_id, limit=4)
        rows = [r for r in rows if _eligible(r, query, on)]
        if not rows:
            return None
        merged = dict(rows[0])
        merged["embedding_text"] = "\n".join(dict.fromkeys(str(r.get("embedding_text") or "") for r in rows))
        return merged

    def retrieve_policies(self, query: str, on: Optional[str] = None, k: int = 5, pool: int = POOL,
                          collection: Optional[str] = None, bm25_dir: Optional[str] = None) -> Dict[str, Any]:
        """Return the `combo-x1` top-k sections for one customer question."""
        try:
            docs, model = self._search("policies", query, pool, policy_filter(query, on), collection, bm25_dir)
            docs = section_docs(docs)
            if not on:  # a pinned date already chose the version in force; only an undated search drops expired
                docs = drop_expired(query, docs)
            kept = keep_sections(docs, k)
            final = xref_slots(kept, lambda sid: self._policy_section(sid, collection, query, on), slots=1, limit=k) if kept else []
        except (EmbeddingUnavailable, RagIndexError) as exc:
            logger.warning("policy retrieval degraded: %s", exc)
            return {"status": "degraded", "degraded": True, "error": type(exc).__name__, "retrieved": [], "embedder": None}
        except (TypeError, AttributeError, KeyError, ValueError):
            raise
        except Exception as exc:
            logger.warning("policy retrieval failed: %s", type(exc).__name__)
            return {"status": "degraded", "degraded": True, "error": type(exc).__name__, "retrieved": [], "embedder": None}
        retrieved = [
            {"id": section_id_of(doc), "rank": rank, "score": doc.get("_score"),
             "topic": doc.get("topic"), "text": doc.get("embedding_text")}
            for rank, doc in enumerate(final, 1)
        ]
        return {"status": "ok" if retrieved else "no_evidence", "degraded": False,
                "embedder": model, "retrieved": retrieved}

    # -- products -------------------------------------------------------
    def retrieve_products(self, query: str, top_k: int = POOL, category: Optional[str] = None) -> List[Dict[str, Any]]:
        """Shortlist products; raises on failure so the caller can mark `degraded`."""
        must: List[Any] = []
        if category:
            must.append(_match("category", category))
        docs, _ = self._search("products", query, top_k, models.Filter(must=must or None))
        return docs


class _ProductStoreView:
    """Maps the legacy 'products' collection name onto the versioned alias."""

    def __init__(self, store: Any):
        self._store = store

    def payloads_by_field(self, collection_name: str, field: str, value: str, limit: int = 6):
        name = index_manifest.alias_name(collection_name) if collection_name in ("products", "policies") else collection_name
        return self._store.payloads_by_field(name, field, value, limit=limit)


class RagCatalogEngine:
    """Drop-in for HybridSearchEngine inside catalog.search and policy.lookup."""

    def __init__(self, retriever: Optional[RagRetriever] = None):
        self.retriever = retriever or RagRetriever()
        self.vector_store = _ProductStoreView(self.retriever.store)

    def search_products(self, query: str, top_k: int = 4, category: Optional[str] = None, **_unused) -> List[Dict[str, Any]]:
        return self.retriever.retrieve_products(query, top_k=top_k, category=category)

    def search_policies(self, query: str, top_k: int = 2, *, topic: Optional[str] = None,
                        source_file: Optional[str] = None, customer_only: bool = True,
                        scope: Optional[str] = None) -> List[Dict[str, Any]]:
        """Raw payloads for policy.lookup's older helpers (same shape HybridSearchEngine returned).

        Agent notes (changelog, playbook) come from the `internal` collection; internal-only
        sections (NB-*, staff rules) are never returned.
        """
        must: List[Any] = []
        if topic:
            must.append(_match("topic", topic))
        if source_file:
            must.append(_match("source_file", source_file))
            logical = "policies"
        elif customer_only:
            logical = "policies"
            must += [_match("visibility", "customer"), _match("is_active", True)]
        else:
            logical = "internal"
            must.append(_match("visibility", "agent"))
        docs, _ = self.retriever._search(logical, query, max(top_k, 1), models.Filter(must=must or None))
        return docs
