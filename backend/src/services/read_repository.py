"""Truy vấn chỉ đọc cho màn hình vận hành (khách, đơn, lịch gọi lại, sản phẩm).

Chỉ trả cột an toàn: không trả ``attributes`` thô (có thể chứa giá sàn nội bộ),
SĐT luôn được che, ID Zalo/Facebook chỉ báo là đã liên kết.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.memory.pii import mask_phone, mask_value
from src.memory.working.postgres_store import iso

LOW_STOCK_THRESHOLD = 5


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def get_customer(engine: Engine, customer_id: str) -> Optional[Dict[str, Any]]:
    with engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT customer_id, name, honorific, phone, region, zalo_id, fb_id "
                "FROM customers WHERE customer_id = :cid"
            ),
            {"cid": customer_id},
        ).mappings().first()
    if row is None:
        return None
    linked = [
        channel
        for channel, present in (
            ("hotline", row["phone"]),
            ("zalo_oa", row["zalo_id"]),
            ("chat_fanpage", row["fb_id"]),
        )
        if present
    ]
    return {
        "customer_id": row["customer_id"],
        "name": row["name"],
        "honorific": row["honorific"],
        "phone_masked": mask_phone(row["phone"]),
        "region": row["region"],
        "linked_channels": linked,
    }


def list_active_profile_facts(engine: Engine, customer_id: str) -> List[Dict[str, Any]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT profile_key, current_value, status, valid_until, updated_at "
                "FROM profile_facts WHERE customer_id = :cid "
                "AND (status IS NULL OR status = 'active') ORDER BY profile_key"
            ),
            {"cid": customer_id},
        ).mappings().all()
    return [
        {
            "key": row["profile_key"],
            "value": mask_value(_json(row["current_value"])),
            "status": row["status"],
            "valid_until": iso(row["valid_until"]),
            "updated_at": iso(row["updated_at"]),
        }
        for row in rows
    ]


def list_orders(engine: Engine, customer_id: str) -> List[Dict[str, Any]]:
    """Đơn của khách, mới nhất trước."""
    with engine.connect() as connection:
        orders = connection.execute(
            text(
                "SELECT order_id, order_date, status, total_vnd FROM orders "
                "WHERE customer_id = :cid ORDER BY order_date DESC, order_id DESC"
            ),
            {"cid": customer_id},
        ).mappings().all()
        order_ids = [row["order_id"] for row in orders]
        items: Dict[str, List[Dict[str, Any]]] = {}
        promotions: Dict[str, List[Dict[str, Any]]] = {}
        if order_ids:
            params = {f"o{index}": order_id for index, order_id in enumerate(order_ids)}
            placeholders = ", ".join(f":{key}" for key in params)
            for row in connection.execute(
                text(
                    "SELECT order_id, sku, variant_sku, quantity, unit_price_vnd, "
                    "line_total_vnd, product_snapshot FROM order_items "
                    f"WHERE order_id IN ({placeholders}) ORDER BY sku"
                ),
                params,
            ).mappings():
                snapshot = _json(row["product_snapshot"]) or {}
                items.setdefault(row["order_id"], []).append({
                    "sku": row["sku"],
                    "variant_sku": row["variant_sku"],
                    "quantity": int(row["quantity"]),
                    "unit_price_vnd": int(row["unit_price_vnd"]),
                    "line_total_vnd": int(row["line_total_vnd"]),
                    "name": snapshot.get("name") if isinstance(snapshot, dict) else None,
                })
            for row in connection.execute(
                text(
                    "SELECT order_id, promo_code, discount_vnd FROM order_promotions "
                    f"WHERE order_id IN ({placeholders}) ORDER BY promo_code"
                ),
                params,
            ).mappings():
                promotions.setdefault(row["order_id"], []).append(
                    {"promo_code": row["promo_code"], "discount_vnd": int(row["discount_vnd"])}
                )
    return [
        {
            "order_id": row["order_id"],
            "order_date": iso(row["order_date"]),
            "status": row["status"],
            "total_vnd": int(row["total_vnd"] or 0),
            "items": items.get(row["order_id"], []),
            "promotions": promotions.get(row["order_id"], []),
        }
        for row in orders
    ]


def list_callbacks(engine: Engine, customer_id: str) -> List[Dict[str, Any]]:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT callback_id, source_session_id, requested_at, scheduled_at, status "
                "FROM callbacks WHERE customer_id = :cid "
                "ORDER BY scheduled_at DESC, callback_id DESC"
            ),
            {"cid": customer_id},
        ).mappings().all()
    return [
        {
            "callback_id": str(row["callback_id"]),
            "source_session_id": row["source_session_id"],
            "requested_at": iso(row["requested_at"]),
            "scheduled_at": iso(row["scheduled_at"]),
            "status": row["status"],
        }
        for row in rows
    ]


def list_products(
    engine: Engine,
    *,
    on: str,
    query: Optional[str] = None,
    category: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Sản phẩm theo SKU, tồn kho lấy từ snapshot mới nhất có ``observed_on <= on``."""
    clauses, params = ["1 = 1"], {"on": on}
    if query:
        clauses.append("(LOWER(p.name) LIKE :q OR LOWER(p.sku) LIKE :q)")
        params["q"] = f"%{query.lower()}%"
    if category:
        clauses.append("(p.category = :category OR p.category LIKE :category_prefix)")
        params["category"] = category
        params["category_prefix"] = f"{category}/%"
    # shortcut: tải toàn bộ danh mục khớp bộ lọc rồi phân trang trong Python;
    # đủ cho catalog vài chục SKU, chuyển sang keyset SQL khi catalog lớn.
    with engine.connect() as connection:
        products = connection.execute(
            text(
                "SELECT p.sku, p.name, p.category, p.brand, p.list_price_vnd, p.stock "
                f"FROM products p WHERE {' AND '.join(clauses)} ORDER BY p.sku"
            ),
            params,
        ).mappings().all()
        variants = connection.execute(
            text(
                "SELECT variant_sku, product_sku, size, color, price_delta_vnd, stock "
                "FROM product_variants ORDER BY variant_sku"
            )
        ).mappings().all()
        snapshots = connection.execute(
            text(
                "SELECT sku, variant_sku, quantity FROM inventory_snapshots "
                "WHERE observed_on <= :on ORDER BY observed_on"
            ),
            {"on": on},
        ).mappings().all()
    latest: Dict[str, int] = {}
    for row in snapshots:
        latest[row["variant_sku"] or row["sku"]] = int(row["quantity"])
    by_product: Dict[str, List[Dict[str, Any]]] = {}
    for row in variants:
        by_product.setdefault(row["product_sku"], []).append({
            "variant_sku": row["variant_sku"],
            "size": row["size"],
            "color": row["color"],
            "price_delta_vnd": int(row["price_delta_vnd"] or 0),
            "stock": latest.get(row["variant_sku"], int(row["stock"] or 0)),
        })
    result = []
    for row in products:
        product_variants = by_product.get(row["sku"], [])
        stock = (
            sum(variant["stock"] for variant in product_variants)
            if product_variants
            else latest.get(row["sku"], int(row["stock"] or 0))
        )
        result.append({
            "sku": row["sku"],
            "name": row["name"],
            "category": row["category"],
            "brand": row["brand"],
            "list_price_vnd": row["list_price_vnd"],
            "stock": stock,
            "in_stock": stock > 0,
            "variants": product_variants,
        })
    return result


def inventory_summary(products: List[Dict[str, Any]]) -> Dict[str, int]:
    return {
        "total_skus": len(products),
        "low_stock": sum(1 for item in products if 0 < item["stock"] <= LOW_STOCK_THRESHOLD),
        "out_of_stock": sum(1 for item in products if item["stock"] <= 0),
        "low_stock_threshold": LOW_STOCK_THRESHOLD,
    }
