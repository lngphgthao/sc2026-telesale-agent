"""Provider/stream failure contracts; these fixtures are not benchmark results."""
import json
import time
from unittest.mock import Mock

import httpx
import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage

from src.graph import provider_calls
from src.graph.runtime import TurnRuntime, current_turn
from src.graph.evidence import collect_evidence, reusable_evidence
from src.graph.nodes import planner


@pytest.fixture
def runtime(monkeypatch):
    monkeypatch.setattr(provider_calls, "_gates", {})
    runtime = TurnRuntime("S000201", "S000201-T002", "2026-10-15", "fixture", time.perf_counter_ns())
    token = current_turn.set(runtime)
    yield runtime
    current_turn.reset(token)


def state():
    return {"session_id": "S000201", "turn_id": "S000201-T002", "customer_id": "C051",
            "customer_info": {"call_date": "2026-10-15"}, "current_call_context": {"slots": {}},
            "messages": [HumanMessage(content="fixture")], "needs_identity": False, "call_brief": {}}


@pytest.mark.parametrize("status,message,expected", [(429,"rate limit","rate_limit"), (429,"daily quota per day","quota_exhausted"),
    (413,"request too large","request_too_large"), (503,"service down","provider_unavailable"), (408,"deadline","timeout")])
def test_provider_errors_have_specific_codes(status, message, expected):
    error = httpx.HTTPStatusError(message, request=httpx.Request("POST", "https://provider.test"),
                                  response=httpx.Response(status, headers={"x-request-id": "request-123", "retry-after": "2"}))
    result = provider_calls.diagnostic(error, "gemini", "fixture")
    assert result["code"] == expected and result["http_status"] == status
    assert result["request_id"] == "request-123" and result["retry_after_seconds"] == 2


def test_provider_retries_once_before_output_and_keeps_usage(runtime, monkeypatch):
    monkeypatch.setattr(provider_calls.time, "sleep", lambda _: None)
    model = Mock()
    model.invoke.side_effect = [TimeoutError("timed out"), AIMessage(content="ok", usage_metadata={"input_tokens": 5, "output_tokens": 2, "total_tokens": 7})]
    result = list(provider_calls.call_model([("gemini", "fixture", model)], [HumanMessage(content="x")], []))
    assert result[0].content == "ok" and model.invoke.call_count == 2
    assert [event["status"] for event in runtime.provider_events] == ["failed", "succeeded"]
    assert runtime.provider_events[-1]["usage"]["total_tokens"] == 7


def test_provider_does_not_retry_after_partial_generation(runtime):
    def stream(_):
        yield AIMessageChunk(content="partial")
        raise TimeoutError("timed out")
    model = Mock(stream=stream)
    responses = provider_calls.call_model([("gemini", "fixture", model), ("groq", "fallback", Mock())], [HumanMessage(content="x")], [], streaming=True)
    assert next(responses).content == "partial"
    runtime.emit("already displayed")
    with pytest.raises(provider_calls.ProviderFailure):
        next(responses)
    assert len(runtime.provider_events) == 1


def test_stream_error_http_200_uses_embedded_error_status():
    class StreamError(Exception):
        code = 503
        response = httpx.Response(200)
    assert provider_calls.diagnostic(StreamError("503 high demand"), "gemini", "fixture")["code"] == "provider_unavailable"


def test_billing_link_in_groq_rate_limit_does_not_mean_daily_quota():
    error = httpx.HTTPStatusError("Rate limit reached on input tokens per minute (ITPM). Upgrade at /settings/billing", request=httpx.Request("POST", "https://provider.test"), response=httpx.Response(429))
    assert provider_calls.diagnostic(error, "groq", "fixture")["code"] == "rate_limit"


