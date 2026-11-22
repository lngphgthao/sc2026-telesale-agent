"""Kiểm thử P0 bằng clock, model và store giả; không gọi dịch vụ thật."""
import asyncio
from contextvars import copy_context
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock
import json

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from sqlalchemy import create_engine, text
from fastapi.testclient import TestClient

from src.graph import builder
from src.graph.nodes import input_nodes, planner, safety_nodes
from src.graph.runtime import TurnRuntime, current_turn
from src.graph.timing import (
    RequestTiming, RequestTimingMiddleware, current_span, current_timing, timing_span,
)
from src.memory.database_metrics import instrument_engine


@pytest.fixture
def runtime():
    value = TurnRuntime("S000101", "S000101-T001", "2026-10-15", "fixture", 1)
    token = current_turn.set(value)
    yield value
    current_turn.reset(token)


def test_planner_buffers_candidate_until_review(runtime, monkeypatch):
    sent = []
    runtime.on_segment = sent.append
    monkeypatch.setattr(planner, "build_planner_prompt", lambda _: [])
    monkeypatch.setattr(planner, "planner_tools", lambda: [])
    monkeypatch.setattr(planner, "planner_llm", Mock(stream=lambda _: iter([
        AIMessageChunk(content="Câu trả lời ứng viên."),
    ])))
    result = planner.plan_step_node({"messages": [HumanMessage(content="fixture")]})
    assert sent == []
    assert result["reply_source"] == "planner"
    assert runtime.first_answer_ns is None
    assert runtime.first_token_ns is not None
    monkeypatch.setattr(safety_nodes, "review_output", lambda _: {"pass": True})
    safety_nodes.output_guardrail_node(result)
    assert sent == [result["messages"][-1].content]


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("verdict", [True, False])
def test_graph_only_persists_and_publishes_approved_reply(runtime, monkeypatch, stream, verdict):
    sent, persisted = [], []
    runtime.on_segment = sent.append if stream else None
    monkeypatch.setattr(builder, "input_guardrail_node", lambda _: {"input_valid": True})
    monkeypatch.setattr(builder, "normalize_input_node", lambda _: {})
    monkeypatch.setattr(builder, "resolve_identity_node", lambda _: {"needs_identity": False})
    monkeypatch.setattr(builder, "build_call_brief_node", lambda _: {})
    monkeypatch.setattr(builder, "refresh_call_brief_node", lambda _: {})
    monkeypatch.setattr(builder, "plan_step_node", lambda _: {
        "messages": [AIMessage(content="Ứng viên chưa duyệt.\n")],
        "reply_source": "planner",
    })
    monkeypatch.setattr(safety_nodes, "review_output", lambda _: {"pass": verdict, "reason": "rejected"})
    monkeypatch.setattr(safety_nodes, "customer_needs_human", lambda _: False)
    monkeypatch.setattr(builder, "persist_turn_node", lambda state: persisted.append(state) or {})
    result = builder.build_graph().invoke({"messages": [HumanMessage(content="fixture")]})
    final = result["messages"][-1].content
    assert persisted[-1]["messages"][-1].content == final
    if verdict:
        assert result["output_valid"] is True
        assert sent == ([final] if stream else [])
    else:
        assert result["reply_source"] == "fallback"
        assert "Ứng viên" not in final
        assert sent == []


def test_rejected_review_never_bypasses_retry(runtime):
    runtime.emitted_segments.append("fixture")
    assert builder.route_after_output_guardrail({"output_valid": False}) == "retry_node"


@pytest.mark.parametrize("source", ["intake", "identity", "handoff", "fallback"])
def test_terminal_sources_are_explicit(source):
    assert safety_nodes.finalize_reply_node({"reply_source": source}) == {}
    assert safety_nodes.finalize_reply_node({"reply_source": "planner"})["reply_source"] == "fallback"


