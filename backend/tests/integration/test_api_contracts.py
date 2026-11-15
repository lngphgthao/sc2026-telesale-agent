"""Contract tests for the M1 HTTP API against an isolated SQLite target schema."""

import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, messages_to_dict
from sqlalchemy import text

from src.api.main import app
from src.api.routers import catalog, customers, graph_runner, products, sessions, transcriptions
from src.memory.pii import mask_text
from src.services import read_repository
from tests.target_schema import new_sqlite_store

SSE = {"Accept": "text/event-stream"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    store = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'api.sqlite3'}")
    for module in (catalog, customers, graph_runner, products, sessions):
        monkeypatch.setattr(module, "get_postgres_memory_store", lambda: store)
    yield store
    store.close()


@pytest.fixture
def client():
    return TestClient(app)


def _seed_customer(store, customer_id="C001", phone="0912345678", **extra):
    with store.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO customers (customer_id, name, honorific, phone, zalo_id, fb_id, region, status) "
                "VALUES (:cid, :name, :honorific, :phone, :zalo, :fb, 'bac', 'active')"
            ),
            {
                "cid": customer_id,
                "name": extra.get("name", "Lan"),
                "honorific": "chị",
                "phone": phone,
                "zalo": extra.get("zalo_id"),
                "fb": extra.get("fb_id"),
            },
        )


def _store_turn(store, session_id, turn_id, human, ai, customer_id=None):
    store.append_turn(
        session_id=session_id,
        turn_id=turn_id,
        customer_id=customer_id,
        created_at="2026-10-15T09:00:00+00:00",
        payload={
            "messages": messages_to_dict([HumanMessage(content=human), AIMessage(content=ai)]),
            "identity": {},
            "tool_calls": [],
            "tool_results": [],
            "call_brief": {},
            "status": {"input_valid": True, "is_handoff": False},
        },
    )


def _sse_payloads(response):
    return [
        json.loads(line[6:])
        for line in response.text.splitlines()
        if line.startswith("data: {")
    ]


# -- conventions ---------------------------------------------------------------


def test_internal_token_is_required_when_configured(client, monkeypatch, store):
    monkeypatch.setenv("BACKEND_INTERNAL_TOKEN", "secret-token")
    assert client.get("/api/products").status_code == 401
    assert client.get("/api/products").json()["error"]["code"] == "UNAUTHORIZED"
    assert client.get("/api/products", headers={"X-Internal-Token": "secret-token"}).status_code == 200
    assert client.get("/health").status_code == 200


