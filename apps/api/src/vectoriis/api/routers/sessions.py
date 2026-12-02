"""Phiên gọi/chat: mở phiên kèm nhận diện khách, danh sách/thống kê, lượt hội thoại và kết thúc phiên."""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import date
from queue import Queue
from contextvars import copy_context
from threading import Lock, Thread
from typing import Any, Callable, Dict, Iterator, Literal, Optional, Tuple

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import StreamingResponse

from vectoriis.api.gateway import dedup, rate_limit
from vectoriis.api.gateway.pii_tagging import pii_labels
from vectoriis.api.errors import ApiError, api_error_from_exception
from vectoriis.api.pagination import decode_cursor, encode_cursor, limit_param
from vectoriis.api.routers.graph_runner import _public_call_brief, check_session_open, finalize_session, invoke_customer_turn, replay_turn, response_from_graph, stored_human_text
from vectoriis.api.schemas import Channel, CustomerSummary, SessionCreateRequest, SessionEndRequest, SessionEndResult, SessionResponse, SessionsPage, SessionStats, TurnCreateRequest, TurnItem, TurnResult, TurnsPage
from vectoriis.common.privacy import mask_phone
from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store, iso
from vectoriis.modules.commerce import read_repository

router = APIRouter()
logger = logging.getLogger(__name__)

# shortcut: lượt đang chạy chỉ được ghi nhận trong process (đủ cho demo M1 một
# process); cần khóa phân tán hoặc hàng "in_progress" trong DB khi chạy nhiều worker.
_in_flight: set = set()
_in_flight_lock = Lock()

_SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}
_SSE_MEDIA_TYPE = "text/event-stream; charset=utf-8"


def _resolve_identity(identity) -> tuple[str, Optional[Dict[str, Any]]]:
    """Tra CRM bằng tool ``crm.get_customer``; không bao giờ trả ứng viên khi trùng SĐT."""
    from vectoriis.modules.commerce.repository import _is_valid_phone, _normalize_phone, crm_get_customer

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
    from vectoriis.agent.nodes.input_nodes import build_call_brief_node

    from vectoriis.agent.timing import current_timing
    from vectoriis.agent.nodes.input_nodes import _recognize_brief_phone
    collector = current_timing.get()
    if request.identity and request.identity.phone:
        _recognize_brief_phone(request.identity.phone)
        if collector and "phone_recognized" in collector.marks:
            collector.marks["phone_recognized"] = collector.started_ns
    identity_status, crm = _resolve_identity(request.identity)
    if crm:
        _recognize_brief_phone(crm.get("phone"))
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


@router.get("/sessions", response_model=SessionsPage)
def list_sessions(
    status: Optional[Literal["active", "ended"]] = Query(None),
    channel: Optional[Channel] = Query(None),
    customer_id: Optional[str] = Query(None, max_length=64),
    outcome: Optional[str] = Query(None, max_length=32),
    limit: int = Depends(limit_param),
    cursor: Optional[str] = Query(None),
) -> Dict[str, Any]:
    """Hộp thư phiên, mới nhất trước; con trỏ là ``[started_at, session_id]``."""
    after = decode_cursor(cursor)
    if after is not None and not (
        isinstance(after, list) and len(after) == 2 and all(isinstance(v, str) for v in after)
    ):
        raise ApiError(400, "INVALID_CURSOR", "Cursor is malformed.")
    engine = get_postgres_memory_store().engine
    # shortcut: lọc/phân trang trong Python sau khi tải toàn bộ phiên; chuyển sang keyset SQL khi dữ liệu lớn.
    rows = read_repository.list_sessions(
        engine, status=status, channel=channel, customer_id=customer_id, outcome=outcome
    )
    key = lambda row: (row["started_at"] or "", row["session_id"])  # noqa: E731
    remaining = [row for row in rows if after is None or key(row) < tuple(after)]
    page = read_repository.attach_turn_summaries(engine, remaining[:limit])
    next_cursor = encode_cursor(list(key(page[-1]))) if len(remaining) > limit else None
    return {"data": page, "next_cursor": next_cursor}


# Khai báo trước ``/sessions/{session_id}`` để "stats" không bị hiểu là mã phiên.
@router.get("/sessions/stats", response_model=SessionStats)
def get_session_stats(on: Optional[date] = Query(None)) -> Dict[str, Any]:
    return read_repository.session_stats(
        get_postgres_memory_store().engine, call_date=on.isoformat() if on else None
    )


def _require_session(session_id: str) -> Dict[str, Any]:
    session = get_postgres_memory_store().get_session(session_id)
    if session is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "Session not found.")
    return session