@pytest.mark.parametrize("refresh", [False, True])
def test_brief_clock_includes_save_and_discards_persisted_clock(runtime, monkeypatch, refresh):
    now = [1_000_000_000]
    monkeypatch.setattr("time.perf_counter_ns", lambda: now[0])
    runtime.started_ns = now[0]
    runtime.recognize_phone("0901234567", runtime.started_ns)
    now[0] += 200_000_000

    def build(state):
        assert "_call_brief_started_perf" not in state["customer_info"]
        now[0] += 3_000_000_000  # Persistence giả lập.
        return {"call_brief": {"latency_ms": 99999}}

    monkeypatch.setattr(input_nodes, "_build_call_brief_node", build)
    monkeypatch.setattr(input_nodes, "_validate_call_brief_schema", lambda _: None)
    result = input_nodes.build_call_brief_node({
        "session_id": "S000101",
        "customer_info": {"phone": "0901234567", "_call_brief_started_perf": -900000},
        "call_brief": {"session_id": "S000101"} if refresh else None,
    })
    assert result["call_brief_latency_ms"] == 3200
    assert result["call_brief"]["latency_ms"] == 3200


def test_new_turn_does_not_inherit_phone_clock(runtime, monkeypatch):
    now = [5_000_000_000]
    monkeypatch.setattr("time.perf_counter_ns", lambda: now[0])
    assert runtime.brief_started_ns is None
    runtime.recognize_phone("invalid")
    runtime.recognize_phone(123)
    assert runtime.brief_started_ns is None
    runtime.recognize_phone("0901234567")
    now[0] += 100_000_000
    runtime.recognize_phone("0901234567")
    assert runtime.brief_started_ns == 5_000_000_000


def test_unresolved_identity_keeps_brief_latency_missing(runtime, monkeypatch):
    monkeypatch.setattr(input_nodes, "_build_call_brief_node", lambda _: {
        "call_brief": {"latency_ms": 1}, "needs_identity": True,
    })
    result = input_nodes.build_call_brief_node({"customer_info": {}, "needs_identity": True})
    assert result["call_brief"] is None
    assert result["call_brief_latency_ms"] is None
    assert runtime.brief_ready_ns is None


def test_channel_phone_clock_starts_before_linking_session(runtime, monkeypatch):
    now = [1_000_000_000]
    monkeypatch.setattr("time.perf_counter_ns", lambda: now[0])
    store = Mock()

    def lookup(args):
        now[0] += 2_000_000_000
        return {"found": True, "customer_id": "C051", "name": "Lan", "phone": "0901234567"}

    def link(*args):
        assert runtime.brief_started_ns == 3_000_000_000
        now[0] += 3_000_000_000

    store.update_session_customer_id.side_effect = link
    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: store)
    monkeypatch.setattr(input_nodes, "known_customer_for_phone", lambda _: None)
    monkeypatch.setattr(input_nodes, "crm_get_customer", Mock(invoke=lookup))
    result = input_nodes.resolve_identity_node({
        "session_id": "S000101", "customer_info": {"zalo_id": "fixture"},
        "messages": [HumanMessage(content="fixture")],
    })
    assert result["identity_status"] == "resolved"
    assert now[0] - runtime.brief_started_ns == 3_000_000_000


def test_session_creation_channel_clock_includes_session_creation(monkeypatch):
    from src.api.routers import sessions
    from src.api.schemas import SessionCreateRequest
    now = [3_000_000_000]
    monkeypatch.setattr("time.perf_counter_ns", lambda: now[0])
    collector = RequestTiming(started_ns=1_000_000_000)
    token = current_timing.set(collector)
    store = Mock()

    def create(*args, **kwargs):
        assert collector.marks["phone_recognized"] == 3_000_000_000
        now[0] += 3_000_000_000
        return "S000101"

    store.create_session.side_effect = create
    monkeypatch.setattr(sessions, "get_postgres_memory_store", lambda: store)
    monkeypatch.setattr(sessions, "_resolve_identity", lambda _: (
        "resolved", {"customer_id": "C051", "name": "Lan", "phone": "0901234567"},
    ))
    monkeypatch.setattr(input_nodes, "build_call_brief_node", lambda _: {"call_brief": None})
    try:
        sessions.create_session(SessionCreateRequest(channel="web_chat", call_date="2026-10-15",
                                                    identity={"zalo_id": "fixture"}))
        assert collector.marks["phone_recognized"] == 3_000_000_000
    finally:
        current_timing.reset(token)


