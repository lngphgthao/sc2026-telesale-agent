import codecs
import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage

from src.api.main import app


@pytest.fixture(autouse=True)
def _dev_api_without_token(monkeypatch):
    """Chat tests call /api directly. A developer token in .env must not turn them into 401s."""
    monkeypatch.setenv("ENV", "development")
    monkeypatch.delenv("BACKEND_INTERNAL_TOKEN", raising=False)


def test_probe_paths_are_left_out_of_the_access_log():
    import logging
    from src.api.main import ProbeAccessFilter

    access_filter = ProbeAccessFilter()
    probe = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d', ("127.0.0.1:1", "GET", "/", "1.1", 404), None)
    version = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d', ("127.0.0.1:1", "GET", "/json/version", "1.1", 404), None)
    chat = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d', ("127.0.0.1:1", "POST", "/api/chat", "1.1", 200), None)
    assert access_filter.filter(probe) is False
    assert access_filter.filter(version) is False
    assert access_filter.filter(chat) is True


def test_backend_logging_drops_rich_wrapping_and_client_chatter():
    import logging
    from src.api.main import configure_backend_logging

    class RichHandler(logging.Handler):
        """Tên lớp đủ để cấu hình gỡ handler; không cần cài package rich."""

    root = logging.getLogger()
    rich = RichHandler()
    root.addHandler(rich)
    logging.getLogger("httpx").setLevel(logging.INFO)
    logging.getLogger("postgrest").setLevel(logging.INFO)
    try:
        configure_backend_logging()
        assert rich not in root.handlers
        assert not any(type(handler).__name__ == "RichHandler" for handler in root.handlers)
        assert logging.getLogger("httpx").level == logging.WARNING
        assert logging.getLogger("postgrest").level == logging.WARNING
        assert logging.getLogger("supabase").level == logging.WARNING
    finally:
        if rich in root.handlers:
            root.removeHandler(rich)


def test_health_endpoint():
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_stream_error_contains_logical_turn_and_diagnostic_code(monkeypatch):
    from src.api.routers import chat
    def fail(**kwargs):
        error = ValueError("fixture failure")
        error.execution_diagnostics = {"code": "request_too_large", "session_id": "S000201", "turn_id": "S000201-T002"}
        raise error
    monkeypatch.setattr(chat, "invoke_customer_turn", fail)
    response = TestClient(app).post("/api/chat", json={"customer_id": "test", "message": "fixture", "stream": True})
    events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
    error = next(event for event in events if event.get("type") == "error")
    assert error["code"] == "request_too_large" and error["turn_id"] == "S000201-T002"


def test_chat_validates_required_fields():
    response = TestClient(app).post("/api/chat", json={"message": "Samsung"})

    assert response.status_code == 422


