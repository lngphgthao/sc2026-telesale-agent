import json

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import text
from fastapi.testclient import TestClient

from src.api.main import app
from src.graph.nodes import input_nodes
from src.graph.nodes.input_nodes import build_call_brief_node, resolve_identity_node
from tests.target_schema import new_sqlite_store


def _create_v1_store(tmp_path):
    store = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'memory-v1.sqlite3'}")
    with store.engine.begin() as connection:
        connection.execute(
            text("INSERT INTO conversation_sessions (session_id, customer_id) VALUES ('SESSION-1', 'CUST-1')")
        )
    return store


def _seed_customer_memory(store):
    with store.engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO conversation_sessions (session_id, customer_id, channel, outcome, ended_at)
                VALUES ('OLD-1', 'CUST-1', 'hotline', 'hen_goi_lai', '2026-10-10T00:00:00+00:00'),
                       ('OLD-2', 'CUST-2', 'zalo_oa', 'khac', '2026-10-11T00:00:00+00:00')
                """
            )
        )
    for session_id, customer_id in (("OLD-1", "CUST-1"), ("OLD-2", "CUST-2")):
        store.append_turn(
            session_id=session_id,
            turn_id=f"TURN-{session_id}",
            customer_id=customer_id,
            created_at="2026-10-01T00:00:00+00:00",
            payload={"messages": []},
        )
    old1_turn = store.get_session_events("OLD-1")[0]["event_id"]
    old2_turn = store.get_session_events("OLD-2")[0]["event_id"]
    store.save_profile_facts(
        "CUST-1",
        [
            {"key": "preferred_category", "value": "air purifier"},
            {"key": "room_size_m2", "value": {"value": 20, "unit": "m2"}},
        ],
        "OLD-1",
        "2026-10-01T00:00:00+00:00",
        source_event_id=old1_turn,
    )
    store.save_profile_facts(
        "CUST-2",
        [{"key": "preferred_category", "value": "laptop"}],
        "OLD-2",
        "2026-10-02T00:00:00+00:00",
        source_event_id=old2_turn,
    )
    with store.engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO episodes
                    (episode_id, session_id, customer_id, summary_masked, useful_context, generated_at)
                VALUES (:episode_id, :session_id, :customer_id, :summary, :context, :generated_at)
                """
            ),
            [
                {
                    "episode_id": "EP-1",
                    "session_id": "OLD-1",
                    "customer_id": "CUST-1",
                    "summary": "Historical quote: 4,500,000 VND with promo OLD10.",
                    "context": json.dumps(
                        {
                            "current_need": "Máy lọc cho phòng ngủ",
                            "products_advised": [
                                {
                                    "sku": "SKU-AP-X",
                                    "name": "AirPure X",
                                    "price_quoted_vnd": 4_500_000,
                                    "promo_code": "OLD10",
                                    "in_stock": True,
                                }
                            ],
                            "open_questions": ["Diện tích phòng bao nhiêu?"],
                            "open_blockers": ["Chưa rõ diện tích phòng"],
                            "next_actions": ["Xác nhận diện tích phòng"],
                        }
                    ),
                    "generated_at": "2026-10-10T00:00:00+00:00",
                },
                {
                    "episode_id": "EP-2",
                    "session_id": "OLD-2",
                    "customer_id": "CUST-2",
                    "summary": "Private memory for customer two.",
                    "context": "{}",
                    "generated_at": "2026-10-11T00:00:00+00:00",
                },
            ],
        )


def _brief_state(customer_id="CUST-1", session_id="NEW-1"):
    return {
        "messages": [HumanMessage(content="Tôi muốn tiếp tục tư vấn")],
        "customer_id": customer_id,
        "customer_info": {
            "name": "Lan",
            "phone": "0901234567",
            "_input_text": "Tôi muốn tiếp tục tư vấn",
        },
        "session_id": session_id,
    }