def test_exclusive_spans_subtract_union_of_parallel_children():
    collector = RequestTiming(started_ns=0)
    collector.spans = [
        {"id": 0, "parent": None, "name": "parent", "started_ns": 0, "ended_ns": 100_000_000},
        {"id": 1, "parent": 0, "name": "child", "started_ns": 10_000_000, "ended_ns": 60_000_000},
        {"id": 2, "parent": 0, "name": "child", "started_ns": 40_000_000, "ended_ns": 80_000_000},
    ]
    root = collector.snapshot()["spans"][0]
    assert root["duration_ms"] == 100
    assert root["exclusive_ms"] == 30


def test_parallel_context_keeps_parent_and_sql_is_collected_before_runtime(monkeypatch):
    monkeypatch.setattr("src.graph.runtime.current_turn", current_turn)
    collector = RequestTiming()
    token = current_timing.set(collector)
    engine = create_engine("sqlite://")
    instrument_engine(engine)
    try:
        with timing_span("claim_request"):
            with engine.connect() as connection:
                connection.execute(text("SELECT :private"), {"private": "secret-fixture"})
        with timing_span("parent"):
            def child():
                with timing_span("parallel_read"):
                    pass
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(copy_context().run, child) for _ in range(2)]
                for future in futures:
                    future.result()
        snapshot = collector.snapshot()
        assert snapshot["request_database_metrics"]["query_count"] == 1
        parent = next(x for x in snapshot["spans"] if x["name"] == "parent")
        assert all(x["parent"] == parent["id"] for x in snapshot["spans"] if x["name"] == "parallel_read")
        assert "secret-fixture" not in str(snapshot)
        assert current_span.get() is None
    finally:
        engine.dispose()
        current_timing.reset(token)


@pytest.mark.parametrize("fail", [False, True])
def test_asgi_completion_and_error_clean_context(fail, monkeypatch):
    from src.graph import timing
    log = Mock()
    monkeypatch.setattr(timing.logger, "info", log)
    collectors = []

    async def app(scope, receive, send):
        collectors.append(current_timing.get())
        if fail:
            raise ValueError("private-fixture")
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def execute():
        async def receive():
            return {"type": "http.disconnect"}

        async def send(message):
            pass

        if fail:
            with pytest.raises(ValueError):
                await RequestTimingMiddleware(app)({"type": "http"}, receive, send)
        else:
            await RequestTimingMiddleware(app)({"type": "http"}, receive, send)
        assert current_timing.get() is None
        assert current_span.get() is None

    asyncio.run(execute())
    marks = collectors[0].snapshot()["marks_ms"]
    assert "request_finished" in marks
    assert ("asgi_send_complete" in marks) is not fail
    if not fail:
        log.info.assert_not_called()
        return
    output = log.call_args.args[1]
    record = json.loads(output)
    assert record["status"] == "error"
    assert "private-fixture" not in output


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("endpoint", ["chat", "session"])
def test_api_adapters_preserve_shared_latency(monkeypatch, stream, endpoint):
    from src.api.main import app
    from src.api.routers import chat, sessions
    captured = []

    def invoke(**kwargs):
        captured.append(kwargs)
        callback = kwargs.get("on_answer_segment") or kwargs.get("on_reply_ready")
        if callback:
            callback("Đã kiểm tra.\n")
        return {"messages": [AIMessage(content="Đã kiểm tra.\n")],
                "session_id": "S000101", "turn_id": "S000101-T001",
                "_latency": {"ttft_ms": 1200, "total_ms": 1200}}

    monkeypatch.setattr(chat, "invoke_customer_turn", invoke)
    monkeypatch.setattr(sessions, "invoke_customer_turn", invoke)
    monkeypatch.setattr(sessions, "_require_session", lambda _: {"status": "active"})
    monkeypatch.setattr(sessions, "check_session_open", lambda *a: None)
    monkeypatch.setattr(sessions, "_turn_memory_events", lambda *a: [])
    body = {"customer_id": "C051", "message": "fixture", "session_id": "S000101", "stream": stream}
    headers = {}
    if endpoint == "session":
        body = {"message": "fixture", "turn_id": "S000101-T001"}
        headers = {"Accept": "text/event-stream"} if stream else {}
    url = "/api/chat" if endpoint == "chat" else "/api/sessions/S000101/turns"
    response = TestClient(app).post(url, json=body, headers=headers)
    assert response.status_code == 200
    result = response.json() if not stream else next(
        json.loads(line[5:]) for line in response.text.splitlines()
        if line.startswith("data:") and json.loads(line[5:]).get("type") == "response"
    )
    assert result["latency"] == {"ttft_ms": 1200, "total_ms": 1200}
    assert isinstance(captured[0]["request_started_ns"], int)