def test_chat_stream_returns_server_sent_events(monkeypatch):
    from langchain_core.messages import AIMessage
    from src.api.routers import chat

    monkeypatch.setattr(
        chat,
        "invoke_customer_turn",
        lambda **kwargs: {
            "messages": [AIMessage(content="Xin chào anh/chị!")],
            "session_id": kwargs["session_id"],
            "turn_id": kwargs["turn_id"],
        },
    )

    response = TestClient(app).post(
        "/api/chat",
        json={
            "customer_id": "test",
            "message": "Samsung",
            "stream": True,
        },
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert '"reply": "Xin chào anh/chị!"' in response.text
    assert 'data: {"done": true}\n\n' in response.text


def test_chat_stream_sends_ordered_deltas_then_one_final_response(monkeypatch):
    from langchain_core.messages import AIMessage
    from src.api.routers import chat

    def invoke(**kwargs):
        kwargs["on_answer_segment"]("Đoạn đã xác minh thứ nhất.\n")
        kwargs["on_answer_segment"]("Đoạn đã xác minh thứ hai.\n")
        return {"messages": [AIMessage(content="Đoạn đã xác minh thứ nhất.\nĐoạn đã xác minh thứ hai.\n")], "session_id": "S000101", "turn_id": "S000101-T001"}

    monkeypatch.setattr(chat, "invoke_customer_turn", invoke)
    response = TestClient(app).post("/api/chat", json={"customer_id": "C051", "session_id": "S000101", "message": "tư vấn", "stream": True})
    events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
    deltas = [event for event in events if event.get("type") == "delta"]
    final = next(event for event in events if event.get("type") == "response")
    assert [event["seq"] for event in deltas] == [1, 2]
    assert "".join(event["text"] for event in deltas) == final["reply"]
    assert events.index(deltas[0]) < events.index(final)


def test_identity_prompt_round_trips_as_utf8_in_json_and_split_sse(monkeypatch):
    from src.api.routers import chat
    from src.graph.nodes.input_nodes import request_identity_node

    expected = (
        "Dạ em chưa nhận diện được thông tin của mình ạ. "
        "Mình cho em xin tên và số điện thoại để em hỗ trợ chính xác hơn nhé ạ?"
    )
    identity_result = request_identity_node(
        {
            "messages": [HumanMessage(content="Xin tư vấn")],
            "missing_identity_fields": ["phone", "name"],
            "customer_info": {},
        }
    )
    assert identity_result["messages"][0].content == expected

    def invoke(**kwargs):
        return {
            **identity_result,
            "session_id": kwargs["session_id"],
            "turn_id": kwargs["turn_id"],
        }

    monkeypatch.setattr(chat, "invoke_customer_turn", invoke)
    client = TestClient(app)
    request_data = {
        "customer_id": "",
        "session_id": "SESSION-VIETNAMESE",
        "message": "Xin tư vấn",
    }

    json_response = client.post("/api/chat", json=request_data)
    assert json_response.status_code == 200
    assert json_response.headers["content-type"].startswith("application/json")
    assert json_response.content.decode("utf-8")
    assert json_response.json()["reply"] == expected

    sse_response = client.post(
        "/api/chat", json={**request_data, "stream": True}
    )
    assert sse_response.status_code == 200
    assert sse_response.headers["content-type"] == (
        "text/event-stream; charset=utf-8"
    )

    decoder = codecs.getincrementaldecoder("utf-8")()
    decoded_chunks = []
    for chunk in sse_response.iter_bytes(chunk_size=1):
        decoded_chunks.append(decoder.decode(chunk, final=False))
    decoded_chunks.append(decoder.decode(b"", final=True))
    sse_text = "".join(decoded_chunks)

    assert "Dạ" in sse_text
    assert "chưa nhận diện" in sse_text
    assert "điện thoại" in sse_text
    assert "hỗ trợ chính xác" in sse_text
    response_event = next(
        line.removeprefix("data: ")
        for line in sse_text.splitlines()
        if line.startswith('data: {"type": "response"')
    )
    assert json.loads(response_event)["reply"] == expected


def test_chat_keeps_json_response_when_stream_is_not_requested(monkeypatch):
    from src.api.routers import chat

    from langchain_core.messages import AIMessage

    captured = {}

    def invoke(**kwargs):
        captured.update(kwargs)
        return {
            "messages": [AIMessage(content="Câu trả lời.")],
            "session_id": kwargs["session_id"],
            "turn_id": kwargs["turn_id"],
            "turn_number": 1,
        }

    monkeypatch.setattr(chat, "invoke_customer_turn", invoke)

    eval_metadata = {
        "run_id": "run-smoke", "config": "full", "scenario_id": "S-01",
        "call": "call_1", "turn": 1,
    }
    response = TestClient(app).post(
        "/api/chat",
        json={
            "customer_id": "test",
            "session_id": "session-1",
            "message": "Samsung",
            "channel": "chat",
            "metadata": {"phone": "0901234567"},
            "eval_metadata": eval_metadata,
        },
    )

    assert response.status_code == 200
    assert response.json()["reply"] == "Câu trả lời."
    assert response.json()["session_id"] == "session-1"
    assert captured["customer_id"] == "test"
    assert captured["channel"] == "chat"
    assert captured["customer_info"] == {"phone": "0901234567"}
    assert captured["eval_metadata"] == eval_metadata
    assert isinstance(captured["request_started_ns"], int)


def test_chat_end_session_success(monkeypatch):
    from src.api.routers import chat

    captured = {}

    def mock_finalize(session_id, customer_id=None, customer_info=None):
        captured["session_id"] = session_id
        captured["customer_id"] = customer_id
        return {
            "session_id": session_id,
            "customer_id": customer_id,
            "finalized": True,
            "already_finalized": False,
            "empty_session": False,
            "working_events": 3,
            "episode": {"outcome": "completed"},
            "episode_outcome": "completed",
            "profile_facts_written": ["interest"],
            "profile_facts": {},
            "persistence_warning": None,
        }

    monkeypatch.setattr(chat, "finalize_session", mock_finalize)

    response = TestClient(app).post(
        "/api/chat/end-session",
        json={"session_id": "sess-123", "customer_id": "cust-abc"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["finalized"] is True
    assert data["status"] == "finalized"
    assert data["working_events"] == 3
    assert captured["session_id"] == "sess-123"
    assert captured["customer_id"] == "cust-abc"


def test_chat_end_session_idempotent_duplicate(monkeypatch):
    from src.api.routers import chat

    def mock_finalize(session_id, customer_id=None, customer_info=None):
        return {
            "session_id": session_id,
            "customer_id": customer_id,
            "finalized": True,
            "already_finalized": True,
            "empty_session": False,
            "working_events": 3,
            "episode": {"outcome": "completed"},
            "episode_outcome": "completed",
            "profile_facts_written": [],
            "profile_facts": {},
            "persistence_warning": None,
        }

    monkeypatch.setattr(chat, "finalize_session", mock_finalize)

    response = TestClient(app).post(
        "/api/chat/end-session",
        json={"session_id": "sess-123", "customer_id": "cust-abc"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["finalized"] is True
    assert data["already_finalized"] is True
    assert data["status"] == "already_finalized"


def test_chat_end_session_missing_required_session_id():
    response = TestClient(app).post(
        "/api/chat/end-session",
        json={"customer_id": "cust-abc"},
    )
    assert response.status_code == 422


def test_production_refuses_to_start_without_internal_token(monkeypatch):
    from src.api.dependencies import assert_public_auth_configured
    from src.api.errors import ApiError
    from src.api.dependencies import require_internal_token

    monkeypatch.setenv("ENV", "production")
    monkeypatch.delenv("BACKEND_INTERNAL_TOKEN", raising=False)
    with pytest.raises(RuntimeError):
        assert_public_auth_configured()
    with pytest.raises(ApiError) as caught:
        require_internal_token(None)
    assert caught.value.status_code == 401


def test_cors_rejects_a_wildcard_origin(monkeypatch):
    from src.api.main import cors_origins

    monkeypatch.setenv("FRONTEND_ORIGIN", "*")
    with pytest.raises(RuntimeError):
        cors_origins()


def test_mcp_http_is_off_unless_enabled(monkeypatch):
    from src.mcp_servers import mount_mcp

    monkeypatch.delenv("MCP_HTTP_ENABLED", raising=False)

    class _App:
        def __init__(self):
            self.mounted: list[str] = []

        def mount(self, path, _application):
            self.mounted.append(path)

    application = _App()
    mount_mcp(application)
    assert application.mounted == []