def test_unknown_route_uses_shared_error_body(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_mask_text_hides_phone_cccd_and_bank_numbers_but_keeps_prices_and_uuids():
    masked = mask_text(
        "SĐT 0912345678, CCCD 012345678901, STK 9704123456789, giá 4.290.000đ, "
        "id 550e8400-e29b-41d4-a716-446655440000"
    )
    assert "0912345678" not in masked and "******5678" in masked
    assert "012345678901" not in masked and "9704123456789" not in masked
    assert "4.290.000đ" in masked
    assert "550e8400-e29b-41d4-a716-446655440000" in masked


# -- sessions ------------------------------------------------------------------


def _fake_crm(monkeypatch, result):
    from src.tools import tool_repository

    monkeypatch.setattr(
        tool_repository,
        "crm_get_customer",
        type("FakeCRM", (), {"invoke": staticmethod(lambda _payload: dict(result))})(),
    )


def test_create_session_resolves_customer_and_returns_call_brief(client, store, monkeypatch):
    _seed_customer(store)
    _fake_crm(monkeypatch, {
        "found": True, "customer_id": "C001", "name": "Lan", "honorific": "chị",
        "phone": "0912345678", "ambiguous": False, "error": None,
    })
    from src.graph.nodes import input_nodes
    from src.memory.profile.profile_store import ProfileStore

    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: store)
    monkeypatch.setattr(input_nodes, "get_profile_store", lambda: ProfileStore(postgres_store=store))

    response = client.post(
        "/api/sessions",
        json={"channel": "hotline", "identity": {"phone": "0912 345 678"}},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["identity_status"] == "resolved"
    assert body["customer"] == {
        "customer_id": "C001", "name": "Lan", "honorific": "chị", "phone_masked": "******5678",
    }
    assert body["call_brief"]["status"] == "empty"
    assert isinstance(body["call_brief"]["latency_ms"], int)
    assert "0912345678" not in response.text
    session = store.get_session(body["session_id"])
    assert session["customer_id"] == "C001"
    assert session["channel"] == "hotline"
    assert session["call_brief_json"]["customer_name"] == "Lan"


def test_create_session_with_shared_phone_returns_no_customer_or_candidates(client, store, monkeypatch):
    _fake_crm(monkeypatch, {"found": False, "ambiguous": True, "error": None})

    response = client.post("/api/sessions", json={"channel": "hotline", "identity": {"phone": "0958421083"}})

    assert response.status_code == 201
    body = response.json()
    assert body["identity_status"] == "ambiguous"
    assert body["customer"] is None and body["call_brief"] is None
    assert store.get_session(body["session_id"])["customer_id"] is None


def test_create_session_without_identity_needs_input(client, store):
    body = client.post("/api/sessions", json={}).json()
    assert body["identity_status"] == "needs_input"
    assert body["channel"] == "web_chat"
    assert body["call_date"] == "2026-10-15"


def test_telegram_worker_session_turn_and_end_use_client_turn_id(client, store, monkeypatch):
    """Đúng chuỗi request của worker Telegram: turn_id ``T+Base64`` không phải mã chuẩn."""
    created = client.post("/api/sessions", json={"channel": "telegram", "call_date": "2026-11-08"})
    assert created.status_code == 201
    session_id = created.json()["session_id"]
    stored = store.get_session(session_id)
    assert (stored["channel"], stored["call_date"], stored["status"]) == ("telegram", "2026-11-08", "active")

    def invoke(**kwargs):
        assert kwargs["channel"] == "telegram"
        _store_turn(store, kwargs["session_id"], kwargs["turn_id"], kwargs["message"], "Dạ em chào anh/chị ạ.")
        return {"messages": [AIMessage(content="Dạ em chào anh/chị ạ.")], "session_id": kwargs["session_id"],
                "turn_id": kwargs["turn_id"], "is_handoff": False}

    monkeypatch.setattr(sessions, "invoke_customer_turn", invoke)
    turn = {"turn_id": "T0123456789abcdefghijkl", "message": "Chào shop", "input_mode": "chat_teencode",
            "metadata": {"call_date": "2026-11-08", "channel": "telegram"}}
    assert client.post(f"/api/sessions/{session_id}/turns", json=turn).json()["reply"] == "Dạ em chào anh/chị ạ."
    assert client.get(f"/api/sessions/{session_id}").json()["status"] == "active"

    ended = client.post(f"/api/sessions/{session_id}/end")
    assert ended.status_code == 200
    assert ended.json()["status"] in {"finalized", "already_finalized", "empty_session"}


def test_create_session_rejects_invalid_phone_and_reports_crm_outage(client, store, monkeypatch):
    invalid = client.post("/api/sessions", json={"identity": {"phone": "123"}})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "VALIDATION_ERROR"

    _fake_crm(monkeypatch, {"found": False, "error": "database_lookup_failed: OperationalError"})
    outage = client.post("/api/sessions", json={"identity": {"phone": "0912345678"}})
    assert outage.status_code == 503
    assert outage.json()["error"]["code"] == "UPSTREAM_UNAVAILABLE"


def test_get_session_and_turns_restore_masked_transcript(client, store):
    store.ensure_session(session_id="S000010", channel="zalo_oa")
    for number in range(1, 4):
        _store_turn(store, "S000010", f"T{number}", f"SĐT em 0912345678 lượt {number}", f"Dạ lượt {number}")
    store.update_turn_latency("T1", ttft_ms=900, total_latency_ms=1500, input_mode="asr_transcript")

    session = client.get("/api/sessions/S000010").json()
    assert session["status"] == "active" and session["channel"] == "zalo_oa"
    assert session["customer"] is None

    first = client.get("/api/sessions/S000010/turns", params={"limit": 2}).json()
    assert [turn["turn_id"] for turn in first["data"]] == ["T1", "T2"]
    assert first["data"][0]["latency"] == {"ttft_ms": 900, "total_ms": 1500}
    assert "0912345678" not in json.dumps(first)
    assert "******5678" in first["data"][0]["customer_text"]
    second = client.get("/api/sessions/S000010/turns", params={"cursor": first["next_cursor"]}).json()
    assert [turn["turn_id"] for turn in second["data"]] == ["T3"]
    assert second["next_cursor"] is None
    assert store.get_turn("S000010", "T1")["trace_json"]["input_mode"] == "asr_transcript"


def test_missing_session_is_404(client, store):
    for response in (
        client.get("/api/sessions/S999999"),
        client.get("/api/sessions/S999999/turns"),
        client.post("/api/sessions/S999999/end"),
    ):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "SESSION_NOT_FOUND"


def test_session_list_and_stats_summarize_turns_without_raw_phone(client, store):
    _seed_customer(store)
    store.ensure_session(session_id="S000040", customer_id="C001", channel="hotline")
    _store_turn(store, "S000040", "T1", "SĐT em 0912345678", "Dạ em ghi nhận ạ.")
    store.ensure_session(session_id="S000041", channel="zalo_oa")
    store.ensure_session(session_id="S000042", customer_id="C001", channel="hotline")
    with store.engine.begin() as connection:
        connection.execute(text(
            "UPDATE conversation_sessions SET started_at = CASE session_id "
            "WHEN 'S000040' THEN '2026-10-15T09:00:00' WHEN 'S000041' THEN '2026-10-15T10:00:00' "
            "ELSE '2026-10-14T09:00:00' END, call_date = '2026-10-15'"
        ))
        connection.execute(text(
            "UPDATE conversation_sessions SET status = 'ended', outcome = 'chuyen_may', "
            "ended_at = '2026-10-14T09:30:00' WHERE session_id = 'S000042'"
        ))

    body = client.get("/api/sessions").json()
    assert [item["session_id"] for item in body["data"]] == ["S000041", "S000040", "S000042"]
    first = next(item for item in body["data"] if item["session_id"] == "S000040")
    assert first["customer"]["phone_masked"] == "******5678"
    assert (first["turn_count"], first["has_handoff"]) == (1, False)
    assert first["last_message_preview"] == "Dạ em ghi nhận ạ."
    assert "0912345678" not in json.dumps(body)

    page1 = client.get("/api/sessions", params={"limit": 2}).json()
    page2 = client.get("/api/sessions", params={"limit": 2, "cursor": page1["next_cursor"]}).json()
    assert [item["session_id"] for item in page1["data"] + page2["data"]] == ["S000041", "S000040", "S000042"]
    assert page2["next_cursor"] is None

    filtered = client.get("/api/sessions", params={"customer_id": "C001", "status": "ended"}).json()
    assert [item["session_id"] for item in filtered["data"]] == ["S000042"]
    assert filtered["data"][0]["has_handoff"] is True

    stats = client.get("/api/sessions/stats").json()
    assert stats == {
        "active": 2, "ended": 1, "handoff": 1,
        "by_outcome": {"chot_don": 0, "hen_goi_lai": 0, "chuyen_may": 1, "tu_choi": 0, "other": 0},
        "calls_to_close": {"customers": 0, "average": None},
        "latency": {
            "samples": 0, "p50_ms": None, "p95_ms": None,
            "ttft_samples": 0, "ttft_p50_ms": None, "ttft_p95_ms": None,
        },
    }
    assert client.get("/api/sessions", params={"status": "open"}).status_code == 422


# -- turns ---------------------------------------------------------------------


def _fail_if_graph_runs(**_kwargs):
    raise AssertionError("graph must not run")


def test_completed_turn_is_replayed_without_running_graph(client, store, monkeypatch):
    store.ensure_session(session_id="S000020")
    _store_turn(store, "S000020", "T1", "Còn hàng không?", "Dạ còn hàng ạ.")
    monkeypatch.setattr(sessions, "invoke_customer_turn", _fail_if_graph_runs)
    request = {"turn_id": "T1", "message": "Còn hàng không?"}

    replay = client.post("/api/sessions/S000020/turns", json=request)
    assert replay.status_code == 200
    assert replay.json()["reply"] == "Dạ còn hàng ạ."
    assert replay.json()["turn_number"] == 1

    streamed = client.post("/api/sessions/S000020/turns", json=request, headers=SSE)
    payloads = _sse_payloads(streamed)
    assert "".join(p["delta"] for p in payloads if p.get("type") == "token") == "Dạ còn hàng ạ."
    assert payloads[-1] == {"type": "done"}

    mismatch = client.post("/api/sessions/S000020/turns", json={"turn_id": "T1", "message": "Câu khác"})
    assert mismatch.status_code == 422
    assert mismatch.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_turn_in_progress_and_closed_sessions_are_409(client, store, monkeypatch):
    store.ensure_session(session_id="S000021", customer_id="C001")
    monkeypatch.setattr(sessions, "invoke_customer_turn", _fail_if_graph_runs)
    sessions._in_flight.add(("S000021", "T9"))
    try:
        busy = client.post("/api/sessions/S000021/turns", json={"turn_id": "T9", "message": "Hi"})
    finally:
        sessions._in_flight.discard(("S000021", "T9"))
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "TURN_IN_PROGRESS"

    other = client.post(
        "/api/sessions/S000021/turns", json={"turn_id": "T1", "customer_id": "C002", "message": "Hi"}
    )
    assert other.status_code == 409 and other.json()["error"]["code"] == "SESSION_CUSTOMER_MISMATCH"

    store.finalize_empty_session(session_id="S000021", customer_id=None, ended_at="2026-10-15T10:00:00+00:00")
    ended = client.post("/api/sessions/S000021/turns", json={"turn_id": "T2", "message": "Hi"})
    assert ended.status_code == 409 and ended.json()["error"]["code"] == "SESSION_ENDED"


def test_stream_emits_tokens_tools_memory_events_and_latency(client, store, monkeypatch):
    store.ensure_session(session_id="S000022")

    def invoke(**kwargs):
        kwargs["on_session_ready"](kwargs["session_id"])
        kwargs["on_tool_result"]({"name": "inventory.check", "status": "success", "duration_ms": None})
        kwargs["on_reply_ready"]("Dạ mẫu này còn 3 chiếc ạ.")
        _store_turn(store, kwargs["session_id"], kwargs["turn_id"], kwargs["message"], "Dạ mẫu này còn 3 chiếc ạ.")
        # Graph runner sở hữu cả phép đo và lưu latency/input_mode.
        latency = {"ttft_ms": 5, "total_ms": 7}
        store.update_turn_latency(kwargs["turn_id"], ttft_ms=5, total_latency_ms=7,
                                  input_mode=kwargs["input_mode"])
        return {
            "messages": [AIMessage(content="Dạ mẫu này còn 3 chiếc ạ.")],
            "session_id": kwargs["session_id"],
            "turn_id": kwargs["turn_id"],
            "turn_number": 1,
            "_latency": latency,
        }

    monkeypatch.setattr(sessions, "invoke_customer_turn", invoke)
    response = client.post(
        "/api/sessions/S000022/turns",
        json={"turn_id": "T1", "message": "Còn hàng không?", "input_mode": "chat_teencode"},
        headers=SSE,
    )

    payloads = _sse_payloads(response)
    types = [p.get("type") for p in payloads]
    assert types[0] == "session"
    assert types.index("tool_call") < types.index("token") < types.index("memory_event") < types.index("response")
    assert types[-1] == "done"
    assert "event: memory_event\n" in response.text
    assert "".join(p["delta"] for p in payloads if p.get("type") == "token") == "Dạ mẫu này còn 3 chiếc ạ."
    memory = next(p for p in payloads if p.get("type") == "memory_event")["memory_event"]
    assert memory["kind"] == "turn_saved" and memory["turn_number"] == 1
    final = next(p for p in payloads if p.get("type") == "response")
    assert final["latency"]["ttft_ms"] <= final["latency"]["total_ms"]
    stored = store.get_turn("S000022", "T1")
    assert stored["total_latency_ms"] == final["latency"]["total_ms"]
    assert stored["trace_json"]["input_mode"] == "chat_teencode"
    assert ("S000022", "T1") not in sessions._in_flight


def test_stream_errors_use_shared_error_shape(client, store, monkeypatch):
    def invoke(**_kwargs):
        raise RuntimeError("LLM exploded with secret details")

    store.ensure_session(session_id="S000023")
    monkeypatch.setattr(sessions, "invoke_customer_turn", invoke)
    response = client.post("/api/sessions/S000023/turns", json={"turn_id": "T1", "message": "Hi"}, headers=SSE)

    error = next(p for p in _sse_payloads(response) if p.get("type") == "error")
    assert error["error"] == {"code": "INTERNAL_ERROR", "message": "Internal server error.", "details": {}}
    assert "secret details" not in response.text
    assert "event: error" in response.text
    assert ("S000023", "T1") not in sessions._in_flight


def test_end_session_is_idempotent_on_real_store(client, store, monkeypatch):
    from src.graph.nodes import persistence_nodes

    monkeypatch.setattr(persistence_nodes, "get_working_memory_store", lambda: store)
    store.ensure_session(session_id="S000024", channel="web_chat")

    first = client.post("/api/sessions/S000024/end").json()
    second = client.post("/api/sessions/S000024/end").json()

    assert first["status"] == "empty_session" and first["episode_written"] is False
    assert second["status"] in {"already_finalized", "empty_session"}
    assert store.get_session("S000024")["status"] == "ended"
    ended = client.post("/api/sessions/S000024/turns", json={"turn_id": "T1", "message": "Hi"})
    assert ended.json()["error"]["code"] == "SESSION_ENDED"


# -- customers -----------------------------------------------------------------


def _seed_customer_history(store):
    _seed_customer(store, zalo_id="zalo_secret_id", fb_id="fb.secret")
    store.ensure_session(session_id="S000030", customer_id="C001", channel="hotline")
    store.append_turn(
        session_id="S000030",
        turn_id="T1",
        customer_id="C001",
        created_at="2026-10-15T09:00:00+00:00",
        payload={
            "messages": messages_to_dict([HumanMessage(content="Đặt máy"), AIMessage(content="Dạ đã tạo đơn.")]),
        },
    )
    turn_id = store.get_session_events("S000030")[0]["event_id"]
    # Runtime ghi tool_calls qua tool_observer.record_tool_call, không qua payload của lượt.
    with store.engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO tool_calls (tool_call_id, turn_id, tool_name, arguments_masked, "
            "result_masked, status, created_at) VALUES "
            "('TC00000001', :turn, 'order.create', '{\"customer_phone\": \"******5678\"}', "
            "'{\"order_id\": \"OD000001\", \"status\": \"created\"}', 'success', '2026-10-15T09:00:00+00:00'), "
            "('TC00000002', :turn, 'catalog.search', '{\"query\": \"máy lọc\"}', "
            "'{\"items\": []}', 'success', '2026-10-15T09:00:00+00:00')"
        ), {"turn": turn_id})
    store.save_profile_facts("C001", [{"key": "budget_vnd", "value": 12000000}], "S000030",
                             "2026-10-15T09:01:00+00:00", source_event_id=turn_id)
    store.save_profile_facts("C001", [{"key": "budget_vnd", "value": 15000000}], "S000030",
                             "2026-10-15T09:02:00+00:00", source_event_id=turn_id)
    store.save_episode(session_id="S000030", customer_id="C001", ended_at="2026-10-15T09:03:00+00:00",
                       payload={"summary": "Khách gọi từ 0912345678 và chốt đơn.", "outcome": "chot_don"})
    with store.engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO orders (order_id, customer_id, status, total_vnd, order_date) VALUES "
            "('OD000001', 'C001', 'created', 4590000, '2026-10-15'), "
            "('OD000000', 'C001', 'delivered', 100000, '2026-02-01')"
        ))
        connection.execute(text(
            "INSERT INTO order_items (order_item_id, order_id, sku, variant_sku, quantity, unit_price_vnd, "
            "line_total_vnd, product_snapshot) VALUES "
            "('I1', 'OD000001', 'SKU-AP-X', NULL, 1, 4890000, 4890000, '{\"name\": \"AirPure X\"}')"
        ))
        connection.execute(text(
            "INSERT INTO order_promotions (order_id, promo_code, discount_vnd) VALUES ('OD000001', 'AIR-OCT', 300000)"
        ))
        connection.execute(text(
            "INSERT INTO callbacks (callback_id, customer_id, source_session_id, requested_at, scheduled_at, status) "
            "VALUES ('CB1', 'C001', 'S000030', '2026-10-15T09:00:00', '2026-10-19T09:00:00', 'scheduled')"
        ))


