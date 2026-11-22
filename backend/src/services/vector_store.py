"""
Qdrant vector database client wrapper for cloud and local deployments.
Supports dense OpenAI embeddings, sparse BM25S vectors, RRF fusion, and
static metadata filters for product category.
"""

import os
import sys
import uuid
from typing import List, Dict, Any, Optional

from src.graph.timing import timed

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

from qdrant_client import QdrantClient, models
from qdrant_client.models import (
    VectorParams,
    SparseVectorParams,
    SparseIndexParams,
    Distance,
    PointStruct,
    SparseVector,
    Prefetch,
    FusionQuery,
    Fusion,
    Filter,
    FieldCondition,
    MatchValue,
)

# Fixed namespace used to generate stable UUIDs from SKUs or document IDs.
SKU_NAMESPACE = uuid.UUID("12345678-1234-5678-1234-567812345678")


def get_deterministic_uuid(key: str) -> str:
    """Generate a stable UUIDv5 from a SKU for use as a Qdrant point ID."""
    return str(uuid.uuid5(SKU_NAMESPACE, key))


class QdrantVectorStore:
    def __init__(
        self,
        url: Optional[str] = None,
        api_key: Optional[str] = None,
        path: Optional[str] = None
    ):
        self.url = url or os.getenv("QDRANT_URL")
        self.api_key = api_key or os.getenv("QDRANT_API_KEY")
        self.path = path or os.getenv("QDRANT_PATH")

        if self.url:
            self.client = QdrantClient(url=self.url, api_key=self.api_key, timeout=int(os.getenv("QDRANT_TIMEOUT", "60")))
        elif self.path:
            self.client = QdrantClient(path=self.path)
        else:
            # Use local storage when no Qdrant server or explicit path is configured.
            default_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                "data", "qdrant_storage"
            )
            self.client = QdrantClient(path=default_path)

    def close(self) -> None:
        """Close the underlying Qdrant client."""
        self.client.close()

    def init_collection(
        self,
        collection_name: str,
        dense_dim: Optional[int] = None,
        recreate: bool = False,
    ):
        """Create a collection with dense and sparse vector indexes.

        Dense vectors use Gemini embeddings; sparse vectors use BM25S indices
        and scores.
        """
        dense_dim = dense_dim or int(os.getenv("OPENAI_EMBEDDING_DIMENSION", "1536"))
        exists = self.client.collection_exists(collection_name)
        if exists and recreate:
            self.client.delete_collection(collection_name)
            exists = False

        if not exists:
            self.client.create_collection(
                collection_name=collection_name,
                vectors_config={
                    "dense": VectorParams(size=dense_dim, distance=Distance.COSINE)
                },
                sparse_vectors_config={
                    "sparse": SparseVectorParams(
                        index=SparseIndexParams(on_disk=False)
                    )
                }
            )
            print(f" Đã khởi tạo Qdrant collection '{collection_name}' (Dense 768-dim + Sparse BM25S).")

        if collection_name == "products":
            self._ensure_product_payload_indexes()

    def _ensure_product_payload_indexes(self) -> None:
        """Index only static product metadata used by Qdrant filters."""
        collection_name = "products"
        payload_schema = self.client.get_collection(collection_name).payload_schema
        indexes = (
            ("category", models.PayloadSchemaType.KEYWORD),
            ("sku", models.PayloadSchemaType.KEYWORD),
        )

        for field_name, field_schema in indexes:
            if field_name not in payload_schema:
                self.client.create_payload_index(
                    collection_name=collection_name,
                    field_name=field_name,
                    field_schema=field_schema,
                )

    def ensure_policy_payload_indexes(self) -> None:
        """Index the fields policy search filters on."""
        collection_name = "policies"
        payload_schema = self.client.get_collection(collection_name).payload_schema
        indexes = (
            ("visibility", models.PayloadSchemaType.KEYWORD),
            ("topic", models.PayloadSchemaType.KEYWORD),
            ("source_file", models.PayloadSchemaType.KEYWORD),
            ("is_active", models.PayloadSchemaType.BOOL),
        )
        for field_name, field_schema in indexes:
            if field_name not in payload_schema:
                self.client.create_payload_index(
                    collection_name=collection_name,
                    field_name=field_name,
                    field_schema=field_schema,
                )


    def upsert_catalog_documents(
        self,
        collection_name: str,
        documents: List[Dict[str, Any]],
        dense_vectors: List[List[float]],
        sparse_vectors: List[Dict[str, Any]]
    ):
        """Store dense and sparse BM25S vectors in the same Qdrant collection."""
        self.init_collection(collection_name)
        points = []
        if collection_name == "products":
            from src.memory.semantic_rag.payload import sanitize_product_payload

        for doc, dense, sparse in zip(documents, dense_vectors, sparse_vectors):
            payload = doc
            if collection_name == "products":
                payload = sanitize_product_payload(doc)
            doc_id = doc.get("_id") or doc.get("sku")
            point_id = get_deterministic_uuid(str(doc_id))

            vector_dict = {
                "dense": dense,
                "sparse": SparseVector(
                    indices=sparse["indices"],
                    values=sparse["values"]
                )
            }

            points.append(
                PointStruct(
                    id=point_id,
                    vector=vector_dict,
                    payload=payload
                )
            )

        self.client.upsert(
            collection_name=collection_name,
            points=points
        )
        print(f" Đã upsert {len(points)} documents (Dense 768 + Sparse BM25S) vào Qdrant '{collection_name}'.")

    @timed("qdrant.search")
    def hybrid_search_rrf(
        self,
        collection_name: str,
        query_dense: List[float],
        query_sparse: Dict[str, Any],
        top_k: int = 4,
        category: Optional[str] = None,
        in_stock_only: bool = False,
        min_price: Optional[int] = None,
        max_price: Optional[int] = None,
        payload_equals: Optional[Dict[str, Any]] = None,
        dense_name: str = "dense",
    ) -> List[Dict[str, Any]]:
        """Run hybrid RRF search using only static Qdrant metadata filters.

        Price and inventory filters must be applied using their live data source;
        they are deliberately not represented in product Qdrant payloads.
        """
        if collection_name == "products" and (
            in_stock_only or min_price is not None or max_price is not None
        ):
            raise ValueError(
                "Qdrant product payloads do not contain live stock or price data; "
                "apply these filters through the inventory and pricing services."
            )

        if collection_name == "products":
            self._ensure_product_payload_indexes()

        must_conditions = []
        if category:
            must_conditions.append(
                FieldCondition(key="category", match=MatchValue(value=category))
            )
        for key, value in (payload_equals or {}).items():
            must_conditions.append(FieldCondition(key=key, match=MatchValue(value=value)))
        query_filter = Filter(must=must_conditions) if must_conditions else None
        sparse_vector = SparseVector(
            indices=query_sparse["indices"],
            values=query_sparse["values"]
        )

        response = self.client.query_points(
            collection_name=collection_name,
            prefetch=[
                Prefetch(
                    query=query_dense,
                    using=dense_name,
                    limit=max(top_k * 5, top_k),
                    filter=query_filter,
                ),
                Prefetch(
                    query=sparse_vector,
                    using="sparse",
                    limit=max(top_k * 5, top_k),
                    filter=query_filter,
                )
            ],
            query=FusionQuery(fusion=Fusion.RRF),
            limit=top_k,
            query_filter=query_filter,
        )

        results = []
        for point in response.points:
            item = dict(point.payload)
            item["_score"] = point.score
            results.append(item)
        return results

    # ------------------------------------------------------------------
    # Versioned collections with a dense vector per embedding model.
    # ------------------------------------------------------------------

    def create_model_collection(self, name: str, dense_dims: Dict[str, int], recreate: bool = False) -> None:
        """Create a collection with one named dense vector per model plus `sparse`."""
        if self.client.collection_exists(name):
            if not recreate:
                return
            self.client.delete_collection(name)
        self.client.create_collection(
            collection_name=name,
            vectors_config={
                vector_name: VectorParams(size=dim, distance=Distance.COSINE)
                for vector_name, dim in dense_dims.items()
            },
            sparse_vectors_config={"sparse": SparseVectorParams(index=SparseIndexParams(on_disk=False))},
        )

    def ensure_payload_indexes(self, collection: str, keyword=(), boolean=(), integer=()) -> None:
        existing = self.client.get_collection(collection).payload_schema
        for names, schema in (
            (keyword, models.PayloadSchemaType.KEYWORD),
            (boolean, models.PayloadSchemaType.BOOL),
            (integer, models.PayloadSchemaType.INTEGER),
        ):
            for field_name in names:
                if field_name not in existing:
                    self.client.create_payload_index(collection_name=collection, field_name=field_name, field_schema=schema)

    def upsert_points(self, collection: str, points: List[PointStruct], batch: int = 16) -> None:
        for start in range(0, len(points), batch):
            self.client.upsert(collection_name=collection, points=points[start:start + batch])

    def resolve_alias(self, alias: str) -> Optional[str]:
        for item in self.client.get_aliases().aliases:
            if item.alias_name == alias:
                return item.collection_name
        return None

    def swap_alias(self, alias: str, collection: str) -> Optional[str]:
        """Point `alias` at `collection` atomically; return the collection it used to name."""
        previous = self.resolve_alias(alias)
        operations = []
        if previous:
            operations.append(models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name=alias)))
        operations.append(models.CreateAliasOperation(
            create_alias=models.CreateAlias(collection_name=collection, alias_name=alias)))
        self.client.update_collection_aliases(change_aliases_operations=operations)
        return previous

    @timed("qdrant.search")
    def search_named(
        self,
        collection: str,
        dense_name: str,
        query_dense: List[float],
        query_sparse: Dict[str, Any],
        top_k: int,
        query_filter: Optional[Filter] = None,
        prefetch_factor: int = 5,
    ) -> List[Dict[str, Any]]:
        """Hybrid RRF over one named dense vector and the sparse vector."""
        prefetch_limit = max(top_k * max(prefetch_factor, 1), top_k)
        prefetch = [Prefetch(query=query_dense, using=dense_name, limit=prefetch_limit, filter=query_filter)]
        if query_sparse.get("indices"):
            prefetch.append(Prefetch(
                query=SparseVector(indices=query_sparse["indices"], values=query_sparse["values"]),
                using="sparse", limit=prefetch_limit, filter=query_filter))
        response = self.client.query_points(
            collection_name=collection,
            prefetch=prefetch,
            query=FusionQuery(fusion=Fusion.RRF),
            limit=top_k,
            query_filter=query_filter,
        )
        results = []
        for point in response.points:
            item = dict(point.payload)
            item["_score"] = point.score
            results.append(item)
        return results

    @timed("qdrant.lookup")
    def get_by_sku(self, collection_name: str, sku: str) -> Optional[Dict[str, Any]]:
        """Look up a product by SKU."""
        point_id = get_deterministic_uuid(sku)
        records = self.client.retrieve(
            collection_name=collection_name,
            ids=[point_id],
            with_payload=True
        )
        if records:
            return records[0].payload
        return None

    @timed("qdrant.scroll")
    def payloads_by_field(self, collection_name: str, field: str, value: str, limit: int = 6) -> List[Dict[str, Any]]:
        """Return payload documents whose indexed field equals value."""
        records, _ = self.client.scroll(
            collection_name=collection_name,
            scroll_filter=Filter(must=[FieldCondition(key=field, match=MatchValue(value=value))]),
            limit=limit,
            with_payload=True,
        )
        return [dict(record.payload) for record in records if record.payload]
