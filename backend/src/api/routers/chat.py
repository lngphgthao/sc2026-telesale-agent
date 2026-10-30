import json
import logging
import re
import time
import uuid
from queue import Queue
from threading import Lock, Thread
from typing import Any, Callable, Dict, Iterator, Optional, Tuple

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from src.api.errors import ApiError, api_error_from_exception
from src.api.routers.graph_runner import (
    _public_call_brief,
    check_session_open,
    finalize_session,
    invoke_customer_turn,
    replay_turn,
    response_from_graph,
    stored_human_text,
)
from src.api.schemas import ChatEndSessionRequest, ChatRequest
from src.memory.working.postgres_store import get_postgres_memory_store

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


def _reply_chunks(text: str, words_per_chunk: int = 3) -> Iterator[str]:
    words = re.findall(r"\S+\s*", text)
    for index in range(0, len(words), words_per_chunk):
        yield "".join(words[index:index + words_per_chunk])


def _sse(item: Dict[str, Any]) -> str:
    payload = json.dumps(item, ensure_ascii=False)
    if item.get("type") == "error":
        return f"event: error\ndata: {payload}\n\n"
    return f"data: {payload}\n\n"


def _claim_turn(key: Optional[Tuple[str, str]]) -> None:
    if key is None:
        return
    with _in_flight_lock:
        if key in _in_flight:
            raise ApiError(409, "TURN_IN_PROGRESS", "This turn is still being processed.")
        _in_flight.add(key)


def _release_turn(key: Optional[Tuple[str, str]]) -> None:
    if key is not None:
        with _in_flight_lock:
            _in_flight.discard(key)


@router.post("/chat/end-session")
def end_chat_session(request: ChatEndSessionRequest):
    logger.info(
        "[SESSION] END_SESSION_REQUESTED session_id=%s customer_id=%s",
        request.session_id,
        request.customer_id,
    )
    finalized = finalize_session(
        session_id=request.session_id,
        customer_id=request.customer_id,
        customer_info=request.metadata,
    )
    status = (
        "already_finalized"
        if finalized["already_finalized"]
        else ("empty_session" if finalized["empty_session"] else "finalized")
    )
    logger.info(
        "[SESSION] FINALIZE_CONFIRMED session_id=%s status=%s finalized=%s events=%s",
        request.session_id,
        status,
        finalized["finalized"],
        finalized.get("working_events", 0),
    )
    return {
        "finalized": finalized["finalized"],
        "already_finalized": finalized["already_finalized"],
        "empty_session": finalized["empty_session"],
        "status": status,
        **finalized,
    }


@router.post("/chat")
def handle_chat(request: ChatRequest):
    started = time.perf_counter()
    turn_id = request.turn_id or str(uuid.uuid4())
    store = get_postgres_memory_store()
    check_session_open(store, request.session_id, request.customer_id)

    if request.session_id and request.turn_id:
        stored = store.get_turn(request.session_id, request.turn_id)
        if stored is not None:
            if (stored_human_text(stored) or "").strip() != request.message.strip():
                raise ApiError(
                    422,
                    "VALIDATION_ERROR",
                    "turn_id was already used with a different message.",
                )
            replay = {**replay_turn(stored), "turn_id": request.turn_id}
            if not request.stream:
                return replay
            return StreamingResponse(
                _replay_stream(replay),
                media_type="text/event-stream; charset=utf-8",
                headers=_SSE_HEADERS,
            )

    claim = (request.session_id, turn_id) if request.session_id else None
    _claim_turn(claim)
    first_token_at: Dict[str, float] = {}

    def run_turn(
        on_call_brief: Optional[Callable] = None,
        on_session_ready: Optional[Callable] = None,
        on_reply_ready: Optional[Callable] = None,
        on_tool_result: Optional[Callable] = None,
    ) -> Dict[str, Any]:
        state = invoke_customer_turn(
            customer_id=request.customer_id,
            session_id=request.session_id,
            turn_id=turn_id,
            message=request.message,
            channel=request.channel,
            customer_info=request.metadata,
            session_ended=request.session_ended,
            on_call_brief=on_call_brief,
            on_session_ready=on_session_ready,
            on_reply_ready=on_reply_ready,
            on_tool_result=on_tool_result,
        )
        response = response_from_graph(state)
        total_ms = int((time.perf_counter() - started) * 1000)
        ttft_ms = int((first_token_at.get("t", time.perf_counter()) - started) * 1000)
        response["latency"] = {"ttft_ms": min(ttft_ms, total_ms), "total_ms": total_ms}
        if response.get("session_id"):
            try:
                store.update_turn_latency(
                    response["session_id"],
                    turn_id,
                    ttft_ms=response["latency"]["ttft_ms"],
                    total_ms=total_ms,
                    input_mode=request.input_mode,
                )
            except Exception:  # noqa: BLE001 - latency is best-effort, reply already produced
                logger.warning("Could not record turn latency.", exc_info=True)
        return response

    if not request.stream:
        try:
            return run_turn()
        finally:
            _release_turn(claim)

    events: Queue = Queue()
    finished = object()

    # Thread chạy ngay (không đợi client đọc stream) để claim luôn được giải phóng.
    def start_turn() -> None:
        def emit_tokens(text: str) -> None:
            first_token_at.setdefault("t", time.perf_counter())
            for chunk in _reply_chunks(text):
                events.put({"type": "token", "delta": chunk})

        def run_streamed_turn():
            tokens_sent = False

            def on_reply_ready(text: str) -> None:
                nonlocal tokens_sent
                tokens_sent = True
                emit_tokens(text)

            try:
                response = run_turn(
                    on_call_brief=lambda brief: events.put(
                        {"type": "call_brief", "call_brief": _public_call_brief(brief)}
                    ),
                    on_session_ready=lambda session_id: events.put(
                        {"type": "session", "session_id": session_id, "turn_id": turn_id}
                    ),
                    on_reply_ready=on_reply_ready,
                    on_tool_result=lambda tool: events.put({"type": "tool_call", **tool}),
                )
                if not tokens_sent:
                    emit_tokens(response["reply"])
                for memory_event in _turn_memory_events(store, response):
                    events.put({"type": "memory_event", "memory_event": memory_event})
                events.put({"type": "response", "text": response["reply"], **response})
            except Exception as exc:  # noqa: BLE001 - reported to the client as an SSE error
                logger.exception("Chat streaming pipeline failed")
                api_error = api_error_from_exception(exc)
                events.put(
                    {
                        "type": "error",
                        "error": {"code": api_error.code, "message": api_error.message},
                    }
                )
            finally:
                _release_turn(claim)
                events.put(finished)

        Thread(target=run_streamed_turn, daemon=True).start()

    def stream_events():
        try:
            while True:
                item = events.get()
                if item is finished:
                    break
                yield _sse(item)
        except GeneratorExit:
            logger.debug("Chat stream closed by client before completion.")
        yield 'data: {"done": true}\n\n'

    start_turn()
    return StreamingResponse(
        stream_events(),
        media_type="text/event-stream; charset=utf-8",
        headers=_SSE_HEADERS,
    )


def _turn_memory_events(store, response: Dict[str, Any]) -> list:
    """Sự kiện bộ nhớ của lượt vừa ghi, cũ trước mới sau."""
    if not response.get("session_id") or not response.get("turn_number"):
        return []
    try:
        events = store.list_memory_events(
            session_id=response["session_id"],
            turn_number=response["turn_number"],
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
    yield _sse({"type": "response", "text": replay["reply"], **replay})
    yield 'data: {"done": true}\n\n'