def test_staff_customer_profile_shows_contact_but_session_stays_masked(client, store):
    _seed_customer_history(store)

    body = client.get("/api/customers/C001").json()

    assert body["phone_masked"] == "******5678"
    assert (body["phone"], body["zalo_id"], body["fb_id"]) == ("0912345678", "zalo_secret_id", "fb.secret")
    assert sorted(body["linked_channels"]) == ["chat_fanpage", "hotline", "zalo_oa"]
    assert body["profile_facts"] == [
        {"key": "budget_vnd", "value": 15000000, "status": "active", "valid_until": None,
         "updated_at": "2026-10-15T09:02:00+00:00"},
    ]
    session = client.get("/api/sessions/S000030").json()
    assert session["customer"]["phone_masked"] == "******5678"
    raw = json.dumps(session)
    assert "zalo_secret_id" not in raw and "fb.secret" not in raw and "0912345678" not in raw
    assert client.get("/api/customers/C404").json()["error"]["code"] == "CUSTOMER_NOT_FOUND"


def test_customer_directory_searches_and_pages_with_staff_contact(client, store):
    _seed_customer(store, "C001", "0912345678", name="Lan")
    _seed_customer(store, "C002", "0987654321", name="Minh", zalo_id="zalo.minh")
    store.ensure_session(session_id="S000050", customer_id="C002", channel="zalo_oa")

    body = client.get("/api/customers").json()
    assert [item["customer_id"] for item in body["data"]] == ["C001", "C002"]
    minh = body["data"][1]
    assert (minh["session_count"], minh["phone_masked"], minh["status"]) == (1, "******4321", "active")
    assert (minh["phone"], minh["zalo_id"], minh["fb_id"]) == ("0987654321", "zalo.minh", None)

    assert [c["customer_id"] for c in client.get("/api/customers", params={"query": "minh"}).json()["data"]] == ["C002"]
    assert [c["customer_id"] for c in client.get("/api/customers", params={"query": "5678"}).json()["data"]] == ["C001"]

    first = client.get("/api/customers", params={"limit": 1}).json()
    second = client.get("/api/customers", params={"limit": 1, "cursor": first["next_cursor"]}).json()
    assert [first["data"][0]["customer_id"], second["data"][0]["customer_id"]] == ["C001", "C002"]
    assert second["next_cursor"] is None


