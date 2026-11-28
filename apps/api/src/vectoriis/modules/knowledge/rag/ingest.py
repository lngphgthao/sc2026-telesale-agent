"""Build the Qdrant indexes: policies, products and internal.

    python -m vectoriis.modules.knowledge.rag.ingest --target all [--dry-run] [--min-recall5 95]

Each run writes a new versioned collection (`kb_<name>_v<N>`), validates it, then
moves the alias (`policies`, `products`, `internal`) onto it. The previous version
is kept for rollback. Unchanged corpora are skipped.
"""
import argparse
import hashlib
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from qdrant_client.models import PointStruct, SparseVector

from vectoriis.modules.knowledge.rag import index_manifest
from vectoriis.modules.knowledge.rag.index_manifest import CHUNKER_VERSION
from vectoriis.modules.knowledge.rag.sources import load_products, policy_records, product_records
from vectoriis.integrations.embeddings.bm25s_embedder import BM25SparseEmbedder
from vectoriis.integrations.qdrant.vector_store import get_deterministic_uuid

logger = logging.getLogger(__name__)

DENSE = "dense"
EMBEDDING_MODEL = "openai"
INDEXES = {
    "policies": dict(keyword=("visibility", "topic", "source_file", "policy_id", "section_id"),
                     boolean=("is_active",), integer=("eff_from_n", "eff_to_n")),
    "internal": dict(keyword=("visibility", "topic", "source_file", "policy_id", "section_id")),
    "products": dict(keyword=("category", "sku"), boolean=("is_active",)),
}


class EmbeddingCache:
    """sha256(model | chunker version | text) -> vector, so unchanged chunks are never re-embedded."""

    def __init__(self, root: Path, model: str, identity: str = ""):
        self.path = root / "embed_cache" / f"{model}.json"
        self.items: Dict[str, List[float]] = (
            json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else {}
        )
        self.model = f"{model}|{identity}"

    def key(self, text: str) -> str:
        return hashlib.sha256(f"{self.model}|{CHUNKER_VERSION}|{text}".encode("utf-8")).hexdigest()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items), encoding="utf-8")


def corpus_sha(records: List[Dict[str, Any]]) -> str:
    digest = hashlib.sha256(CHUNKER_VERSION.encode())
    for record in sorted(records, key=lambda r: r["key"]):
        digest.update(record["key"].encode())
        digest.update(record["index_text"].encode())
        digest.update(json.dumps(record["payload"], sort_keys=True, ensure_ascii=False, default=str).encode())
    return digest.hexdigest()


def embed_records(records: List[Dict[str, Any]], embedder: Any, root: Path, batch: int = 32,
                  model: str = EMBEDDING_MODEL) -> List[List[float]]:
    """Dense vectors in record order. Unchanged texts come from the cache; an embedding failure raises."""
    texts = [record["index_text"] for record in records]
    identity = json.dumps({"model": getattr(embedder, "model_name", model),
                           "dimension": getattr(embedder, "dimension", None),
                           "max_length": getattr(embedder, "max_length", None)}, sort_keys=True)
    cache = EmbeddingCache(root, model, identity)
    missing = [t for t in dict.fromkeys(texts) if cache.key(t) not in cache.items]
    try:
        for start in range(0, len(missing), batch):
            chunk = missing[start:start + batch]
            for text, vector in zip(chunk, embedder.embed_batch(chunk)):
                cache.items[cache.key(text)] = vector
    finally:
        cache.save()  # keep what was embedded, so a retry after a quota error resumes
    return [cache.items[cache.key(t)] for t in texts]


