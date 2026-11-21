"""Kiểm thử P1 bằng tool/model giả, không gọi dịch vụ ngoài."""

import json
import time
from unittest.mock import Mock

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.tools import tool

from src.graph import builder
from src.graph.nodes import planner, safety_nodes
from src.graph.runtime import TurnRuntime, current_turn
from src.graph.timing import RequestTiming, current_timing, timing_span
from src.graph.tool_execution import invoke_checked


@pytest.fixture
def measured_turn():
    runtime = TurnRuntime(
        "S000101", "S000101-T001", "2026-10-15", "fixture",
        time.perf_counter_ns(), identity={"phone": "0901234567"},
    )
    collector = RequestTiming()
    runtime_token = current_turn.set(runtime)
    timing_token = current_timing.set(collector)
    yield runtime, collector
    current_timing.reset(timing_token)
    current_turn.reset(runtime_token)


def test_tool_span_records_business_failure_and_hides_arguments(measured_turn):
    _, collector = measured_turn

    @tool("inventory.check")
    def inventory(sku: str, on: str | None = None):
        """Trả lỗi nghiệp vụ giả lập."""
        return {"error": "unknown_sku"}

    with timing_span("tools"):
        result = invoke_checked(inventory, {"sku": "private-fixture"}, {})
    assert result["error"] == "unknown_sku"
    spans = collector.snapshot()["spans"]
    span = next(row for row in spans if row["name"] == "tool.inventory.check")
    assert span["status"] == "error"
    assert span["parent"] == spans[0]["id"]
    assert "private-fixture" not in json.dumps(spans)


def test_embedding_retry_has_separate_attempt_and_backoff_spans(measured_turn, monkeypatch):
    from src.services.openai_embedder import OpenAIDenseEmbedder

    _, collector = measured_turn
    failed = Mock(status_code=429, headers={"retry-after": "0"})
    success = Mock(status_code=200)
    success.json.return_value = {"data": [{"index": 0, "embedding": [0.5] * 1536}]}
    monkeypatch.setattr("src.services.openai_embedder.time.sleep", lambda _: None)
    post = Mock(side_effect=[failed, success])
    monkeypatch.setattr("src.services.openai_embedder.requests.Session.post", post)
    OpenAIDenseEmbedder(api_key="private-fixture-key").embed_text("private-fixture-text")
    spans = collector.snapshot()["spans"]
    attempts = [row for row in spans if row["name"] == "embedding.http"]
    assert [row["status"] for row in attempts] == ["error", "ok"]
    assert any(row["name"] == "embedding.backoff" for row in spans)
    assert "private-fixture" not in json.dumps(spans)


def test_tool_cache_hit_is_distinct_from_execution(measured_turn):
    _, collector = measured_turn
    calls = []

    @tool("inventory.check")
    def inventory(sku: str, on: str | None = None):
        """Đếm lần đọc giả lập."""
        calls.append(sku)
        return {"sku": sku, "in_stock": True, "qty": 1}

    for _ in range(2):
        invoke_checked(inventory, {"sku": "SKU-AP-X"}, {})
    spans = collector.snapshot()["spans"]
    assert len(calls) == 1
    assert sum(row["name"] == "mcp.call" for row in spans) == 1
    cached = next(row for row in spans if row["name"] == "tool.cache_hit")
    parent = next(row for row in spans if row["id"] == cached["parent"])
    assert parent["name"] == "tool.inventory.check"


def test_parallel_encoding_keeps_parent_for_dense_and_sparse(measured_turn, monkeypatch):
    from src.memory.semantic_rag.hybrid_search import HybridSearchEngine
    from src.services.openai_embedder import OpenAIDenseEmbedder

    _, collector = measured_turn
    engine = HybridSearchEngine.__new__(HybridSearchEngine)
    engine.dense_embedder = OpenAIDenseEmbedder(api_key="fixture")
    response = Mock(status_code=200)
    response.json.return_value = {"data": [{"index": 0, "embedding": [0.5] * 1536}]}
    monkeypatch.setattr(engine.dense_embedder.session, "post", Mock(return_value=response))
    sparse = Mock(encode_query=Mock(return_value={"indices": [], "values": []}))
    with timing_span("retrieval.products"):
        engine._encode_query_parallel("fixture", sparse)
    spans = collector.snapshot()["spans"]
    parent = spans[0]["id"]
    for name in ["embedding.dense", "embedding.sparse"]:
        assert next(row for row in spans if row["name"] == name)["parent"] == parent