def test_customer_orders_and_callbacks(client, store):
    _seed_customer_history(store)

    first = client.get("/api/customers/C001/orders", params={"limit": 1}).json()
    assert first["data"][0] == {
        "order_id": "OD000001", "order_date": "2026-10-15", "status": "created", "total_vnd": 4590000,
        "items": [{"sku": "SKU-AP-X", "variant_sku": None, "quantity": 1, "unit_price_vnd": 4890000,
                   "line_total_vnd": 4890000, "name": "AirPure X"}],
        "promotions": [{"promo_code": "AIR-OCT", "discount_vnd": 300000}],
    }
    second = client.get("/api/customers/C001/orders", params={"cursor": first["next_cursor"]}).json()
    assert [order["order_id"] for order in second["data"]] == ["OD000000"]
    assert second["next_cursor"] is None

    callbacks = client.get("/api/customers/C001/callbacks").json()
    assert callbacks["data"][0]["callback_id"] == "CB1"
    assert callbacks["data"][0]["source_session_id"] == "S000030"


def test_memory_timeline_covers_every_layer_newest_first(client, store):
    _seed_customer_history(store)

    body = client.get("/api/customers/C001/memory-events", params={"limit": 50}).json()

    kinds = [event["kind"] for event in body["data"]]
    assert kinds[:3] == ["episode_written", "fact_superseded", "fact_set"]
    # The turn and its order.create call share a timestamp; ties sort by event_id.
    assert sorted(kinds[3:]) == ["order_created", "turn_saved"]
    superseded = next(e for e in body["data"] if e["kind"] == "fact_superseded")
    assert (superseded["value"], superseded["previous_value"]) == (15000000, 12000000)
    assert superseded["session_id"] == "S000030" and superseded["turn_number"] == 1
    episode = next(e for e in body["data"] if e["kind"] == "episode_written")
    assert "0912345678" not in episode["summary"]
    assert "catalog.search" not in json.dumps(body)

    page1 = client.get("/api/customers/C001/memory-events", params={"limit": 2}).json()
    page2 = client.get("/api/customers/C001/memory-events",
                       params={"limit": 50, "cursor": page1["next_cursor"]}).json()
    ids = [e["event_id"] for e in page1["data"] + page2["data"]]
    assert ids == [e["event_id"] for e in body["data"]]

    profile_only = client.get("/api/customers/C001/memory-events", params={"layer": "profile"}).json()
    assert {e["layer"] for e in profile_only["data"]} == {"profile"}
    assert client.get("/api/customers/C001/memory-events", params={"cursor": "%%%"}).status_code == 400