@router.get("/sessions/{session_id}", response_model=SessionResponse)
def get_session(session_id: str) -> Dict[str, Any]:
    """``identity_status`` khi đọc lại chỉ là ``resolved`` hoặc ``null``: trạng thái trùng SĐT không được lưu."""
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
            is_handoff=read_repository.turn_is_handoff(row["trace_json"]),
            latency={"ttft_ms": row["ttft_ms"], "total_ms": row["total_latency_ms"]},
        )
        for row in page
    ]
    next_cursor = encode_cursor(page[-1]["turn_number"]) if len(rows) > limit else None
    return {"data": data, "next_cursor": next_cursor}


def _reply_chunks(text: str, words_per_chunk: int = 3) -> Iterator[str]:
    words = re.findall(r"\S+\s*", text)
    for index in range(0, len(words), words_per_chunk):
        yield "".join(words[index:index + words_per_chunk])


def _sse(item: Dict[str, Any]) -> str:
    payload = json.dumps(item, ensure_ascii=False)
    return f"event: {item['type']}\ndata: {payload}\n\n"


_SSE_DONE = _sse({"type": "done"})


def _claim_turn(key: Tuple[str, str]) -> None:
    with _in_flight_lock:
        if key in _in_flight:
            raise ApiError(409, "TURN_IN_PROGRESS", "This turn is still being processed.")
        _in_flight.add(key)


def _release_turn(key: Tuple[str, str]) -> None:
    with _in_flight_lock:
        _in_flight.discard(key)


def session_has_in_flight(session_id: str) -> bool:
    """True khi process này đang chạy ít nhất một lượt của phiên."""
    with _in_flight_lock:
        return any(sid == session_id for sid, _tid in _in_flight)


def _turn_result(response: Dict[str, Any], session_id: str, turn_id: str) -> Dict[str, Any]:
    return TurnResult(
        session_id=response.get("session_id") or session_id,
        turn_id=turn_id,
        turn_number=response.get("turn_number"),
        reply=response["reply"],
        is_handoff=bool(response.get("is_handoff")),
        handoff_reason=response.get("handoff_reason"),
        call_brief=response.get("call_brief"),
        current_product_sku=response.get("current_product_sku"),
        latency=response.get("latency") or {},
    ).model_dump()


def _wants_stream(http_request: Request) -> bool:
    return "text/event-stream" in http_request.headers.get("accept", "")


