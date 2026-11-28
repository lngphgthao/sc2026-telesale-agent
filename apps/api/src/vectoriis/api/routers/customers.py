"""Màn hình vận hành: danh bạ, hồ sơ khách, đơn, lịch gọi lại và dòng thời gian bộ nhớ."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from vectoriis.api.errors import ApiError
from vectoriis.api.pagination import decode_cursor, encode_cursor, limit_param
from vectoriis.api.schemas import CallbacksPage, CustomerResponse, CustomersPage, MemoryEventsPage, MemoryLayer, OrdersPage
from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store
from vectoriis.modules.commerce import read_repository

router = APIRouter()


def _require_customer(customer_id: str) -> Dict[str, Any]:
    customer = read_repository.get_customer(get_postgres_memory_store().engine, customer_id)
    if customer is None:
        raise ApiError(404, "CUSTOMER_NOT_FOUND", "Customer not found.")
    return customer


def _page_after(
    rows: List[Dict[str, Any]],
    cursor: Optional[str],
    limit: int,
    key: Callable[[Dict[str, Any]], List[Any]],
) -> Dict[str, Any]:
    """Phân trang danh sách đã sắp xếp theo ``key`` bằng con trỏ của phần tử cuối trang trước."""
    after = decode_cursor(cursor)
    if after is not None:
        positions = [index for index, row in enumerate(rows) if key(row) == after]
        if not positions:
            raise ApiError(400, "INVALID_CURSOR", "Cursor is malformed.")
        rows = rows[positions[0] + 1:]
    page = rows[:limit]
    next_cursor = encode_cursor(key(page[-1])) if len(rows) > limit else None
    return {"data": page, "next_cursor": next_cursor}


@router.get("/customers", response_model=CustomersPage)
def list_customers(
    query: Optional[str] = Query(None, max_length=100),
    limit: int = Depends(limit_param),
    cursor: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Danh bạ theo ``customer_id``; SĐT chỉ trả dạng đã che."""
    after = decode_cursor(cursor)
    if after is not None and not isinstance(after, str):
        raise ApiError(400, "INVALID_CURSOR", "Cursor is malformed.")
    rows = read_repository.list_customers(
        get_postgres_memory_store().engine, query=query.strip() if query else None
    )
    remaining = [row for row in rows if after is None or row["customer_id"] > after]
    page = remaining[:limit]
    next_cursor = encode_cursor(page[-1]["customer_id"]) if len(remaining) > limit else None
    return {"data": page, "next_cursor": next_cursor}


class LoginLookup(BaseModel):
    channel: Literal["Facebook", "Zalo", "Phone"]
    identity: str = Field(min_length=1, max_length=100)


@router.post("/customers/lookup")
def lookup_customer(request: LoginLookup) -> Dict[str, bool]:
    """Whether the sign-in identity belongs to a known customer. Returns no customer data."""
    from vectoriis.modules.commerce.repository import _is_valid_phone, _normalize_phone, crm_get_customer

    identity = request.identity.strip()
    if request.channel == "Phone":
        phone = _normalize_phone(identity)
        if not _is_valid_phone(phone):
            return {"found": False}
        arguments = {"phone": phone}
    else:
        arguments = {"zalo_id" if request.channel == "Zalo" else "fb_id": identity}
    result = crm_get_customer.invoke(arguments)
    if result.get("error"):
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "Customer lookup is unavailable.")
    # A phone shared by several profiles is still a known one; the chat asks who is calling.
    return {"found": bool(result.get("found") or result.get("ambiguous") or result.get("identity_conflict"))}


@router.get("/customers/{customer_id}", response_model=CustomerResponse)
def get_customer(customer_id: str) -> Dict[str, Any]:
    customer = _require_customer(customer_id)
    customer["profile_facts"] = read_repository.list_active_profile_facts(
        get_postgres_memory_store().engine, customer_id
    )
    return customer


@router.get("/customers/{customer_id}/orders", response_model=OrdersPage)
def list_customer_orders(
    customer_id: str,
    limit: int = Depends(limit_param),
    cursor: Optional[str] = Query(None),
) -> Dict[str, Any]:
    _require_customer(customer_id)
    orders = read_repository.list_orders(get_postgres_memory_store().engine, customer_id)
    return _page_after(orders, cursor, limit, lambda row: [row["order_id"]])


@router.get("/customers/{customer_id}/callbacks", response_model=CallbacksPage)
def list_customer_callbacks(
    customer_id: str,
    limit: int = Depends(limit_param),
    cursor: Optional[str] = Query(None),
) -> Dict[str, Any]:
    _require_customer(customer_id)
    callbacks = read_repository.list_callbacks(get_postgres_memory_store().engine, customer_id)
    return _page_after(callbacks, cursor, limit, lambda row: [row["callback_id"]])


@router.get("/customers/{customer_id}/memory-events", response_model=MemoryEventsPage)
def list_customer_memory_events(
    customer_id: str,
    session_id: Optional[str] = Query(None),
    layer: Optional[MemoryLayer] = Query(None),
    limit: int = Depends(limit_param),
    cursor: Optional[str] = Query(None),
) -> Dict[str, Any]:
    _require_customer(customer_id)
    before = decode_cursor(cursor)
    if before is not None and not (
        isinstance(before, list) and len(before) == 2 and all(isinstance(v, str) for v in before)
    ):
        raise ApiError(400, "INVALID_CURSOR", "Cursor is malformed.")
    events = get_postgres_memory_store().list_memory_events(
        customer_id=customer_id,
        session_id=session_id,
        layer=layer,
        before=tuple(before) if before else None,
        limit=limit + 1,
    )
    page = events[:limit]
    next_cursor = (
        encode_cursor([page[-1]["occurred_at"] or "", page[-1]["event_id"]])
        if len(events) > limit
        else None
    )
    return {"data": page, "next_cursor": next_cursor}