# -- products ------------------------------------------------------------------


def test_products_use_stock_as_of_date_and_never_expose_attributes(client, store):
    with store.engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO products (sku, name, category, brand, list_price_vnd, attributes, stock) VALUES "
            "('SKU-AP-X', 'AirPure X', 'gia-dung/may-loc', 'AirPure', 4890000, "
            "'{\"_internal_price_floor_vnd\": 3900000, \"warranty_months\": 24, "
            "\"discontinued\": true, \"successor_sku\": \"SKU-AP-Y\"}', 40), "
            "('SKU-SN-RUN2', 'Giày chạy Run2', 'the-thao/giay', 'SN', 1290000, '{}', 0)"
        ))
        connection.execute(text(
            "INSERT INTO product_variants (variant_sku, product_sku, size, color, price_delta_vnd, stock) VALUES "
            "('SKU-SN-RUN2-41-DEN', 'SKU-SN-RUN2', '41', 'den', 0, 9), "
            "('SKU-SN-RUN2-43-DEN', 'SKU-SN-RUN2', '43', 'den', 100000, 2)"
        ))
        connection.execute(text(
            "INSERT INTO inventory_snapshots (snapshot_id, sku, variant_sku, observed_on, quantity) VALUES "
            "('N1', NULL, 'SKU-SN-RUN2-41-DEN', '2026-10-15', 3), "
            "('N2', NULL, 'SKU-SN-RUN2-41-DEN', '2026-10-17', 0)"
        ))

    body = client.get("/api/products").json()
    run2 = next(item for item in body["data"] if item["sku"] == "SKU-SN-RUN2")
    assert [v["stock"] for v in run2["variants"]] == [3, 2]
    assert run2["stock"] == 5
    assert body["inventory_summary"] == {
        "total_skus": 2, "low_stock": 1, "out_of_stock": 0, "low_stock_threshold": 5,
    }
    assert "_internal_price_floor_vnd" not in json.dumps(body) and "attributes" not in json.dumps(body)
    assert "3900000" not in json.dumps(body)
    airpure = next(item for item in body["data"] if item["sku"] == "SKU-AP-X")
    assert (airpure["warranty_months"], airpure["discontinued"], airpure["successor_sku"]) == (24, True, "SKU-AP-Y")
    assert (run2["warranty_months"], run2["discontinued"], run2["successor_sku"]) == (None, False, None)

    later = client.get("/api/products", params={"on": "2026-10-18", "category": "the-thao"}).json()
    assert [item["sku"] for item in later["data"]] == ["SKU-SN-RUN2"]
    assert later["data"][0]["stock"] == 2

    first = client.get("/api/products", params={"limit": 1}).json()
    second = client.get("/api/products", params={"limit": 1, "cursor": first["next_cursor"]}).json()
    assert [first["data"][0]["sku"], second["data"][0]["sku"]] == ["SKU-AP-X", "SKU-SN-RUN2"]
    assert second["next_cursor"] is None