def test_call_brief_restores_committed_facts_and_recent_episode(tmp_path, monkeypatch):
    store = _create_v1_store(tmp_path)
    _seed_customer_memory(store)
    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: store)
    # Use the real profile adapter with the isolated SQL store.
    from src.memory.profile.profile_store import ProfileStore

    monkeypatch.setattr(
        input_nodes, "get_profile_store", lambda: ProfileStore(postgres_store=store)
    )
    try:
        result = build_call_brief_node(_brief_state())
        brief = result["call_brief"]
        assert brief["profile_facts"]["preferred_category"] == "air purifier"
        assert brief["profile_facts"]["room_size_m2"] == {
            "value": 20,
            "unit": "m2",
        }
        assert "budget" not in brief["profile_facts"]
        assert "laptop" not in str(brief["profile_facts"])
        assert brief["recent_sessions"][0]["session_id"] == "OLD-1"
        assert "Historical" in brief["recent_sessions"][0]["summary"]
        assert brief["open_blockers"] == ["Chưa rõ diện tích phòng"]
        assert brief["open_questions"] == ["Diện tích phòng bao nhiêu?"]
        assert brief["suggested_next_action"].startswith(
            "Confirm whether this previous blocker remains"
        )
        assert brief["memory_status"] == "loaded"
        assert brief["memory_sources"]["profile_facts"]["preferred_category"][
            "session_id"
        ] == "OLD-1"
        assert brief["products_advised"] == [{"sku": "SKU-AP-X", "name": "AirPure X"}]
        assert brief["stale_warnings"]
        assert "price_quoted_vnd" not in str(brief["products_advised"])
        assert "OLD10" not in str(brief["products_advised"])
    finally:
        store.close()


def test_customer_without_history_gets_valid_empty_brief(tmp_path, monkeypatch):
    store = _create_v1_store(tmp_path)
    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: store)
    from src.memory.profile.profile_store import ProfileStore

    monkeypatch.setattr(
        input_nodes, "get_profile_store", lambda: ProfileStore(postgres_store=store)
    )
    try:
        brief = build_call_brief_node(_brief_state("CUST-EMPTY"))["call_brief"]
        assert brief["memory_status"] == "empty"
        assert brief["profile_facts"] == {}
        assert brief["recent_sessions"] == []
        assert brief["open_blockers"] == []
        assert brief["open_questions"] == []
        assert brief["suggested_next_action"]
    finally:
        store.close()


def test_newly_resolved_session_loads_memory_before_planning(tmp_path, monkeypatch):
    store = _create_v1_store(tmp_path)
    with store.engine.begin() as connection:
        connection.execute(
            text("INSERT INTO conversation_sessions (session_id, customer_id) VALUES ('SESSION-NEW', NULL)")
        )
    _seed_customer_memory(store)
    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: store)
    from src.memory.profile.profile_store import ProfileStore

    monkeypatch.setattr(
        input_nodes, "get_profile_store", lambda: ProfileStore(postgres_store=store)
    )
    monkeypatch.setattr(
        input_nodes,
        "crm_get_customer",
        type(
            "FakeCRM",
            (),
            {
                "invoke": staticmethod(
                    lambda _payload: {
                        "found": True,
                        "customer_id": "CUST-1",
                        "name": "Lan",
                        "honorific": None,
                        "phone": "0901234567",
                        "is_verified": True,
                        "ambiguous": False,
                        "error": None,
                    }
                )
            },
        )(),
    )
    from src.graph.builder import route_after_call_brief, route_after_identity

    try:
        initial = {
            "messages": [HumanMessage(content="Tôi muốn tiếp tục tư vấn")],
            "customer_info": {
                "phone": "0901234567",
                "name": "Lan",
                "_input_text": "Tôi muốn tiếp tục tư vấn",
            },
            "session_id": "SESSION-NEW",
        }
        resolved = resolve_identity_node(initial)
        assert resolved["customer_id"] == "CUST-1"
        resolved_state = {**initial, **resolved}
        assert route_after_identity(resolved_state) == "build_call_brief"
        brief_result = build_call_brief_node(resolved_state)
        brief = brief_result["call_brief"]
        assert route_after_call_brief({**resolved_state, **brief_result}) == "plan_step"

        assert brief["recent_sessions"][0]["session_id"] == "OLD-1"
        assert brief["profile_facts"]["preferred_category"] == "air purifier"
        with store.engine.connect() as connection:
            session = connection.execute(
                text(
                    """
                    SELECT customer_id, call_brief_json
                    FROM conversation_sessions WHERE session_id = 'SESSION-NEW'
                    """
                )
            ).mappings().one()
        assert session["customer_id"] == "CUST-1"
        # Only call_brief.schema.json fields are persisted; recent_sessions is not one.
        assert json.loads(session["call_brief_json"])["last_session"][
            "session_id"
        ] == "OLD-1"
        assert json.loads(session["call_brief_json"])["call_brief_revision"] == 1
    finally:
        store.close()


