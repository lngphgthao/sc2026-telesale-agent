"""
modules/knowledge/rag/hybrid_search.py
Hybrid search logic for the semantic RAG layer:
1. Embed queries concurrently using OpenAI dense embeddings and BM25S sparse vectors.
2. Query Qdrant with both vectors and combine results using reciprocal rank fusion (RRF).
"""

import os
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from typing import List, Dict, Any, Optional

from vectoriis.bootstrap import get_shared_connections
from vectoriis.agent.timing import timed
from vectoriis.integrations.qdrant.vector_store import QdrantVectorStore
from vectoriis.integrations.embeddings.openai_embedder import OpenAIDenseEmbedder
from vectoriis.integrations.embeddings.bm25s_embedder import BM25SparseEmbedder

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


class HybridSearchEngine:
    def __init__(
        self,
        vector_store: Optional[QdrantVectorStore] = None,
        dense_embedder: Optional[OpenAIDenseEmbedder] = None,
        sparse_prod_embedder: Optional[BM25SparseEmbedder] = None,
        sparse_pol_embedder: Optional[BM25SparseEmbedder] = None,
    ):
        self.vector_store = (
            vector_store
            if vector_store is not None
            else get_shared_connections().vector_store
        )
        from vectoriis.integrations.embeddings.bge_embedder import primary_is_bge, shared_bge
        self.dense_name = "dense"
        if dense_embedder is None and primary_is_bge():
            dense_embedder = shared_bge()
            self.dense_name = shared_bge().vector_name
        self.dense_embedder = (
            dense_embedder
            if dense_embedder is not None
            else get_shared_connections().dense_embedder
        )

        bm25_prod_dir = os.path.join(BASE_DIR, "data", "processed", "bm25_products")
        bm25_pol_dir = os.path.join(BASE_DIR, "data", "processed", "bm25_policies")

        self.sparse_prod_embedder = sparse_prod_embedder or BM25SparseEmbedder(
            index_dir=bm25_prod_dir
        )
        self.sparse_pol_embedder = sparse_pol_embedder or BM25SparseEmbedder(
            index_dir=bm25_pol_dir
        )

    def _encode_query_parallel(
        self,
        query: str,
        sparse_embedder: BM25SparseEmbedder
    ) -> tuple[List[float], Dict[str, Any]]:
        """Encode the query concurrently into dense and sparse vectors."""
        with ThreadPoolExecutor(max_workers=2) as executor:
            future_dense = executor.submit(copy_context().run, self.dense_embedder.embed_text, query)
            encode_sparse = timed("embedding.sparse")(sparse_embedder.encode_query)
            future_sparse = executor.submit(copy_context().run, encode_sparse, query)

            query_dense = future_dense.result()
            query_sparse = future_sparse.result()

        return query_dense, query_sparse

    @timed("retrieval.products")
    def search_products(
        self,
        query: str,
        top_k: int = 4,
        category: Optional[str] = None,
        in_stock_only: bool = False,
        min_price: Optional[int] = None,
        max_price: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Search products using dense, sparse, and RRF hybrid retrieval."""
        query_dense, query_sparse = self._encode_query_parallel(query, self.sparse_prod_embedder)

        return self.vector_store.hybrid_search_rrf(
            collection_name="products",
            query_dense=query_dense,
            query_sparse=query_sparse,
            dense_name=self.dense_name,
            top_k=top_k,
            category=category,
            in_stock_only=in_stock_only,
            min_price=min_price,
            max_price=max_price
        )

    @timed("retrieval.policies")
    def search_policies(
        self,
        query: str,
        top_k: int = 2,
        *,
        topic: Optional[str] = None,
        source_file: Optional[str] = None,
        customer_only: bool = True,
        scope: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Search store policies. A named file is an explicit lookup. Otherwise current customer policy is returned.

        scope=\"all\" is only for labeled retrieval scoring. It drops neither visibility nor is_active.
        Production callers omit scope and keep the customer gate below.
        """
        query_dense, query_sparse = self._encode_query_parallel(query, self.sparse_pol_embedder)
        if source_file:
            equals: Dict[str, Any] = {"source_file": source_file}
            if topic:
                equals["topic"] = topic
        elif scope == "all":
            equals = {}
            if topic:
                equals["topic"] = topic
        else:
            equals = {"is_active": True}
            if customer_only:
                equals["visibility"] = "customer"
            if topic:
                equals["topic"] = topic

        return self.vector_store.hybrid_search_rrf(
            collection_name="policies",
            query_dense=query_dense,
            query_sparse=query_sparse,
            dense_name=self.dense_name,
            top_k=top_k,
            payload_equals=equals,
        )

    @timed("retrieval.product_lookup")
    def get_by_sku(self, sku: str) -> Optional[Dict[str, Any]]:
        """Look up a product in Qdrant by its exact SKU."""
        return self.vector_store.get_by_sku("products", sku)
