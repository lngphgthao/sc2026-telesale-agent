"""Contract tests for the M1 HTTP API against an isolated SQLite target schema."""

import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, messages_to_dict
from sqlalchemy import text

from src.api.main import app
from src.api.routers import chat, customers, graph_runner, products, sessions, transcriptions
from src.memory.pii import mask_text
from tests.target_schema import new_sqlite_store


@pytest.fixture
def store(tmp_path, monkeypatch):
    store = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'api.sqlite3'}")
    for module in (chat, customers, graph_runner, products, sessions):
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
    store.update_turn_latency("S000010", "T1", ttft_ms=900, total_ms=1500, input_mode="asr_transcript")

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
        client.post("/api/chat/end-session", json={"session_id": "S999999"}),
    ):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "SESSION_NOT_FOUND"


# -- chat ----------------------------------------------------------------------


def _fail_if_graph_runs(**_kwargs):
    raise AssertionError("graph must not run")


def test_completed_turn_is_replayed_without_running_graph(client, store, monkeypatch):
    store.ensure_session(session_id="S000020")
    _store_turn(store, "S000020", "T1", "Còn hàng không?", "Dạ còn hàng ạ.")
    monkeypatch.setattr(chat, "invoke_customer_turn", _fail_if_graph_runs)

    replay = client.post(
        "/api/chat",
        json={"session_id": "S000020", "turn_id": "T1", "message": "Còn hàng không?"},
    )
    assert replay.status_code == 200
    assert replay.json()["reply"] == "Dạ còn hàng ạ."
    assert replay.json()["turn_number"] == 1

    streamed = client.post(
        "/api/chat",
        json={"session_id": "S000020", "turn_id": "T1", "message": "Còn hàng không?", "stream": True},
    )
    payloads = _sse_payloads(streamed)
    assert "".join(p["delta"] for p in payloads if p.get("type") == "token") == "Dạ còn hàng ạ."
    assert payloads[-1] == {"done": True}

    mismatch = client.post(
        "/api/chat",
        json={"session_id": "S000020", "turn_id": "T1", "message": "Câu khác"},
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["error"]["code"] == "VALIDATION_ERROR"


def test_turn_in_progress_and_closed_sessions_are_409(client, store, monkeypatch):
    store.ensure_session(session_id="S000021", customer_id="C001")
    monkeypatch.setattr(chat, "invoke_customer_turn", _fail_if_graph_runs)
    chat._in_flight.add(("S000021", "T9"))
    try:
        busy = client.post("/api/chat", json={"session_id": "S000021", "turn_id": "T9", "message": "Hi"})
    finally:
        chat._in_flight.discard(("S000021", "T9"))
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "TURN_IN_PROGRESS"

    other = client.post("/api/chat", json={"session_id": "S000021", "customer_id": "C002", "message": "Hi"})
    assert other.status_code == 409 and other.json()["error"]["code"] == "SESSION_CUSTOMER_MISMATCH"

    store.finalize_empty_session(session_id="S000021", customer_id=None, ended_at="2026-10-15T10:00:00+00:00")
    ended = client.post("/api/chat", json={"session_id": "S000021", "message": "Hi"})
    assert ended.status_code == 409 and ended.json()["error"]["code"] == "SESSION_ENDED"


def test_stream_emits_tokens_tools_memory_events_and_latency(client, store, monkeypatch):
    store.ensure_session(session_id="S000022")

    def invoke(**kwargs):
        kwargs["on_session_ready"](kwargs["session_id"])
        kwargs["on_tool_result"]({"name": "inventory.check", "status": "success", "duration_ms": None})
        kwargs["on_reply_ready"]("Dạ mẫu này còn 3 chiếc ạ.")
        _store_turn(store, kwargs["session_id"], kwargs["turn_id"], kwargs["message"], "Dạ mẫu này còn 3 chiếc ạ.")
        return {
            "messages": [AIMessage(content="Dạ mẫu này còn 3 chiếc ạ.")],
            "session_id": kwargs["session_id"],
            "turn_id": kwargs["turn_id"],
            "turn_number": 1,
        }

    monkeypatch.setattr(chat, "invoke_customer_turn", invoke)
    response = client.post(
        "/api/chat",
        json={
            "session_id": "S000022", "turn_id": "T1", "message": "Còn hàng không?",
            "stream": True, "input_mode": "chat_teencode",
        },
    )

    payloads = _sse_payloads(response)
    types = [p.get("type") for p in payloads]
    assert types[0] == "session"
    assert types.index("tool_call") < types.index("token") < types.index("memory_event") < types.index("response")
    assert "".join(p["delta"] for p in payloads if p.get("type") == "token") == "Dạ mẫu này còn 3 chiếc ạ."
    memory = next(p for p in payloads if p.get("type") == "memory_event")["memory_event"]
    assert memory["kind"] == "turn_saved" and memory["turn_number"] == 1
    final = next(p for p in payloads if p.get("type") == "response")
    assert final["latency"]["ttft_ms"] <= final["latency"]["total_ms"]
    stored = store.get_turn("S000022", "T1")
    assert stored["total_latency_ms"] == final["latency"]["total_ms"]
    assert stored["trace_json"]["input_mode"] == "chat_teencode"
    assert ("S000022", "T1") not in chat._in_flight


def test_stream_errors_use_shared_error_shape(client, store, monkeypatch):
    def invoke(**_kwargs):
        raise RuntimeError("LLM exploded with secret details")

    monkeypatch.setattr(chat, "invoke_customer_turn", invoke)
    response = client.post("/api/chat", json={"message": "Hi", "stream": True})

    error = next(p for p in _sse_payloads(response) if p.get("type") == "error")
    assert error["error"] == {"code": "INTERNAL_ERROR", "message": "Internal server error."}
    assert "secret details" not in response.text
    assert "event: error" in response.text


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
            "tool_calls": [
                {"id": "c1", "name": "order.create", "args": {"customer_phone": "0912345678"}},
                {"id": "c2", "name": "catalog.search", "args": {"query": "máy lọc"}},
            ],
            "tool_results": [
                {"tool_call_id": "c1", "name": "order.create", "result": {"order_id": "OD000001", "status": "created"}},
                {"tool_call_id": "c2", "name": "catalog.search", "result": {"items": []}},
            ],
        },
    )
    turn_id = store.get_session_events("S000030")[0]["event_id"]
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