def test_memory_query_failure_is_reported_not_as_empty_success(tmp_path, monkeypatch):
    store = _create_v1_store(tmp_path)
    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: store)
    from src.memory.profile.profile_store import ProfileStore

    profile_store = ProfileStore(postgres_store=store)

    def fail_profile(_customer_id):
        raise RuntimeError("database unavailable")

    def fail_episodes(_customer_id, limit=10):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(
        profile_store, "get_profile_facts_with_provenance", fail_profile
    )
    monkeypatch.setattr(input_nodes, "get_profile_store", lambda: profile_store)
    monkeypatch.setattr(store, "get_recent_episodes", fail_episodes)
    try:
        brief = build_call_brief_node(_brief_state())["call_brief"]
        assert brief["memory_status"] == "error"
        assert brief["profile_facts"] == {}
        assert brief["recent_sessions"] == []
    finally:
        store.close()


def test_v1_fact_and_episode_writes_match_existing_columns(tmp_path):
    store = _create_v1_store(tmp_path)
    try:
        store.save_profile_facts(
            "CUST-1",
            [{"key": "preferred_category", "value": {"category": "appliance"}}],
            "SESSION-1",
            "2026-10-18T00:00:00+00:00",
        )
        store.save_episode(
            session_id="SESSION-1",
            customer_id="CUST-1",
            ended_at="2026-10-18T00:00:00+00:00",
            payload={
                "summary": "Session summary",
                "current_need": "Air purifier",
                "outcome": "chot_don",
                "products_advised": [{"sku": "SKU-1"}],
                "open_questions": ["Room size?"],
                "open_blockers": ["Awaiting room size"],
                "next_actions": ["Confirm room size"],
                "turn_count": 2,
            },
        )

        assert store.get_profile_facts("CUST-1") == {
            "preferred_category": {"category": "appliance"}
        }
        episode = store.get_episode("SESSION-1")
        assert episode["summary"] == "Session summary"
        assert episode["current_need"] == "Air purifier"
        assert episode["products_advised"] == [{"sku": "SKU-1"}]
        assert episode["next_actions"] == ["Confirm room size"]
    finally:
        store.close()


def test_session_events_are_bounded_and_customer_scoped(tmp_path):
    store = _create_v1_store(tmp_path)
    try:
        with store.engine.begin() as connection:
            connection.execute(
                text("INSERT INTO conversation_sessions (session_id) VALUES ('SESSION-2')")
            )
            for number, customer_id, session_id in (
                (1, "CUST-1", "SESSION-1"),
                (2, "CUST-2", "SESSION-1"),
                (3, None, "SESSION-1"),
                (4, "CUST-1", "SESSION-2"),
            ):
                connection.execute(
                    text(
                        """
                        INSERT INTO turns
                            (turn_id, session_id, turn_number, customer_id,
                             created_at, trace_json)
                        VALUES
                            (:turn_id, :session_id, :turn_number, :customer_id,
                             :created_at, :trace)
                        """
                    ),
                    {
                        "turn_id": f"EV-{number}",
                        "session_id": session_id,
                        "turn_number": number,
                        "customer_id": customer_id,
                        "created_at": "2026-10-18T00:00:00",
                        "trace": json.dumps({"number": number, "customer_id": customer_id}),
                    },
                )

        rows = store.get_session_events(
            "SESSION-1", customer_id="CUST-1", limit=1
        )
        assert [(row["event_id"], row["customer_id"]) for row in rows] == [
            ("EV-3", None)
        ]
        assert all(row["session_id"] == "SESSION-1" for row in rows)
    finally:
        store.close()


