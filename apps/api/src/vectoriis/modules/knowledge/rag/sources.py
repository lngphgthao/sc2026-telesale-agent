"""Build index records from the policy Markdown files and the product catalog.

Every record is one Qdrant point: a stable key, the payload stored in Qdrant, and
the text that is embedded and fitted into BM25 (the `enrich` form: `[topic] text`).
Prices, stock and promotion amounts are never part of a record.
"""
import hashlib
import json
import os
import re
from vectoriis.paths import REPO_ROOT
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from vectoriis.modules.knowledge.rag.chunker import MarkdownChunker
from vectoriis.modules.knowledge.rag.ingestion import ingest_product_document
from vectoriis.modules.knowledge.rag.payload import sanitize_product_payload
from vectoriis.modules.knowledge.rag.policy_catalog import policy_documents, point_id
from vectoriis.modules.knowledge.rag.rag_ranking import SECTION_REF

POLICY_ROOT = REPO_ROOT / "reference" / "policy"
PRODUCTS_JSON = REPO_ROOT / "reference" / "catalog" / "products.json"

# Date window (YYYYMMDD) in which a policy file applies. Files absent here always apply.
POLICY_EFFECTIVE = {
    "chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC": (0, 20261001),
    "chinh-sach-doi-tra": (20261001, 99999999),
}
INTERNAL_VISIBILITY = {"internal", "agent"}


def _enrich(topic: Optional[str], text: str) -> str:
    topic = str(topic or "").strip()
    return f"[{topic}] {text}" if topic and topic not in text else text


def policy_records(root: Path = POLICY_ROOT) -> Dict[str, List[Dict[str, Any]]]:
    """Return {'policies': [...], 'internal': [...]} records.

    `policies` holds customer-visible and expired files; `internal` holds agent and
    internal files, kept in a separate collection the customer path never queries.
    """
    chunker = MarkdownChunker(keep_markup=True)
    chunked: List[Tuple[Dict[str, Any], Dict[str, Any], str]] = []
    for document in policy_documents(root):
        source_sha = hashlib.sha256(document["text"].encode("utf-8")).hexdigest()
        for chunk in chunker.chunk(document["text"], document["meta"]):
            chunked.append((document, chunk, source_sha))
    section_ids = {chunk["meta"]["chunk_id"] for _, chunk, _ in chunked}

    result: Dict[str, List[Dict[str, Any]]] = {"policies": [], "internal": []}
    for document, chunk, source_sha in chunked:
        meta = chunk["meta"]
        visibility = meta["visibility"]
        section_id = meta["chunk_id"]
        eff_from, eff_to = POLICY_EFFECTIVE.get(meta["policy_id"], (0, 99999999))
        payload = {
            **meta,
            "_id": point_id(chunk),
            "section_id": section_id,
            "embedding_text": chunk["text"],
            "source_sha": source_sha,
            "eff_from_n": eff_from,
            "eff_to_n": eff_to,
            "xrefs": sorted(r for r in set(SECTION_REF.findall(chunk["text"])) if r in section_ids and r != section_id),
        }
        logical = "internal" if visibility in INTERNAL_VISIBILITY else "policies"
        result[logical].append({
            "key": payload["_id"],
            "payload": payload,
            "index_text": _enrich(meta.get("topic"), chunk["text"]),
        })
    return result


def _supabase_configured() -> bool:
    return bool(os.getenv("SUPABASE_URL") or os.getenv("SUPABASE_KEY"))


def _products_from_supabase() -> List[Dict[str, Any]]:
    """Read products and variants from Supabase (the runtime source of truth)."""
    from vectoriis.modules.commerce import repository as tool_repository

    client = tool_repository._get_supabase()
    products = client.table("products").select("*").execute().data or []
    variants = client.table("product_variants").select("*").execute().data or []
    by_sku: Dict[str, List[Dict[str, Any]]] = {}
    for variant in variants:
        by_sku.setdefault(variant["product_sku"], []).append({
            "variant_sku": variant["variant_sku"], "size": variant.get("size"),
            "color": variant.get("color"), "price_delta_vnd": variant.get("price_delta_vnd", 0),
            "stock": variant.get("stock"),
        })
    return [{**product, "variants": by_sku.get(product["sku"], [])} for product in products]


def load_products(source: str = "auto", path: Path = PRODUCTS_JSON) -> Tuple[List[Dict[str, Any]], str]:
    """Return (products, source name). `auto` tries Supabase, then the JSON file."""
    if source in ("auto", "supabase") and _supabase_configured():
        try:
            products = _products_from_supabase()
            if products:
                return products, "supabase"
        except Exception:
            if source == "supabase":
                raise
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    products = data.get("products")
    if not isinstance(products, list):
        raise ValueError(f"Expected a 'products' list in {path}")
    return products, "json"


def product_records(products: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    chunker = MarkdownChunker(keep_markup=True)
    records: List[Dict[str, Any]] = []
    for product in products:
        enriched = ingest_product_document(product)
        sku = enriched["sku"]
        name = str(enriched.get("name") or sku)
        meta = {
            "source_path": str(PRODUCTS_JSON), "type": "product", **enriched, "sku": sku, "title": name,
            "is_active": not (enriched.get("attributes") or {}).get("discontinued", False),
        }
        text = f"# {name} (SKU: {sku})\n\n{enriched['embedding_text']}"
        for chunk in chunker.chunk(text, meta):
            index = chunk["meta"]["chunk_index"]
            key = sku if index == 0 else f"{sku}:chunk:{index}"
            payload = sanitize_product_payload({
                **chunk["meta"], "_id": key, "embedding_text": chunk["text"],
            })
            records.append({"key": key, "payload": payload, "index_text": chunk["text"]})
    return records
