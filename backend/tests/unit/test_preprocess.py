import json
from pathlib import Path

from src.memory.semantic_rag.chunker import MarkdownChunker
from src.memory.semantic_rag.payload import PRODUCT_PAYLOAD_FIELDS
from src.memory.semantic_rag.preprocess import _index_collection, _load_product


def _product(sku, **fields):
    return {
        "sku": sku,
        "name": f"Product {sku}",
        "category": "gia-dung/may-loc-khong-khi",
        "brand": "Brand",
        "list_price_vnd": 1000,
        "attributes": {"features": "HEPA filter", "warranty_months": 12},
        "stock": 3,
        "variants": [],
        **fields,
    }


def test_load_product_creates_full_document_per_catalog_entry(tmp_path):
    path = tmp_path / "products.json"
    path.write_text(
        json.dumps(
            {
                "reference_date": "2026-10-15",
                "currency": "VND",
                "products": [
                    _product(
                        "SKU-1",
                        variants=[
                            {
                                "variant_sku": "SKU-1-RED",
                                "color": "red",
                                "price_delta_vnd": 50,
                                "stock": 2,
                            }
                        ],
                    ),
                    _product("SKU-2"),
                ],
            }
        ),
        encoding="utf-8",
    )

    documents = _load_product(path)

    assert len(documents) == 2
    assert documents[0]["meta"]["sku"] == "SKU-1"
    assert documents[0]["meta"]["attributes"]["features"] == "HEPA filter"
    assert documents[0]["meta"]["variants"] == [
        {"variant_sku": "SKU-1-RED", "color": "red"}
    ]
    assert not {
        "list_price_vnd",
        "min_price",
        "max_price",
        "stock",
        "total_stock",
        "in_stock",
    } & documents[0]["meta"].keys()
    assert "SKU-1-RED" in documents[0]["text"]
    assert "price" not in documents[0]["text"].lower()
    assert "stock" not in documents[0]["text"].lower()
    assert "Bảo hành: 12 tháng" in documents[0]["text"]
    assert documents[1]["meta"]["sku"] == "SKU-2"


def test_index_collection_upserts_each_product_with_stable_sku_id(tmp_path):
    path = tmp_path / "products.json"
    path.write_text(
        json.dumps({"products": [_product("SKU-1"), _product("SKU-2")]}),
        encoding="utf-8",
    )

    class Embedder:
        index_dir = None

        def embed_text(self, text):
            return [float(len(text))]

        def fit_corpus(self, texts, save_dir=None):
            self.corpus = texts
            return [
                {"indices": [index], "values": [1.0]}
                for index, _ in enumerate(texts)
            ]

    class Store:
        def upsert_catalog_documents(self, collection, documents, dense, sparse):
            self.collection = collection
            self.documents = documents
            self.dense = dense
            self.sparse = sparse

    store = Store()
    _index_collection("products", [path], Embedder(), Embedder(), store)

    assert store.collection == "products"
    assert [document["_id"] for document in store.documents] == ["SKU-1", "SKU-2"]
    assert all(document["embedding_text"].startswith("# Product") for document in store.documents)
    assert all(
        document.keys() <= PRODUCT_PAYLOAD_FIELDS
        and not {
            "list_price_vnd",
            "min_price",
            "max_price",
            "stock",
            "total_stock",
            "in_stock",
            "price_delta_vnd",
        } & document.keys()
        for document in store.documents
    )
    assert len(store.documents) == len(store.dense) == len(store.sparse)


def test_real_catalog_products_are_normalized_for_current_schema():
    from pathlib import Path

    from src.memory.semantic_rag.ingestion import ingest_product_document

    catalog = json.loads(
        (Path(__file__).resolve().parents[3] / "BTC-cap-nhat-11-2026" / "catalog" / "products.json").read_text(encoding="utf-8")
    )
    normalized = [
        ingest_product_document(product)
        for product in catalog["products"]
    ]

    airpure = next(
        product for product in normalized if product["sku"] == "SKU-AP-X"
    )
    sneaker = next(
        product for product in normalized if product["sku"] == "SKU-SN-RUN1"
    )
    assert len(normalized) == 40
    assert "HEPA H13" in airpure["embedding_text"]
    assert "Bảo hành: 24 tháng" in airpure["embedding_text"]
    assert not {
        "list_price_vnd",
        "min_price",
        "max_price",
        "stock",
        "total_stock",
        "in_stock",
    } & airpure.keys()
    assert not {
        "list_price_vnd",
        "min_price",
        "max_price",
        "stock",
        "total_stock",
        "in_stock",
    } & sneaker.keys()
    assert "size 43" in sneaker["embedding_text"]
    assert "SKU-SN-RUN1-43-DEN" in sneaker["embedding_text"]