def ingest_collection(
    logical: str,
    records: List[Dict[str, Any]],
    store: Any,
    embedder: Any,
    source: str,
    root: Optional[Path] = None,
    validate: Optional[Callable[[str, str], Dict[str, Any]]] = None,
    force: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Index `records` into a new version of `logical` and move its alias."""
    root = root or index_manifest.index_dir()
    manifest = index_manifest.read_manifest(root)
    previous = manifest["collections"].get(logical)
    sha = corpus_sha(records)
    summary: Dict[str, Any] = {"collection": logical, "records": len(records), "corpus_sha": sha, "source": source}

    if (previous and previous["corpus_sha"] == sha and not force
            and not dry_run and index_manifest.collection_is_ready(logical, previous, store, root)):
        return {**summary, "status": "unchanged", "version": previous["version"]}
    if dry_run:
        return {**summary, "status": "dry-run", "would_create_version": (previous["version"] + 1) if previous else 1}

    from vectoriis.integrations.embeddings import bge_embedder
    dense_primary = not bge_embedder.primary_is_bge()
    vectors = embed_records(records, embedder, root) if dense_primary else None
    spec = index_manifest.embedding_config()
    dims = {name: value["dimension"] for name, value in spec.items()}
    bge_vectors = None
    if bge_embedder.enabled():
        # A second named dense vector lets a local model answer queries while OpenAI is rate limited.
        bge = bge_embedder.shared_bge()
        bge_vectors = embed_records(records, bge, root, batch=bge.batch_size, model=bge.name)
        dims[bge.vector_name] = bge.dimension

    # Never overwrite a live or rejected collection when a manifest is stale/lost.
    stem = f"kb_{index_manifest.prefix()}{logical}_v"
    versions = [int(item.name[len(stem):]) for item in store.client.get_collections().collections
                if item.name.startswith(stem) and item.name[len(stem):].isdigit()]
    version = max([int((previous or {}).get("version", 0)), *versions]) + 1
    collection = f"kb_{index_manifest.prefix()}{logical}_v{version}"
    bm25_path = index_manifest.bm25_dir(collection, root)
    sparse = BM25SparseEmbedder()
    sparse_vectors = sparse.fit_corpus([r["index_text"] for r in records], save_dir=str(bm25_path))

    store.create_model_collection(collection, dims)
    # Indexes first: building them over stored points crashed Qdrant 1.15.5 (pinned image is now 1.19.0) on a Windows bind mount.
    store.ensure_payload_indexes(collection, **INDEXES[logical])
    points = []
    for i, record in enumerate(records):
        vector: Dict[str, Any] = {"sparse": SparseVector(**sparse_vectors[i])}
        if vectors is not None:
            vector[DENSE] = vectors[i]
        if bge_vectors is not None:
            vector[bge_embedder.VECTOR_NAME] = bge_vectors[i]
        points.append(PointStruct(id=get_deterministic_uuid(f"{logical}::{record['key']}"),
                                  vector=vector, payload=record["payload"]))
    store.upsert_points(collection, points)
    stored = store.client.count(collection, exact=True).count
    if stored != len(records):
        raise RuntimeError(f"{collection}: stored {stored} points, expected {len(records)}")

    report = validate(logical, collection) if validate else {"ok": True}
    if not report.get("ok"):
        return {**summary, "status": "rejected", "collection_built": collection, "validation": report}

    old = store.swap_alias(index_manifest.alias_name(logical), collection)
    manifest["collections"][logical] = {
        "collection": collection, "version": version, "corpus_sha": sha, "count": len(records),
        "bm25_dir": str(bm25_path), "chunker_version": CHUNKER_VERSION, "source": source,
        "embedding_model": EMBEDDING_MODEL if dense_primary else bge_embedder.shared_bge().name,
        "embedding_config": spec,
        "previous": old or (previous or {}).get("collection"), "validation": report,
    }
    try:
        index_manifest.write_manifest(manifest, root)
    except Exception:
        if old:
            store.swap_alias(index_manifest.alias_name(logical), old)
        raise
    # Retain previous indexes for rollback. Cleanup is an explicit maintenance action.
    return {**summary, "status": "indexed", "version": version, "collection_name": collection,
            "validation": report}


def golden_validator(retriever: Any, qa_path: Path, min_recall5: float,
                     customer_ids: Optional[set] = None) -> Callable[[str, str], Dict[str, Any]]:
    """Validate a new `policies` collection on the labelled questions before the alias moves.

    Only questions whose labelled sections the customer path may return are scored. Labels in
    internal or agent files (NB-*, changelog, playbook) live in a collection the customer path
    never queries, so counting them would measure the access rule, not retrieval.
    """
    def validate(logical: str, collection: str) -> Dict[str, Any]:
        if logical != "policies":
            return {"ok": True, "skipped": True}
        questions = [q for q in json.loads(qa_path.read_text(encoding="utf-8"))["questions"] if q["relevant_chunk_ids"]]
        if customer_ids is not None:
            questions = [q for q in questions if set(q["relevant_chunk_ids"]) <= customer_ids]
        bm25_dir = str(index_manifest.bm25_dir(collection, retriever.root))
        hits = 0
        degraded = 0
        for q in questions:
            result = retriever.retrieve_policies(q["question"], collection=collection, bm25_dir=bm25_dir)
            degraded += bool(result["degraded"])
            got = {item["id"] for item in result["retrieved"][:5]}
            hits += bool(got & set(q["relevant_chunk_ids"]))
        recall5 = round(100 * hits / len(questions), 1)
        return {"ok": degraded == 0 and recall5 >= min_recall5, "recall@5": recall5, "n": len(questions),
                "degraded": degraded, "threshold": min_recall5}
    return validate


def main(argv: Optional[List[str]] = None) -> int:
    from vectoriis.modules.knowledge.rag.retrieval import RagRetriever
    from vectoriis.modules.knowledge.rag.sources import REPO_ROOT
    from vectoriis.integrations.embeddings.embedding_guard import GuardedEmbedder
    from vectoriis.integrations.embeddings.openai_embedder import OpenAIDenseEmbedder
    from vectoriis.integrations.qdrant.vector_store import QdrantVectorStore

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=["policies", "products", "internal", "all"], default="all")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true", help="rebuild even when the corpus is unchanged")
    parser.add_argument("--product-source", choices=["auto", "supabase", "json"], default="auto")
    parser.add_argument("--min-recall5", type=float, default=95.0)
    parser.add_argument("--no-golden", action="store_true")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    targets = ["policies", "products", "internal"] if args.target == "all" else [args.target]
    dense = OpenAIDenseEmbedder()
    from vectoriis.integrations.embeddings.embedding_guard import default_embedder

    os.environ.setdefault("QDRANT_TIMEOUT", "60")   # bulk writes take longer than a query
    store = None if args.dry_run else QdrantVectorStore()
    policies = policy_records()
    validate = None
    if not args.dry_run and not args.no_golden and "policies" in targets:
        retriever = RagRetriever(store=store, embedder=default_embedder(interactive=False))
        customer_ids = {r["payload"]["section_id"] for r in policies["policies"]}
        validate = golden_validator(retriever, REPO_ROOT / "reference" / "rag" / "qa_labeled.json",
                                    args.min_recall5, customer_ids)

    results = []
    for target in targets:
        if target == "products":
            products, source = load_products(args.product_source)
            records = product_records(products)
        else:
            records, source = policies[target], "policy-files"
        results.append(ingest_collection(target, records, store, dense, source,
                                         validate=validate, force=args.force, dry_run=args.dry_run))
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 1 if any(item["status"] == "rejected" for item in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