def _seed_promotions(store):
    with store.engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO products (sku, name, category, list_price_vnd, stock) VALUES "
            "('SKU-AP-X', 'AirPure X', 'gia-dung/may-loc-khong-khi', 4890000, 5)"
        ))
        connection.execute(text(
            "INSERT INTO promotions (promo_code, name, type, discount_vnd, discount_percent, stackable, "
            "conditions, starts_on, ends_on) VALUES "
            "('AIR-2ND-50', 'Máy thứ 2 giảm 50%', 'percent_second_item', 0, 50, 0, '{\"min_qty\": 2}', "
            "'2026-10-05', '2026-11-04'), "
            "('AP-SEP', 'Giảm AirPure tháng 9', 'fixed', 500000, NULL, 0, '{}', '2026-08-31', '2026-09-30'), "
            "('11-11', 'Giảm 15% dịp 11/11', 'percent', 0, 15, 0, '{}', '2026-11-11', '2026-11-12'), "
            "('RUN-10', 'Giảm 10% giày', 'percent', 0, 10, 0, '{\"exclude_variant_size\": [43]}', "
            "'2026-10-12', '2026-10-25')"
        ))
        connection.execute(text(
            "INSERT INTO promotion_products (promo_code, target_type, target_value) VALUES "
            "('AIR-2ND-50', 'category', 'gia-dung/may-loc-khong-khi'), ('AP-SEP', 'sku', 'SKU-AP-X'), "
            "('11-11', 'category', 'gia-dung'), ('RUN-10', 'sku', 'SKU-SN-RUN1')"
        ))