def test_vector_lookup_has_its_own_span(measured_turn):
    from src.services.vector_store import QdrantVectorStore

    _, collector = measured_turn
    vector = QdrantVectorStore.__new__(QdrantVectorStore)
    vector.client = Mock(retrieve=Mock(return_value=[Mock(payload={"embedding_text": "private-fixture"})]))
    with timing_span("tool.catalog.search"):
        vector.get_by_sku("products", "SKU-AP-X")
    spans = collector.snapshot()["spans"]
    lookup = next(row for row in spans if row["name"] == "qdrant.lookup")
    assert lookup["parent"] == spans[0]["id"]
    assert "private-" not in json.dumps(spans)


def test_supabase_retry_has_attempt_and_backoff_spans(measured_turn, monkeypatch):
    import httpx
    from src.tools import tool_repository

    _, collector = measured_turn
    query = Mock(execute=Mock(side_effect=[httpx.ReadTimeout("fixture"), {"data": []}]))
    monkeypatch.setattr(tool_repository.time, "sleep", lambda _: None)
    assert tool_repository._execute_supabase_query(query) == {"data": []}
    spans = collector.snapshot()["spans"]
    attempts = [row for row in spans if row["name"] == "supabase.http"]
    assert [row["status"] for row in attempts] == ["error", "ok"]
    assert any(row["name"] == "supabase.backoff" for row in spans)


@pytest.mark.parametrize("stream", [False, True])
def test_price_stock_question_uses_planner_and_review(measured_turn, monkeypatch, stream):
    runtime, collector = measured_turn
    sent, persisted = [], []
    runtime.on_segment = sent.append if stream else None
    reply = "Dạ em sẽ kiểm tra thông tin sản phẩm cho mình ạ.\n"
    model = Mock(
        invoke=Mock(return_value=AIMessage(content=reply)),
        stream=Mock(side_effect=lambda _: iter([AIMessageChunk(content=reply)])),
    )
    review = Mock(return_value={"pass": True})
    monkeypatch.setattr(planner, "planner_llm", model)
    monkeypatch.setattr(safety_nodes, "review_output", review)
    monkeypatch.setattr(builder, "input_guardrail_node", lambda _: {"input_valid": True})
    monkeypatch.setattr(builder, "normalize_input_node", lambda _: {})
    monkeypatch.setattr(builder, "resolve_identity_node", lambda _: {"needs_identity": False})
    monkeypatch.setattr(builder, "build_call_brief_node", lambda _: {})
    monkeypatch.setattr(builder, "refresh_call_brief_node", lambda _: {})
    monkeypatch.setattr(builder, "persist_turn_node", lambda state: persisted.append(state) or {})
    state = {
        "session_id": runtime.session_id, "turn_id": runtime.turn_id,
        "customer_id": "C051", "identity_status": "resolved", "needs_identity": False,
        "messages": [HumanMessage(content="SKU-AP-X giá bao nhiêu và còn hàng không?")],
        "current_call_context": {"selected_sku": "SKU-AP-X"},
        "controlled_answer": True,
    }
    result = builder.build_graph().invoke(state)
    assert model.stream.call_count + model.invoke.call_count == 1
    review.assert_called_once()
    assert result["output_review_method"] == "llm"
    assert "controlled_answer" not in result
    assert persisted[0]["messages"][-1].content == result["messages"][-1].content
    assert sent == ([reply] if stream else [])
    assert not any(span["name"] == "planning.price_stock" for span in collector.snapshot()["spans"])


def test_legacy_controlled_flag_cannot_bypass_review(measured_turn, monkeypatch):
    runtime, _ = measured_turn
    sent = []
    runtime.on_segment = sent.append
    review = Mock(return_value={"pass": False, "reason": "fixture_rejection"})
    monkeypatch.setattr(safety_nodes, "review_output", review)
    result = safety_nodes.output_guardrail_node({
        "controlled_answer": True, "messages": [AIMessage(content="Dạ em xin hỗ trợ ạ.")],
    })
    review.assert_called_once()
    assert result["output_valid"] is False
    assert sent == []


