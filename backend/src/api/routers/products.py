"""Danh mục và tồn kho cho sidebar vận hành (giá niêm yết, không có KM)."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query

from src.api.errors import ApiError
from src.api.pagination import decode_cursor, encode_cursor, limit_param
from src.api.schemas import ProductsPage
from src.memory.working.postgres_store import DEFAULT_CALL_DATE, get_postgres_memory_store
from src.services import read_repository

router = APIRouter()


@router.get("/products", response_model=ProductsPage)
def list_products(
    query: Optional[str] = Query(None, max_length=100),
    category: Optional[str] = Query(None, max_length=100),
    on: date = Query(date.fromisoformat(DEFAULT_CALL_DATE)),
    limit: int = Depends(limit_param),
    cursor: Optional[str] = Query(None),
) -> Dict[str, Any]:
    products = read_repository.list_products(
        get_postgres_memory_store().engine,
        on=on.isoformat(),
        query=query.strip() if query else None,
        category=category.strip() if category else None,
    )
    after = decode_cursor(cursor)
    if after is not None and not isinstance(after, str):
        raise ApiError(400, "INVALID_CURSOR", "Cursor is malformed.")
    remaining = [item for item in products if after is None or item["sku"] > after]
    page = remaining[:limit]
    return {
        "data": page,
        "next_cursor": encode_cursor(page[-1]["sku"]) if len(remaining) > limit else None,
        "inventory_summary": read_repository.inventory_summary(products),
    }
