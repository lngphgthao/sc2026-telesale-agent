"""Phiên gọi/chat: mở phiên kèm nhận diện khách, đọc lại phiên và transcript."""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query

from src.api.errors import ApiError
from src.api.pagination import decode_cursor, encode_cursor, limit_param
from src.api.routers.graph_runner import _public_call_brief
from src.api.schemas import (
    CustomerSummary,
    SessionCreateRequest,
    SessionResponse,
    TurnItem,
    TurnsPage,
)
from src.memory.pii import mask_phone
from src.memory.working.postgres_store import get_postgres_memory_store, iso
from src.services import read_repository

router = APIRouter()


def _resolve_identity(identity) -> tuple[str, Optional[Dict[str, Any]]]:
    """Tra CRM bằng tool ``crm.get_customer``; không bao giờ trả ứng viên khi trùng SĐT."""
    from src.tools.tool_repository import _is_valid_phone, _normalize_phone, crm_get_customer

    if identity is None or not (identity.phone or identity.zalo_id or identity.fb_id):
        return "needs_input", None
    phone = None
    if identity.phone:
        phone = _normalize_phone(identity.phone)
        if not _is_valid_phone(phone):
            raise ApiError(
                422,
                "VALIDATION_ERROR",
                "Invalid request.",
                {"errors": [{"loc": ["body", "identity", "phone"], "msg": "Invalid Vietnamese phone number.", "type": "value_error"}]},
            )
    result = crm_get_customer.invoke(
        {"phone": phone, "zalo_id": identity.zalo_id, "fb_id": identity.fb_id}
    )
    if result.get("error"):
        raise ApiError(503, "UPSTREAM_UNAVAILABLE", "Customer lookup is unavailable.")
    if result.get("ambiguous") or result.get("identity_conflict"):
        return "ambiguous", None
    if not result.get("found"):
        return "not_found", None
    return ("resolved" if result.get("name") else "needs_input"), result


@router.post("/sessions", status_code=201, response_model=SessionResponse)
def create_session(request: SessionCreateRequest) -> Dict[str, Any]:
    """Mở phiên. Không idempotent: gọi lại chỉ tạo thêm một phiên rỗng."""
    from src.graph.nodes.input_nodes import build_call_brief_node

    started = time.perf_counter()
    identity_status, crm = _resolve_identity(request.identity)
    store = get_postgres_memory_store()
    call_date = request.call_date.isoformat()
    session_id = store.create_session(request.channel, call_date=call_date)
    customer = None
    call_brief = None
    if crm:
        store.ensure_session(
            session_id=session_id, customer_id=crm["customer_id"], channel=request.channel
        )
        customer = CustomerSummary(
            customer_id=crm["customer_id"],
            name=crm.get("name"),
            honorific=crm.get("honorific"),
            phone_masked=mask_phone(crm.get("phone")),
        )
        if identity_status == "resolved":
            brief = build_call_brief_node(
                {
                    "messages": [],
                    "customer_id": crm["customer_id"],
                    "session_id": session_id,
                    "customer_info": {
                        "phone": crm.get("phone"),
                        "name": crm.get("name"),
                        "honorific": crm.get("honorific"),
                        "channel": request.channel,
                        # Latency Call Brief tính từ lúc nhận diện (gồm tra CRM).
                        "_call_brief_started_perf": started,
                    },
                }
            )["call_brief"]
            call_brief = _public_call_brief(brief)
    return {
        "session_id": session_id,
        "status": "active",
        "channel": request.channel,
        "call_date": call_date,
        "identity_status": identity_status,
        "customer": customer,
        "call_brief": call_brief,
    }


def _require_session(session_id: str) -> Dict[str, Any]:
    session = get_postgres_memory_store().get_session(session_id)
    if session is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "Session not found.")
    return session


@router.get("/sessions/{session_id}", response_model=SessionResponse)
def get_session(session_id: str) -> Dict[str, Any]:
    session = _require_session(session_id)
    store = get_postgres_memory_store()
    customer = (
        read_repository.get_customer(store.engine, session["customer_id"])
        if session["customer_id"]
        else None
    )
    return {
        "session_id": session["session_id"],
        "status": session["status"],
        "channel": session["channel"],
        "call_date": iso(session["call_date"]),
        "started_at": iso(session["started_at"]),
        "ended_at": iso(session["ended_at"]),
        "outcome": session["outcome"],
        "identity_status": "resolved" if customer else None,
        "customer": customer,
        "call_brief": _public_call_brief(session["call_brief_json"]),
    }


@router.get("/sessions/{session_id}/turns", response_model=TurnsPage)
def list_session_turns(
    session_id: str,
    limit: int = Depends(limit_param),
    cursor: Optional[str] = Query(None),
) -> Dict[str, Any]:
    _require_session(session_id)
    after = decode_cursor(cursor)
    if after is not None and not isinstance(after, int):
        raise ApiError(400, "INVALID_CURSOR", "Cursor is malformed.")
    rows = get_postgres_memory_store().list_turns(
        session_id, limit=limit + 1, after_turn_number=after or 0
    )
    page = rows[:limit]
    data = [
        TurnItem(
            turn_id=str(row["trace_json"].get("client_turn_id") or row["turn_id"]),
            turn_number=row["turn_number"],
            created_at=iso(row["created_at"]),
            customer_text=row["input_masked"],
            agent_text=row["assistant_output_masked"],
            is_handoff=bool((row["trace_json"].get("status") or {}).get("is_handoff")),
            latency={"ttft_ms": row["ttft_ms"], "total_ms": row["total_latency_ms"]},
        )
        for row in page
    ]
    next_cursor = encode_cursor(page[-1]["turn_number"]) if len(rows) > limit else None
    return {"data": data, "next_cursor": next_cursor}