def test_unpublished_partial_prefix_is_discarded_on_retry(runtime, monkeypatch):
    monkeypatch.setattr(provider_calls.time, "sleep", lambda _: None)
    calls = []
    def stream(_):
        calls.append(1)
        if len(calls) == 1:
            yield AIMessageChunk(content="Dạ em")
            raise TimeoutError("timed out")
        yield AIMessageChunk(content="Dạ em là trợ lý AI của shop ạ.\n")
    monkeypatch.setattr(planner, "planner_llm", Mock(stream=stream))
    emitted = []
    runtime.on_segment = emitted.append
    result = planner.plan_step_node(state())
    assert len(calls) == 2 and emitted == []
    assert result["messages"][0].content == "Dạ em là trợ lý AI của shop ạ.\n"
    assert not runtime.infrastructure_errors


def test_stream_usage_accumulates_deltas_without_losing_final_zero_chunk(runtime):
    model = Mock(stream=lambda _: iter([
        AIMessageChunk(content="first", usage_metadata={"input_tokens": 10, "output_tokens": 1, "total_tokens": 11}),
        AIMessageChunk(content="second", usage_metadata={"input_tokens": 0, "output_tokens": 2, "total_tokens": 2}),
        AIMessageChunk(content="", usage_metadata={"input_tokens": 0, "output_tokens": 0, "total_tokens": 0})]))
    list(provider_calls.call_model([("gemini", "fixture", model)], [HumanMessage(content="x")], [], streaming=True))
    assert runtime.provider_events[0]["usage"]["total_tokens"] == 13


def test_retry_after_outside_budget_does_not_sleep(runtime, monkeypatch):
    runtime.planning_started_ns = time.perf_counter_ns()
    monkeypatch.setenv("GRAPH_TURN_TIMEOUT_SECONDS", "2")
    sleeper = Mock()
    monkeypatch.setattr(provider_calls.time, "sleep", sleeper)
    error = httpx.HTTPStatusError("rate limit", request=httpx.Request("POST", "https://provider.test"), response=httpx.Response(429, headers={"retry-after": "120"}))
    model = Mock()
    model.invoke.side_effect = error
    with pytest.raises(provider_calls.ProviderFailure):
        list(provider_calls.call_model([("gemini", "fixture", model)], [HumanMessage(content="x")], []))
    assert model.invoke.call_count == 1 and not sleeper.called


def test_tool_schema_and_arguments_are_in_input_budget():
    from langchain_core.tools import tool
    @tool
    def fixture_tool(sku: str):
        """Fixture definition included in the provider input budget."""
        return sku
    messages = [HumanMessage(content="x")]
    assert provider_calls.input_budget(messages, [fixture_tool])["input_bytes"] > provider_calls.input_budget(messages, [])["input_bytes"]


def test_large_prompt_reaches_model_when_local_token_limit_is_disabled(runtime, monkeypatch):
    monkeypatch.setenv("LLM_MAX_INPUT_TOKENS", "0")
    model = Mock()
    model.invoke.return_value = AIMessage(content="fixture answer")
    result = list(provider_calls.call_model([("deepseek", "fixture", model)], [HumanMessage(content="x" * 100000)], []))
    assert result[0].content == "fixture answer" and model.invoke.call_count == 1
    assert runtime.provider_events[0]["estimated_input_tokens"] > 12000


def test_previous_turn_evidence_is_reused_then_invalidated(runtime):
    prior = state()
    prior["turn_id"] = "S000201-T001"
    runtime.executed_tools = [{"name": "pricing.get_quote", "args": {"sku": "SKU-X", "qty": 1, "on": "2026-10-15"},
                               "result": {"sku": "SKU-X", "final_price_vnd": 1000000}}]
    prior_evidence = reusable_evidence(prior)
    runtime.executed_tools = []
    current = {**state(), "tool_evidence": prior_evidence}
    assert collect_evidence(current)[0]["result"]["final_price_vnd"] == 1000000
    assert collect_evidence(current)[0]["source_turn_id"] == "S000201-T001"
    current["current_call_context"] = {"selected_sku": "SKU-OTHER"}
    assert not reusable_evidence(current)