@router.post("/sessions/{session_id}/turns", response_model=TurnResult)
def create_turn(session_id: str, request: TurnCreateRequest, http_request: Request):
    """Chạy một lượt khách. ``Accept: text/event-stream`` trả SSE, ngược lại trả ``TurnResult``.

    ``turn_id`` là idempotency key: cùng ``turn_id`` + cùng nội dung thì phát lại lượt đã lưu,
    khác nội dung thì 422 ``IDEMPOTENCY_KEY_REUSED``; lượt đang chạy thì 409 ``TURN_IN_PROGRESS``.
    """
    from vectoriis.agent.timing import current_timing
    collector = current_timing.get()
    execution_context = copy_context()
    received_ns = http_request.scope.get("sc2026_received_ns", time.perf_counter_ns())
    stream = _wants_stream(http_request)
    store = get_postgres_memory_store()
    session = _require_session(session_id)
    check_session_open(store, session_id, request.customer_id)
    turn_id = request.turn_id

    stored = store.get_turn(session_id, turn_id)
    # Lượt được giữ chỗ trước khi chạy graph: chưa có message nghĩa là chưa hoàn tất.
    if stored is not None and stored_human_text(stored) is not None:
        if (stored_human_text(stored) or "").strip() != request.message.strip():
            raise ApiError(
                422,
                "IDEMPOTENCY_KEY_REUSED",
                "turn_id was already used with a different message.",
            )
        replay = _turn_result(replay_turn(stored), session_id, turn_id)
        if not stream:
            return replay
        return StreamingResponse(
            _replay_stream(replay), media_type=_SSE_MEDIA_TYPE, headers=_SSE_HEADERS
        )

    rate_limit.enforce(http_request, session_id=session_id,
                       customer_id=request.customer_id or session.get("customer_id"))
    labels = pii_labels(request.message)
    if labels:
        logger.debug("[GATEWAY] session_id=%s pii=%s", session_id, ",".join(labels))
    claim = (session_id, turn_id)
    _claim_turn(claim)
    # The same text already running under another turn_id is a double send, not a new turn.
    duplicate_key = dedup.content_key(session_id, request.message)
    owner, duplicate = dedup.claim(duplicate_key)
    if not owner:
        _release_turn(claim)
        raise ApiError(409, "TURN_IN_PROGRESS", "The same message is still being processed.", {"duplicate": True})

    def release_claims() -> None:
        _release_turn(claim)
        dedup.release(duplicate_key, duplicate)

    def run_turn(
        on_call_brief: Optional[Callable] = None,
        on_session_ready: Optional[Callable] = None,
        on_reply_ready: Optional[Callable] = None,
        on_tool_result: Optional[Callable] = None,
        on_ack: Optional[Callable] = None,
        on_status: Optional[Callable] = None,
    ) -> Dict[str, Any]:
        state = invoke_customer_turn(
            customer_id=request.customer_id or session.get("customer_id"),
            session_id=session_id,
            turn_id=turn_id,
            retry_key=turn_id,
            message=request.message,
            channel=session.get("channel") or "web_chat",
            customer_info=request.metadata,
            on_call_brief=on_call_brief,
            on_session_ready=on_session_ready,
            request_started_ns=received_ns,
            input_mode=request.input_mode,
            on_reply_ready=on_reply_ready,
            on_tool_result=on_tool_result,
            **({"on_ack": on_ack} if on_ack else {}),
            **({"on_status": on_status} if on_status else {}),
        )
        response = response_from_graph(state)
        if collector:
            collector.mark("response_ready")
        return _turn_result(response, session_id, turn_id)

    if not stream:
        try:
            return run_turn()
        finally:
            release_claims()

    events: Queue = Queue()
    finished = object()

    def emit_tokens(text: str) -> None:
        for chunk in _reply_chunks(text):
            events.put({"type": "token", "delta": chunk})

    # Thread chạy ngay (không đợi client đọc stream) để claim luôn được giải phóng.
    def run_streamed_turn() -> None:
        tokens_sent = False

        def on_reply_ready(text: str) -> None:
            nonlocal tokens_sent
            tokens_sent = True
            emit_tokens(text)

        try:
            result = run_turn(
                on_call_brief=lambda brief: events.put(
                    {"type": "call_brief", "call_brief": _public_call_brief(brief)}
                ),
                on_session_ready=lambda ready_id: events.put(
                    {"type": "session", "session_id": ready_id, "turn_id": turn_id}
                ),
                on_reply_ready=on_reply_ready,
                on_tool_result=lambda tool: events.put({"type": "tool_call", **tool}),
                on_ack=lambda text: events.put({"type": "ack", "text": text}),
                on_status=lambda stage: events.put({"type": "status", "stage": stage}),
            )
            if not tokens_sent:
                emit_tokens(result["reply"])
            for memory_event in _turn_memory_events(store, result):
                events.put({"type": "memory_event", "memory_event": memory_event})
            events.put({"type": "response", **result})
        except Exception as exc:  # noqa: BLE001 - reported to the client as an SSE error
            logger.exception("Turn streaming pipeline failed")
            api_error = api_error_from_exception(exc)
            events.put(
                {
                    "type": "error",
                    "error": {
                        "code": api_error.code,
                        "message": api_error.message,
                        "details": api_error.details,
                    },
                }
            )
        finally:
            release_claims()
            events.put(finished)

    def stream_events():
        try:
            while True:
                item = events.get()
                if item is finished:
                    break
                yield _sse(item)
        except GeneratorExit:
            logger.debug("Turn stream closed by client before completion.")
            return
        yield _SSE_DONE

    Thread(target=execution_context.run, args=(run_streamed_turn,), daemon=True).start()
    return StreamingResponse(stream_events(), media_type=_SSE_MEDIA_TYPE, headers=_SSE_HEADERS)


def _turn_memory_events(store, result: Dict[str, Any]) -> list:
    """Sự kiện bộ nhớ của lượt vừa ghi, cũ trước mới sau."""
    if not result.get("turn_number"):
        return []
    try:
        events = store.list_memory_events(
            session_id=result["session_id"],
            turn_number=result["turn_number"],
            limit=50,
        )
    except Exception:  # noqa: BLE001 - the timeline is optional for the chat reply
        logger.warning("Could not read memory events for the turn.", exc_info=True)
        return []
    return list(reversed(events))


def _replay_stream(replay: Dict[str, Any]) -> Iterator[str]:
    yield _sse({"type": "session", "session_id": replay["session_id"], "turn_id": replay["turn_id"]})
    for chunk in _reply_chunks(replay["reply"]):
        yield _sse({"type": "token", "delta": chunk})
    yield _sse({"type": "response", **replay})
    yield _SSE_DONE


@router.post("/sessions/{session_id}/end", response_model=SessionEndResult)
def end_session(
    session_id: str, request: Optional[SessionEndRequest] = Body(None)
) -> Dict[str, Any]:
    """Kết thúc và ghi episodic/profile. Idempotent: gọi lại trả ``already_finalized``."""
    request = request or SessionEndRequest()
    finalized = finalize_session(
        session_id=session_id,
        customer_id=request.customer_id,
        customer_info=request.metadata,
    )
    logger.info(
        "[SESSION] FINALIZE session_id=%s status=%s events=%s",
        session_id,
        finalized["status"],
        finalized.get("working_events", 0),
    )
    return {
        "session_id": finalized["session_id"],
        "status": finalized["status"],
        "outcome": finalized.get("episode_outcome"),
        "episode_written": finalized.get("episode") is not None,
        "working_events": int(finalized.get("working_events") or 0),
        "profile_facts_written": list(finalized.get("profile_facts_written") or []),
        "persistence_warning": finalized.get("persistence_warning"),
    }
