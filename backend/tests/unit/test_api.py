import codecs
import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage

from src.api.main import app
from src.api.routers import sessions
from tests.target_schema import new_sqlite_store


@pytest.fixture
def store(tmp_path, monkeypatch):
    store = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'unit-api.sqlite3'}")
    monkeypatch.setattr(sessions, "get_postgres_memory_store", lambda: store)
    yield store
    store.close()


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


def test_turn_validates_required_fields():
    response = TestClient(app).post("/api/sessions/S000001/turns", json={"customer_id": "C001"})

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    locs = [error["loc"] for error in body["error"]["details"]["errors"]]
    assert ["body", "turn_id"] in locs and ["body", "message"] in locs


def test_turn_on_unknown_session_is_404_and_never_creates_it(store):
    response = TestClient(app).post(
        "/api/sessions/S999999/turns", json={"turn_id": "T1", "message": "Xin chào"}
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "SESSION_NOT_FOUND"
    assert store.get_session("S999999") is None


def test_chat_stream_sends_ordered_deltas_then_one_final_response(monkeypatch):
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


def test_chat_passes_eval_metadata_and_request_start(monkeypatch):
    from src.api.routers import chat
    captured = {}

    def invoke(**kwargs):
        captured.update(kwargs)
        return {"messages": [AIMessage(content="Câu trả lời.")], "session_id": kwargs["session_id"]}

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


def test_identity_prompt_round_trips_as_utf8_in_json_and_split_sse(monkeypatch, store):
    from src.graph.nodes.input_nodes import request_identity_node

    store.ensure_session(session_id="S000100", channel="web_chat")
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
        return {**identity_result, "session_id": kwargs["session_id"], "turn_id": kwargs["turn_id"]}

    monkeypatch.setattr(sessions, "invoke_customer_turn", invoke)
    client = TestClient(app)

    json_response = client.post(
        "/api/sessions/S000100/turns", json={"turn_id": "T-json", "message": "Xin tư vấn"}
    )
    assert json_response.status_code == 200
    assert json_response.headers["content-type"].startswith("application/json")
    assert json_response.json()["reply"] == expected

    sse_response = client.post(
        "/api/sessions/S000100/turns",
        json={"turn_id": "T-sse", "message": "Xin tư vấn"},
        headers={"Accept": "text/event-stream"},
    )
    assert sse_response.status_code == 200
    assert sse_response.headers["content-type"] == "text/event-stream; charset=utf-8"

    decoder = codecs.getincrementaldecoder("utf-8")()
    decoded_chunks = [decoder.decode(chunk, final=False) for chunk in sse_response.iter_bytes(chunk_size=1)]
    decoded_chunks.append(decoder.decode(b"", final=True))
    sse_text = "".join(decoded_chunks)

    assert "chưa nhận diện" in sse_text and "hỗ trợ chính xác" in sse_text
    assert "event: response\n" in sse_text
    response_event = next(
        line.removeprefix("data: ")
        for line in sse_text.splitlines()
        if line.startswith('data: {"type": "response"')
    )
    assert json.loads(response_event)["reply"] == expected
    assert sse_text.endswith('event: done\ndata: {"type": "done"}\n\n')


def test_turn_uses_session_channel_and_passes_metadata(monkeypatch, store):
    store.ensure_session(session_id="S000101", customer_id="C001", channel="zalo_oa")
    captured = {}

    def invoke(**kwargs):
        captured.update(kwargs)
        return {
            "messages": [AIMessage(content="Câu trả lời.")],
            "session_id": kwargs["session_id"],
            "turn_id": kwargs["turn_id"],
            "turn_number": 1,
        }

    monkeypatch.setattr(sessions, "invoke_customer_turn", invoke)

    response = TestClient(app).post(
        "/api/sessions/S000101/turns",
        json={"turn_id": "T1", "message": "Còn hàng không?", "metadata": {"name": "Lan"}},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["reply"] == "Câu trả lời."
    assert body["session_id"] == "S000101" and body["turn_id"] == "T1"
    assert set(body["latency"]) == {"ttft_ms", "total_ms"}
    assert captured["channel"] == "zalo_oa"
    assert captured["customer_id"] == "C001"
    assert captured["customer_info"] == {"name": "Lan"}


def _finalized(**overrides):
    result = {
        "session_id": "S000102",
        "customer_id": "C001",
        "status": "finalized",
        "finalized": True,
        "already_finalized": False,
        "empty_session": False,
        "working_events": 3,
        "episode": {"summary": "Khách gọi từ 0912345678", "outcome": "chot_don"},
        "episode_outcome": "chot_don",
        "profile_facts_written": ["budget_vnd"],
        "profile_facts": {"phone": "0912345678"},
        "persistence_warning": None,
    }
    return {**result, **overrides}


def test_end_session_returns_safe_summary(monkeypatch):
    captured = {}

    def finalize(session_id, customer_id=None, customer_info=None):
        captured.update(session_id=session_id, customer_id=customer_id)
        return _finalized(session_id=session_id)

    monkeypatch.setattr(sessions, "finalize_session", finalize)

    response = TestClient(app).post("/api/sessions/S000102/end", json={"customer_id": "C001"})

    assert response.status_code == 200
    assert response.json() == {
        "session_id": "S000102",
        "status": "finalized",
        "outcome": "chot_don",
        "episode_written": True,
        "working_events": 3,
        "profile_facts_written": ["budget_vnd"],
        "persistence_warning": None,
    }
    assert "0912345678" not in response.text
    assert captured == {"session_id": "S000102", "customer_id": "C001"}


@pytest.mark.parametrize(
    "overrides, status",
    [
        ({"status": "already_finalized", "already_finalized": True}, "already_finalized"),
        ({"status": "empty_session", "empty_session": True, "episode": None}, "empty_session"),
        ({"status": "failed", "finalized": False, "episode": None, "persistence_warning": "db"}, "failed"),
    ],
)
def test_end_session_reports_real_status_without_body(monkeypatch, overrides, status):
    monkeypatch.setattr(sessions, "finalize_session", lambda **_kwargs: _finalized(**overrides))

    body = TestClient(app).post("/api/sessions/S000102/end").json()

    assert body["status"] == status
    assert body["episode_written"] is (overrides.get("episode", {}) is not None)
