from contextvars import copy_context

import json
import logging
import time
from queue import Queue
from threading import Thread
from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from pydantic import field_validator
from typing import Optional, Dict, Any
from vectoriis.api.gateway import dedup, rate_limit
from vectoriis.api.routers.graph_runner import _public_call_brief, finalize_session, invoke_customer_turn, response_from_graph
from vectoriis.common.identifiers import is_valid_retry_key, is_valid_turn_id

router = APIRouter()
logger = logging.getLogger(__name__)

class ChatRequest(BaseModel):
    customer_id: str
    message: str
    channel: Optional[str] = "chat"
    metadata: Optional[Dict[str, Any]] = None
    stream: bool = False
    session_id: Optional[str] = None
    turn_id: Optional[str] = None
    retry_key: Optional[str] = None
    session_ended: bool = False
    # Evaluation identifiers are explicit and never inferred from session_id.
    eval_metadata: Optional[Dict[str, Any]] = None
    eval_context_id: Optional[str] = None

    @field_validator("turn_id")
    @classmethod
    def validate_turn_id(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not is_valid_turn_id(value):
            raise ValueError("turn_id must be S######-T### or a legacy T + 22 URL-safe characters.")
        return value

    @field_validator("retry_key")
    @classmethod
    def validate_retry_key(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not is_valid_retry_key(value):
            raise ValueError("retry_key must be R followed by 22 URL-safe characters.")
        return value

class ChatEndSessionRequest(BaseModel):
    session_id: str
    customer_id: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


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
def handle_chat(request: ChatRequest, http_request: Request = None, x_sc2026_eval_token: Optional[str] = Header(default=None)):
    received_ns = http_request.scope.get("sc2026_received_ns", time.perf_counter_ns()) if http_request else time.perf_counter_ns()
    from vectoriis.agent.timing import current_timing
    collector = current_timing.get()
    execution_context = copy_context()
    rate_limit.enforce(http_request, session_id=request.session_id, customer_id=request.customer_id,
                       eval_token=x_sc2026_eval_token if isinstance(x_sc2026_eval_token, str) else None)
    from vectoriis.eval.context import scope
    from vectoriis.eval.environment import authorize, enabled
    current = None
    if request.eval_context_id:
        authorize(x_sc2026_eval_token)
        from vectoriis.eval.service import claim_request
        current, cached = claim_request(request.eval_context_id, request.model_dump())
        if cached is not None:
            if collector:
                collector.mark("replayed")
                collector.mark("response_ready")
            if request.stream:
                def replay():
                    yield "data: " + json.dumps({"type": "response", "text": cached["reply"], **cached}, ensure_ascii=False) + "\n\n"
                    yield 'data: {"done": true}\n\n'
                return StreamingResponse(replay(), media_type="text/event-stream")
            return cached

    # Without an idempotency key, the same text arriving twice at once is one turn.
    duplicate_key = (dedup.content_key(request.session_id, request.message, request.session_ended)
                     if request.session_id and not (request.retry_key or request.turn_id or request.eval_context_id) else None)

    def run_turn(on_call_brief=None, on_session_ready=None, on_answer_segment=None, on_ack=None):
        work = lambda: run_graph_turn(on_call_brief, on_session_ready, on_answer_segment, on_ack)
        return dedup.run_once(duplicate_key, work) if duplicate_key else work()

    def run_graph_turn(on_call_brief, on_session_ready, on_answer_segment, on_ack):
        token = scope.set(current) if current else None
        try:
            return execute_turn(on_call_brief, on_session_ready, on_answer_segment, on_ack)
        except Exception as error:
            if current:
                from vectoriis.eval.service import finish_request
                from vectoriis.eval.trace_export import mask
                finish_request(request.eval_context_id, request.eval_metadata, None, mask(f"{type(error).__name__}: {error}"))
            raise
        finally:
            if token is not None:
                scope.reset(token)

    def execute_turn(on_call_brief, on_session_ready, on_answer_segment, on_ack):
        kwargs = dict(
            customer_id=request.customer_id,
            session_id=request.session_id,
            turn_id=request.turn_id,
            retry_key=request.retry_key,
            message=request.message,
            channel=request.channel or "web_chat",
            customer_info=current.identity_metadata if current else request.metadata,
            session_ended=request.session_ended,
            on_call_brief=on_call_brief,
            on_session_ready=on_session_ready,
            eval_metadata=request.eval_metadata,
            request_started_ns=received_ns,
        )
        if on_answer_segment:
            kwargs["on_answer_segment"] = on_answer_segment
        if on_ack:
            kwargs["on_ack"] = on_ack
        state = invoke_customer_turn(**kwargs)
        response = response_from_graph(state)
        if state.get("_execution_status"):
            response["execution_status"] = state["_execution_status"]
        if current:
            response["eval_trace"] = state.get("_eval_trace")
            response["eval_evidence"] = state.get("_eval_evidence")
            from vectoriis.eval.service import finish_request
            finish_request(request.eval_context_id, request.eval_metadata, response)
        if collector:
            collector.mark("response_ready")
            if isinstance(response.get("eval_evidence"), dict):
                response["eval_evidence"].update(collector.snapshot())
        return response

    if request.stream:
        def stream_events():
            events = Queue()
            finished = object()
            seq = 0

            def emit_segment(text):
                nonlocal seq
                seq += 1
                events.put({"type": "delta", "seq": seq, "session_id": request.session_id, "text": text})

            def emit_call_brief(brief):
                events.put(
                    {
                        "type": "call_brief",
                        "call_brief": _public_call_brief(brief),
                    }
                )

            def emit_session_id(session_id):
                events.put({"type": "session", "session_id": session_id})

            def run_streamed_turn():
                try:
                    response = run_turn(
                        on_call_brief=emit_call_brief,
                        on_session_ready=emit_session_id,
                        on_answer_segment=emit_segment,
                        on_ack=lambda text: events.put({"type": "ack", "text": text}),
                    )
                    if response.get("execution_status", {}).get("status") == "incomplete":
                        events.put({"type": "warning", "code": response["execution_status"]["error_code"],
                                    "session_id": response.get("session_id"), "turn_id": response.get("turn_id"),
                                    "eval_metadata": request.eval_metadata})
                    events.put(
                        {
                            "type": "response",
                            "text": response["reply"],
                            **response,
                        }
                    )
                except Exception as exc:
                    logger.exception("Chat streaming pipeline failed")
                    events.put(
                        {
                            "type": "error",
                            "code": getattr(exc, "execution_diagnostics", {}).get("code", "graph_execution_failed"),
                            "session_id": getattr(exc, "execution_diagnostics", {}).get("session_id", request.session_id),
                            "turn_id": getattr(exc, "execution_diagnostics", {}).get("turn_id", request.turn_id),
                            "eval_metadata": request.eval_metadata,
                            "diagnostics": getattr(exc, "execution_diagnostics", {}) if current else {},
                            "error": (
                                "Phản hồi bị gián đoạn. Vui lòng thử lại. "
                                f"({type(exc).__name__})"
                            ),
                        }
                    )
                finally:
                    events.put(finished)

            Thread(target=execution_context.run, args=(run_streamed_turn,), daemon=True).start()
            try:
                while True:
                    item = events.get()
                    if item is finished:
                        break
                    payload = json.dumps(item, ensure_ascii=False)
                    if item["type"] == "error":
                        yield f"event: error\ndata: {payload}\n\n"
                    else:
                        yield f"data: {payload}\n\n"
            except GeneratorExit:
                logger.debug("Chat stream closed by client before completion.")
                return
            yield 'data: {"done": true}\n\n'

        return StreamingResponse(
            stream_events(),
            media_type="text/event-stream; charset=utf-8",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    try:
        return run_turn()
    except Exception as error:
        from vectoriis.eval.trace_export import mask
        if isinstance(error, HTTPException):
            raise
        raise HTTPException(500, mask(f"{type(error).__name__}: {error}")) from error