def test_promotions_status_follows_call_date_and_hide_conditions(client, store):
    _seed_promotions(store)

    body = client.get("/api/promotions").json()
    statuses = {item["promo_code"]: item["status"] for item in body["data"]}
    assert statuses == {"11-11": "upcoming", "AIR-2ND-50": "active", "AP-SEP": "expired", "RUN-10": "active"}
    air = next(item for item in body["data"] if item["promo_code"] == "AIR-2ND-50")
    assert air["discount_percent"] == 50.0
    assert air["targets"] == [{"target_type": "category", "target_value": "gia-dung/may-loc-khong-khi"}]
    assert "conditions" not in json.dumps(body) and "min_qty" not in json.dumps(body)

    active = client.get("/api/promotions", params={"status": "active", "sku": "SKU-AP-X"}).json()
    assert [item["promo_code"] for item in active["data"]] == ["AIR-2ND-50"]
    for_sku = client.get("/api/promotions", params={"sku": "SKU-AP-X"}).json()
    assert [item["promo_code"] for item in for_sku["data"]] == ["11-11", "AIR-2ND-50", "AP-SEP"]

    later = client.get("/api/promotions", params={"on": "2026-11-11", "status": "active"}).json()
    assert [item["promo_code"] for item in later["data"]] == ["11-11"]

    first = client.get("/api/promotions", params={"limit": 3}).json()
    rest = client.get("/api/promotions", params={"cursor": first["next_cursor"]}).json()
    assert [item["promo_code"] for item in rest["data"]] == ["RUN-10"]