def test_call_brief_revision_is_atomic_and_session_scoped(tmp_path):
    store = _create_v1_store(tmp_path)
    try:
        first_revision = store.save_call_brief(
            "SESSION-1", "CUST-1", {"current_need": "First"}
        )
        second_revision = store.save_call_brief(
            "SESSION-1", "CUST-1", {"current_need": "Updated"}
        )
        other_revision = store.save_call_brief(
            "SESSION-2", "CUST-2", {"current_need": "Other"}
        )
        assert (first_revision, second_revision, other_revision) == (1, 2, 1)

        with pytest.raises(RuntimeError, match="different customer"):
            store.save_call_brief(
                "SESSION-1", "CUST-2", {"current_need": "Must not overwrite"}
            )
        with store.engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT session_id, customer_id, call_brief_json
                    FROM conversation_sessions ORDER BY session_id
                    """
                )
            ).mappings().all()
        assert rows[0]["session_id"] == "SESSION-1"
        assert rows[0]["customer_id"] == "CUST-1"
        first_brief = json.loads(rows[0]["call_brief_json"])
        assert first_brief["call_brief_revision"] == 2
        assert first_brief["current_need"] == "Updated"
        assert rows[1]["session_id"] == "SESSION-2"
        assert rows[1]["customer_id"] == "CUST-2"
        assert json.loads(rows[1]["call_brief_json"])["call_brief_revision"] == 1
    finally:
        store.close()


def test_stream_sends_safe_call_brief_event_and_compatible_response(monkeypatch, tmp_path):
    from src.api.routers import sessions

    store = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'stream.sqlite3'}")
    store.ensure_session(session_id="SESSION-API", channel="web_chat")
    monkeypatch.setattr(sessions, "get_postgres_memory_store", lambda: store)

    internal_brief = {
        "memory_status": "loaded",
        "memory_sources": {"profile_facts": {"phone": {"session_id": "S-OLD"}}},
        "profile_facts": {"phone": "0901234567"},
        "customer_phone": "0901234567",
        "current_need": "Tiếp tục tư vấn",
        "recent_sessions": [
            {
                "date": "2026-10-10",
                "summary": "Đã trao đổi về sản phẩm.",
                "outcome": "pending",
            }
        ],
        "open_blockers": ["Xác nhận diện tích phòng"],
        "open_questions": [],
        "suggested_next_action": "Xác nhận diện tích phòng",
    }

    def invoke(**kwargs):
        kwargs["on_call_brief"](internal_brief)
        return {
            "messages": [AIMessage(content="Em tiếp tục hỗ trợ ạ.")],
            "session_id": kwargs["session_id"],
            "turn_id": kwargs["turn_id"],
            "call_brief": internal_brief,
        }

    monkeypatch.setattr(sessions, "invoke_customer_turn", invoke)
    try:
        response = TestClient(app).post(
            "/api/sessions/SESSION-API/turns",
            json={"turn_id": "T1", "message": "Tiếp tục tư vấn"},
            headers={"Accept": "text/event-stream"},
        )
    finally:
        store.close()

    assert response.status_code == 200
    events = [line[6:] for line in response.text.splitlines() if line.startswith("data: {")]
    payloads = [json.loads(item) for item in events]
    assert payloads[0]["type"] == "call_brief"
    assert payloads[0]["call_brief"]["has_history"] is True
    response_event = next(item for item in payloads if item.get("type") == "response")
    assert response_event["reply"] == "Em tiếp tục hỗ trợ ạ."
    tokens = "".join(item["delta"] for item in payloads if item.get("type") == "token")
    assert tokens == "Em tiếp tục hỗ trợ ạ."
    assert "profile_facts" not in response.text
    assert "0901234567" not in response.text
    assert payloads[-1] == {"type": "done"}
