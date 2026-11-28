"""Khuyến mãi và chính sách cho màn hình tham chiếu; trạng thái luôn tính theo ngày ``on``."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query

from vectoriis.api.errors import ApiError
from vectoriis.api.pagination import decode_cursor, encode_cursor, limit_param
from vectoriis.api.read_cache import cached
from vectoriis.api.schemas import PoliciesPage, PolicyDetail, PolicyStatus, PromotionsPage, PromotionStatus
from vectoriis.modules.memory.working.postgres_store import DEFAULT_CALL_DATE, get_postgres_memory_store
from vectoriis.modules.commerce import read_repository

router = APIRouter()
_DEFAULT_ON = date.fromisoformat(DEFAULT_CALL_DATE)


def _page_by_key(rows: List[Dict[str, Any]], key: str, cursor: Optional[str], limit: int) -> Dict[str, Any]:
    """Phân trang danh sách đã sắp theo ``key`` tăng dần; con trỏ là giá trị ``key`` cuối trang."""
    after = decode_cursor(cursor)
    if after is not None and not isinstance(after, str):
        raise ApiError(400, "INVALID_CURSOR", "Cursor is malformed.")
    remaining = [row for row in rows if after is None or row[key] > after]
    page = remaining[:limit]
    return {
        "data": page,
        "next_cursor": encode_cursor(page[-1][key]) if len(remaining) > limit else None,
    }


@router.get("/promotions", response_model=PromotionsPage)
def list_promotions(
    on: date = Query(_DEFAULT_ON),
    status: Optional[PromotionStatus] = Query(None),
    sku: Optional[str] = Query(None, max_length=64),
    limit: int = Depends(limit_param),
    cursor: Optional[str] = Query(None),
) -> Dict[str, Any]:
    engine = get_postgres_memory_store().engine
    rows = cached(
        (engine, "promotions", on.isoformat(), status, sku),
        lambda: read_repository.list_promotions(engine, on=on.isoformat(), status=status, sku=sku),
    )
    return _page_by_key(rows, "promo_code", cursor, limit)


@router.get("/policies", response_model=PoliciesPage)
def list_policies(
    on: date = Query(_DEFAULT_ON),
    status: Optional[PolicyStatus] = Query(None),
    limit: int = Depends(limit_param),
    cursor: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Không bao giờ trả tài liệu ``internal`` (giá nhập, nội quy nhân viên)."""
    engine = get_postgres_memory_store().engine
    rows = cached(
        (engine, "policies", on.isoformat(), status),
        lambda: read_repository.list_policies(engine, on=on.isoformat(), status=status),
    )
    return _page_by_key(rows, "policy_id", cursor, limit)


@router.get("/policies/{policy_id}", response_model=PolicyDetail)
def get_policy(policy_id: str, on: date = Query(_DEFAULT_ON)) -> Dict[str, Any]:
    engine = get_postgres_memory_store().engine
    policy = cached(
        (engine, "policy", policy_id, on.isoformat()),
        lambda: read_repository.get_policy(engine, policy_id, on=on.isoformat()),
    )
    if policy is None:
        raise ApiError(404, "POLICY_NOT_FOUND", "Policy not found.")
    return policy