def test_policies_exclude_internal_and_version_by_date(client, store, tmp_path, monkeypatch):
    policy_dir = tmp_path / "policy"
    policy_dir.mkdir()
    (policy_dir / "chinh-sach-doi-tra.md").write_text("# Đổi trả 30 ngày", encoding="utf-8")
    (policy_dir / "ghi-chu-nhap-hang-NOI-BO.md").write_text("Giá nhập NB-01", encoding="utf-8")
    monkeypatch.setattr(read_repository, "POLICY_DIR", policy_dir)
    with store.engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO policies (policy_id, title, visibility) VALUES "
            "('chinh-sach-doi-tra', 'Đổi trả 2026-10', 'customer'), "
            "('chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC', 'Đổi trả 2026-06', 'expired'), "
            "('ghi-chu-nhap-hang-NOI-BO', 'Nội bộ', 'internal')"
        ))
        connection.execute(text(
            "INSERT INTO policy_versions (policy_version_id, policy_id, effective_from, effective_to) VALUES "
            "('V1', 'chinh-sach-doi-tra', '2026-10-01', NULL), "
            "('V2', 'chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC', '2026-06-01', '2026-09-30'), "
            "('V3', 'ghi-chu-nhap-hang-NOI-BO', '2026-10-01', NULL)"
        ))

    body = client.get("/api/policies").json()
    assert {item["policy_id"]: item["status"] for item in body["data"]} == {
        "chinh-sach-doi-tra": "current",
        "chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC": "expired",
    }
    assert "NOI-BO" not in json.dumps(body)
    current = client.get("/api/policies", params={"status": "current"}).json()
    assert [item["policy_id"] for item in current["data"]] == ["chinh-sach-doi-tra"]
    before_change = client.get("/api/policies", params={"on": "2026-09-15"}).json()
    assert [item["policy_id"] for item in before_change["data"]] == ["chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC"]
    assert before_change["data"][0]["status"] == "current"

    detail = client.get("/api/policies/chinh-sach-doi-tra").json()
    assert detail["content"] == "# Đổi trả 30 ngày"
    assert detail["versions"] == [{"effective_from": "2026-10-01", "effective_to": None}]
    internal = client.get("/api/policies/ghi-chu-nhap-hang-NOI-BO")
    assert internal.status_code == 404 and internal.json()["error"]["code"] == "POLICY_NOT_FOUND"
    assert "NB-01" not in internal.text
    assert client.get("/api/policies/../secret").status_code == 404


# -- transcriptions ----------------------------------------------------------------


def test_transcription_validates_media_and_size(client, monkeypatch):
    unsupported = client.post("/api/transcriptions", files={"file": ("note.txt", b"hello", "text/plain")})
    assert unsupported.status_code == 415
    assert unsupported.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"

    monkeypatch.setattr(transcriptions, "MAX_AUDIO_BYTES", 4)
    too_large = client.post("/api/transcriptions", files={"file": ("a.wav", b"12345", "audio/wav")})
    assert too_large.status_code == 413
    assert too_large.json()["error"]["code"] == "AUDIO_TOO_LARGE"


def test_transcription_returns_text_and_segments(client, monkeypatch):
    from src.services import asr_service

    seen = {}

    def fake_transcribe(path, language):
        seen["language"] = language
        with open(path, "rb") as handle:
            seen["bytes"] = handle.read()
        return asr_service.Transcript(
            text="em muốn mua máy lọc",
            segments=[{"start_ms": 0, "end_ms": 1200, "text": "em muốn mua máy lọc"}],
            duration_ms=1200,
            model="zipformer-30m-rnnt",
        )

    monkeypatch.setattr(asr_service, "transcribe", fake_transcribe)
    response = client.post("/api/transcriptions", files={"file": ("call.webm", b"audio-bytes", "audio/webm")})

    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "em muốn mua máy lọc"
    assert body["segments"][0]["end_ms"] == 1200
    assert body["model"] == "zipformer-30m-rnnt"
    assert seen == {"language": "vi", "bytes": b"audio-bytes"}

    monkeypatch.setattr(asr_service, "transcribe", lambda *_args: asr_service.Transcript("", [], 0, "m"))
    empty = client.post("/api/transcriptions", files={"file": ("call.wav", b"x", "audio/wav")})
    assert empty.status_code == 422