def test_customer_profile_is_masked_and_hides_channel_ids(client, store):
    _seed_customer_history(store)

    body = client.get("/api/customers/C001").json()

    assert body["phone_masked"] == "******5678"
    assert sorted(body["linked_channels"]) == ["chat_fanpage", "hotline", "zalo_oa"]
    assert body["profile_facts"] == [
        {"key": "budget_vnd", "value": 15000000, "status": "active", "valid_until": None,
         "updated_at": "2026-10-15T09:02:00+00:00"},
    ]
    raw = json.dumps(body)
    assert "zalo_secret_id" not in raw and "fb.secret" not in raw and "0912345678" not in raw
    assert client.get("/api/customers/C404").json()["error"]["code"] == "CUSTOMER_NOT_FOUND"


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
            "'{\"_internal_price_floor_vnd\": 3900000}', 40), "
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

    later = client.get("/api/products", params={"on": "2026-10-18", "category": "the-thao"}).json()
    assert [item["sku"] for item in later["data"]] == ["SKU-SN-RUN2"]
    assert later["data"][0]["stock"] == 2

    first = client.get("/api/products", params={"limit": 1}).json()
    second = client.get("/api/products", params={"limit": 1, "cursor": first["next_cursor"]}).json()
    assert [first["data"][0]["sku"], second["data"][0]["sku"]] == ["SKU-AP-X", "SKU-SN-RUN2"]
    assert second["next_cursor"] is None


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
            model="faster-whisper-small",
        )

    monkeypatch.setattr(asr_service, "transcribe", fake_transcribe)
    response = client.post("/api/transcriptions", files={"file": ("call.webm", b"audio-bytes", "audio/webm")})

    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "em muốn mua máy lọc"
    assert body["segments"][0]["end_ms"] == 1200
    assert body["model"] == "faster-whisper-small"
    assert seen == {"language": "vi", "bytes": b"audio-bytes"}

    monkeypatch.setattr(asr_service, "transcribe", lambda *_args: asr_service.Transcript("", [], 0, "m"))
    empty = client.post("/api/transcriptions", files={"file": ("call.wav", b"x", "audio/wav")})
    assert empty.status_code == 422