def test_browse_search_without_the_budget_is_not_reused(runtime):
    prior = state()
    prior["turn_id"] = "S000201-T001"
    runtime.executed_tools = [
        {"name": "catalog.search", "args": {"query": "máy lọc không khí", "min_room_area_m2": 25, "on": "2026-10-15"},
         "result": {"items": [{"sku": "SKU-AP-X"}]}},
        {"name": "catalog.search", "args": {"sku": "SKU-AP-X", "on": "2026-10-15"},
         "result": {"items": [{"sku": "SKU-AP-X"}]}},
        {"name": "pricing.get_quote", "args": {"sku": "SKU-AP-X", "qty": 1, "on": "2026-10-15"},
         "result": {"sku": "SKU-AP-X", "final_price_vnd": 4890000}},
    ]
    stored = reusable_evidence(prior)
    runtime.executed_tools = []
    current = {**state(), "tool_evidence": stored,
               "current_call_context": {"slots": {"budget_vnd": {"value": 5_000_000, "status": "active"}}}}
    kept = reusable_evidence(current)
    assert [entry["name"] for entry in kept] == ["catalog.search", "pricing.get_quote"]
    assert kept[0]["args"]["sku"] == "SKU-AP-X"
    runtime.executed_tools = [
        {"name": "catalog.search", "args": {"query": "máy lọc không khí", "max_price_vnd": 6_000_000, "on": "2026-10-15"},
         "result": {"items": [{"sku": "SKU-AP-PRO"}]}},
        {"name": "catalog.search", "args": {"query": "máy lọc không khí", "max_price_vnd": 5_000_000, "on": "2026-10-15"},
         "result": {"items": [{"sku": "SKU-AP-X"}]}},
    ]
    refreshed = reusable_evidence(current)
    searches = [entry for entry in refreshed if entry["name"] == "catalog.search"]
    caps = [entry["args"].get("max_price_vnd") for entry in searches]
    assert 6_000_000 not in caps and 5_000_000 in caps
    assert any(entry["args"].get("sku") == "SKU-AP-X" for entry in searches)
    assert any(entry["name"] == "pricing.get_quote" for entry in refreshed)


def test_cached_brief_verification_does_not_reset_source_or_duplicate_prompt(runtime):
    prior = state()
    prior["turn_id"] = "S000201-T001"
    result = {"sku": "SKU-X", "final_price_vnd": 1000000}
    runtime.executed_tools = [{"name": "pricing.get_quote", "args": {"sku": "SKU-X", "on": "2026-10-15", "qty": 1}, "result": result}]
    entries = reusable_evidence(prior)
    runtime.executed_tools = []
    current = {**state(), "tool_evidence": entries,
               "call_brief": {"current_verifications": {"SKU-X": {"pricing.get_quote": result}}}}
    assert reusable_evidence(current)[0]["source_turn_id"] == "S000201-T001"
    prompt = planner.build_planner_prompt(current)
    data = json.loads(prompt[1].content.split("\n", 1)[1])
    assert "current_verifications" not in json.dumps(data["call_brief"])
    assert len(data["evidence"]) == 1
    assert data["evidence"][0]["source_turn_id"] == "S000201-T001"
    current["current_call_context"] = {"slots": {}}
    current["tool_evidence"][0]["observed_at"] = time.time() - 3600
    assert not reusable_evidence(current)
    current["tool_evidence"][0]["observed_at"] = time.time()
    current["session_id"] = "S000202"
    assert not reusable_evidence(current)


def test_invalid_manifest_emits_nothing_and_returns_required_tool(runtime, monkeypatch):
    emitted = []
    runtime.on_segment = emitted.append
    model = Mock(stream=lambda _: iter([AIMessageChunk(content="Dạ giá là 4.890.000 đồng ạ.\n")]))
    monkeypatch.setattr(planner, "planner_llm", model)
    result = planner.plan_step_node(state())
    assert emitted == []
    assert not result["answer_block_errors"]
    assert "4.890.000" in result["messages"][0].content


