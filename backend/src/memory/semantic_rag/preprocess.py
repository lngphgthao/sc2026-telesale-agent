import json
from pathlib import Path
from typing import List, Dict, Any

from src.memory.semantic_rag.chunker import MarkdownChunker
from src.memory.semantic_rag.ingestion import ingest_product_document
from src.memory.semantic_rag.payload import sanitize_product_payload
from src.memory.semantic_rag.policy_catalog import point_id, policy_documents
from src.services.vector_store import QdrantVectorStore
from src.services.openai_embedder import OpenAIDenseEmbedder
from src.services.bm25s_embedder import BM25SparseEmbedder

DATA_ROOT = Path("data")
POLICY_ROOT = DATA_ROOT / "policy"
PRODUCT_ROOT = DATA_ROOT / "catalog"


def _build_base_meta(path: Path, doc_type: str) -> Dict[str, Any]:
    """Build base metadata for a document from its filename."""
    name_lower = path.name.lower()
    return {
        "source_path": str(path),
        "type": doc_type,
        "is_active": "het-hieu-luc" not in name_lower,
        "access_level": "restricted" if "noi-bo" in name_lower else "public",
    }


def _load_policy(path: Path) -> Dict[str, Any]:
    """Load one indexed policy file. Unknown files are rejected by the catalog."""
    matches = [item for item in policy_documents(path.parent) if item["meta"]["source_file"] == path.name]
    if not matches:
        raise ValueError(f"{path.name} is not in the policy visibility catalog")
    return matches[0]


def _load_product(path: Path) -> List[Dict[str, Any]]:
    """Load a product catalog and create a chunkable document for each product."""
    data = json.loads(path.read_text(encoding="utf-8"))
    products = data.get("products")
    if not isinstance(products, list):
        raise ValueError(f"Expected a 'products' list in {path}")

    documents = []
    for product in products:
        if not isinstance(product, dict):
            raise ValueError(f"Expected each product to be an object in {path}")

        enriched_product = ingest_product_document(product)
        sku = enriched_product["sku"]
        name = str(enriched_product.get("name") or sku)

        meta = sanitize_product_payload({
            **_build_base_meta(path, "product"),
            **enriched_product,
            "sku": sku,
            "title": name,
            "is_active": (
                "het-hieu-luc" not in path.name.lower()
                and not enriched_product.get("attributes", {}).get(
                    "discontinued", False
                )
            ),
        })
        raw_text = f"# {name} (SKU: {sku})\n\n{enriched_product['embedding_text']}"
        documents.append({"text": raw_text, "meta": meta})

    return documents


def _index_collection(
    collection_name: str,
    files: List[Path],
    dense_embedder: OpenAIDenseEmbedder,
    sparse_embedder: BM25SparseEmbedder,
    store: QdrantVectorStore,
) -> None:
    """Chunk, embed, and upsert a list of files into a target Qdrant collection."""
    chunker = MarkdownChunker()
    load_fn = _load_policy if collection_name == "policies" else _load_product
    payloads = []
    dense_vectors = []

    for file_path in files:
        loaded = load_fn(file_path)
        documents = loaded if isinstance(loaded, list) else [loaded]
        for doc in documents:
            for ch in chunker.chunk(doc["text"], doc["meta"]):
                chunk_meta = ch["meta"]
                sku = chunk_meta.get("sku")
                chunk_index = chunk_meta["chunk_index"]
                point_key = (
                    sku if collection_name == "products" and chunk_index == 0
                    else f"{sku}:chunk:{chunk_index}"
                    if collection_name == "products"
                    else point_id(ch)
                )
                payload = {
                    **chunk_meta,
                    "_id": point_key,
                    "chunk_id": chunk_meta["chunk_id"],
                    "embedding_text": ch["text"],
                }
                if collection_name == "products":
                    payload = sanitize_product_payload(payload)
                payloads.append(payload)
                dense_vectors.append(dense_embedder.embed_text(ch["text"]))

    if payloads:
        sparse_vectors = sparse_embedder.fit_corpus(
            [payload["embedding_text"] for payload in payloads],
            save_dir=sparse_embedder.index_dir,
        )

        if collection_name == "policies" and store.client.collection_exists(collection_name):
            store.client.delete_collection(collection_name)
        store.upsert_catalog_documents(
            collection_name, payloads, dense_vectors, sparse_vectors
        )
        if collection_name == "policies":
            store.ensure_policy_payload_indexes()
        print(f"[SUCCESS] Indexed {len(payloads)} chunks → {collection_name}")


def index_policies_only() -> None:
    """Replace the policies collection with the visibility catalog."""
    from dotenv import load_dotenv
    load_dotenv()
    store = QdrantVectorStore()
    dense = OpenAIDenseEmbedder()
    sparse_pol = BM25SparseEmbedder(index_dir="data/processed/bm25_policies")
    policy_files = [POLICY_ROOT / item["meta"]["source_file"] for item in policy_documents(POLICY_ROOT)]
    try:
        _index_collection("policies", policy_files, dense, sparse_pol, store)
    finally:
        store.close()


def main() -> None:
    store = QdrantVectorStore()
    dense = OpenAIDenseEmbedder()
    
    sparse_pol = BM25SparseEmbedder(index_dir="data/processed/bm25_policies")
    sparse_prod = BM25SparseEmbedder(index_dir="data/processed/bm25_products")

    # Index Policies. Files outside the visibility catalog, including the review note, are omitted.
    policy_files = [POLICY_ROOT / item["meta"]["source_file"] for item in policy_documents(POLICY_ROOT)]
    _index_collection("policies", policy_files, dense, sparse_pol, store)

    # Index Products
    product_files = list(PRODUCT_ROOT.glob("products*.json"))
    _index_collection("products", product_files, dense, sparse_prod, store)

    print("[SUCCESS] Pre-processing completed – Qdrant collections are up-to-date.")


if __name__ == "__main__":
    main()