@pytest.mark.parametrize("stream", [False, True])
def test_graph_runner_records_one_clock_for_response_and_storage(monkeypatch, stream):
    from src.api.routers import graph_runner
    store = Mock()
    store.ensure_session.return_value = None
    store.claim_turn_execution.return_value = None
    store.get_session_events.return_value = []
    monkeypatch.setattr(graph_runner, "get_postgres_memory_store", lambda: store)
    monkeypatch.setattr(graph_runner, "take_live_session", lambda _: None)

    def graph_stream(initial, *args, **kwargs):
        yield "values", {**initial, "messages": [AIMessage(content="fixture")],
                         "reply_source": "identity"}

    monkeypatch.setattr(graph_runner, "chat_graph", lambda: Mock(stream=graph_stream))
    sent = []
    result = graph_runner.invoke_customer_turn(
        customer_id=None, session_id="S009901", turn_id="S009901-T001",
        message="fixture", channel="web_chat", on_answer_segment=sent.append if stream else None,
    )
    latency = graph_runner.response_from_graph(result)["latency"]
    assert latency["ttft_ms"] == latency["total_ms"]
    assert sent == (["fixture"] if stream else [])
    assert store.update_turn_latency.call_args.kwargs["ttft_ms"] == latency["ttft_ms"]
    assert store.update_turn_latency.call_args.kwargs["total_latency_ms"] == latency["total_ms"]


def test_graph_runner_keeps_model_ttft_ahead_of_buffered_release(monkeypatch):
    from src.api.routers import graph_runner
    from src.graph.runtime import current_turn
    store = Mock()
    store.ensure_session.return_value = None
    store.claim_turn_execution.return_value = None
    store.get_session_events.return_value = []
    monkeypatch.setattr(graph_runner, "get_postgres_memory_store", lambda: store)
    monkeypatch.setattr(graph_runner, "take_live_session", lambda _: None)
    clock = {"now": 5_000_000_000}
    monkeypatch.setattr(graph_runner.time, "perf_counter_ns", lambda: clock["now"])
    monkeypatch.setattr("src.graph.runtime.time.perf_counter_ns", lambda: clock["now"])

    def graph_stream(initial, *args, **kwargs):
        runtime = current_turn.get()
        clock["now"] = runtime.started_ns + 2_000_000
        runtime.note_first_token()
        clock["now"] = runtime.started_ns + 8_000_000
        yield "values", {**initial, "messages": [AIMessage(content="fixture")],
                         "reply_source": "identity"}

    monkeypatch.setattr(graph_runner, "chat_graph", lambda: Mock(stream=graph_stream))
    result = graph_runner.invoke_customer_turn(
        customer_id=None, session_id="S009901", turn_id="S009901-T001",
        message="fixture", channel="web_chat", on_answer_segment=lambda _text: None,
    )
    latency = graph_runner.response_from_graph(result)["latency"]
    assert latency == {"ttft_ms": 2, "total_ms": 8}


def test_sql_error_closes_span_without_leaking_parameters():
    collector = RequestTiming()
    token = current_timing.set(collector)
    engine = create_engine("sqlite://")
    instrument_engine(engine)
    try:
        with engine.connect() as connection:
            from sqlalchemy.exc import OperationalError
            with pytest.raises(OperationalError):
                connection.execute(text("SELECT :private FROM missing_table"), {"private": "private-fixture"})
        snapshot = collector.snapshot()
        assert snapshot["spans"][0]["status"] == "error"
        assert current_span.get() is None
        assert "private-fixture" not in str(snapshot)
    finally:
        current_timing.reset(token)
        engine.dispose()