def test_failure_after_manifest_does_not_duplicate_or_crash_stream(runtime, monkeypatch):
    emitted = []
    runtime.on_segment = emitted.append
    def stream(_):
        yield AIMessageChunk(content="Dạ em đang kiểm tra")
        raise TimeoutError("provider timed out")
    monkeypatch.setattr(planner, "planner_llm", Mock(stream=stream))
    result = planner.plan_step_node(state())
    assert emitted == []
    assert "quá tải" in result["messages"][0].content
    assert runtime.provider_events[0]["code"] == "timeout"


def test_database_metrics_do_not_record_sql_parameters(runtime):
    from src.memory.working.postgres_store import PostgresMemoryStore
    from sqlalchemy import text
    store = PostgresMemoryStore("sqlite://")
    try:
        with store.engine.connect() as connection:
            assert connection.execute(text("SELECT :secret_value"), {"secret_value": "private-fixture"}).scalar() == "private-fixture"
        assert runtime.database_metrics["query_count"] >= 1
        assert runtime.database_metrics["query_ms"] >= 0
        assert "private-fixture" not in json.dumps(runtime.database_metrics)
    finally:
        store.close()


def test_jsonb_text_facts_are_not_decoded_twice():
    from src.memory.working.postgres_store import _decode_json
    assert _decode_json("chờ khuyến mãi") == "chờ khuyến mãi"
    assert _decode_json('"chờ khuyến mãi"') == "chờ khuyến mãi"
    assert _decode_json('{"budget":5000000}') == {"budget": 5000000}


def test_reserved_current_turn_does_not_clear_previous_context(monkeypatch):
    from src.api.routers import graph_runner
    previous = {"event_id": "S000201-T001", "payload": {"identity": {"customer_id": "C051"},
        "current_call_context": {"slots": {"budget_vnd": {"value": 5000000, "status": "active"}}},
        "tool_evidence": [{"source_turn_id": "S000201-T001"}]}}
    reserved = {"event_id": "S000201-T002", "payload": {}}
    store = Mock()
    store.ensure_session.return_value = "C051"
    store.allocate_turn_id.return_value = "S000201-T002"
    store.get_session_events.return_value = [previous, reserved]
    monkeypatch.setattr(graph_runner, "get_postgres_memory_store", lambda: store)
    captured = []
    def stream(initial, *args, **kwargs):
        captured.append(initial)
        yield "values", {**initial, "messages": [AIMessage(content="fixture")], "session_id": "S000201", "reply_source": "identity"}
    monkeypatch.setattr(graph_runner, "graph", Mock(checkpointer_enabled=False))
    monkeypatch.setattr(graph_runner, "chat_graph", lambda: Mock(stream=stream))
    graph_runner._invoke_customer_turn_impl(customer_id="C051", session_id="S000201", turn_id=None,
                                           message="fixture next turn", channel="web_chat")
    assert captured[0]["current_call_context"]["slots"]["budget_vnd"]["value"] == 5000000
    assert captured[0]["tool_evidence"][0]["source_turn_id"] == "S000201-T001"


def test_previous_quote_cache_does_not_execute_tool_again(runtime):
    from langchain_core.tools import tool
    from src.graph.tool_execution import invoke_checked
    called = []
    @tool("pricing.get_quote")
    def quote(sku: str, qty: int = 1, on: str | None = None):
        """Fixture that must not execute when session evidence remains valid."""
        called.append(sku)
        return {"sku": sku, "final_price_vnd": 1000000}
    previous = state()
    previous["turn_id"] = "S000201-T001"
    runtime.executed_tools = [{"name": quote.name, "args": {"sku": "SKU-X", "qty": 1, "on": "2026-10-15"},
                               "result": {"sku": "SKU-X", "final_price_vnd": 1000000}}]
    entries = reusable_evidence(previous)
    runtime.executed_tools = []
    result = invoke_checked(quote, {"sku": "SKU-X"}, {**state(), "tool_evidence": entries})
    assert result["final_price_vnd"] == 1000000
    assert not called and not runtime.executed_tools and runtime.cache_hits == 1