def test_ingest_product_document_drops_live_price_and_stock():
    from src.memory.semantic_rag.ingestion import ingest_product_document

    prepared = ingest_product_document({
        "sku": "SKU-SN-TEST",
        "name": "Giày chạy bộ",
        "category": "thoi-trang/giay",
        "brand": "RunLite",
        "list_price_vnd": 1_290_000,
        "attributes": {"material": "vải lưới", "return_days": 7},
        "stock": 12,
        "variants": [{
            "variant_sku": "SKU-SN-TEST-42-DEN", "size": 42, "color": "đen",
            "price_delta_vnd": 50_000, "stock": 4,
        }],
    })

    assert prepared["_id"] == "SKU-SN-TEST"
    assert prepared["variants"] == [{"variant_sku": "SKU-SN-TEST-42-DEN", "size": 42, "color": "đen"}]
    assert not {"list_price_vnd", "min_price", "max_price", "stock", "total_stock", "in_stock"} & prepared.keys()
    assert "1.290.000đ" not in prepared["embedding_text"]
    assert "tồn kho" not in prepared["embedding_text"]
    assert "SKU-SN-TEST-42-DEN" in prepared["embedding_text"]
    assert "vải lưới" in prepared["embedding_text"]


def test_policy_catalog_copies_visibility_and_keeps_section_ids():
    from src.memory.semantic_rag.policy_catalog import point_id, policy_documents
    root = Path(__file__).resolve().parents[3] / "BTC-cap-nhat-11-2026" / "policy"
    documents = policy_documents(root)
    stems = {item["meta"]["policy_id"] for item in documents}
    assert "policy-code-rag-review" not in stems
    staff = next(item for item in documents if item["meta"]["policy_id"] == "noi-quy-nhan-vien")
    promo = next(item for item in documents if item["meta"]["policy_id"] == "dieu-khoan-khuyen-mai")
    assert staff["meta"]["visibility"] == "internal"
    assert promo["meta"]["visibility"] == "customer" and promo["meta"]["topic"] == "promotions"
    old = next(item for item in documents if item["meta"]["visibility"] == "expired")
    chunks = MarkdownChunker().chunk(old["text"], old["meta"])
    section = next(chunk for chunk in chunks if chunk["id"] == "DT-OLD-01")
    assert point_id(section) == "chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC::DT-OLD-01"
    assert section["meta"]["chunk_id"] == "DT-OLD-01"


def test_policy_chunk_keeps_heading_and_section_code():
    chunks = MarkdownChunker().chunk(
        "## [DT-01] Thời hạn đổi trả\n\nKhách được đổi trả trong 7 ngày.",
        {"source_path": "data/policy/chinh-sach-doi-tra.md", "type": "policy"},
    )

    assert len(chunks) == 1
    assert chunks[0]["id"] == "DT-01"
    old = MarkdownChunker().chunk("## [DT-OLD-01] Bản cũ\n\n14 ngày.", {"source_path": "data/policy/old.md", "type": "policy"})
    spec = MarkdownChunker().chunk("## [SP-AIR-01] CADR\n\n320.", {"source_path": "data/policy/spec.md", "type": "policy"})
    assert old[0]["id"] == "DT-OLD-01"
    assert spec[0]["id"] == "SP-AIR-01"
    assert chunks[0]["meta"]["chunk_id"] == "DT-01"
    assert chunks[0]["text"].startswith("## [DT-01] Thời hạn đổi trả")
    assert "7 ngày" in chunks[0]["text"]
