"""Profile fact decision, slot, commit, and the next call's reload."""

from langchain_core.messages import HumanMessage
from sqlalchemy import create_engine, text

from src.graph.builder import route_after_output_guardrail
from src.graph.nodes.persistence_nodes import _episode_from_events, _successful_profile_updates
from src.graph.nodes.planner import PLANNER_SYSTEM_PROMPT
from src.graph.runtime import current_turn
from src.graph.tool_execution import slots_from_memory_writes
from src.memory.mem0_outbox import enqueue_fact_versions, merge_mem0_profile, process_memory_outbox


def test_planner_separates_durable_profile_facts_from_a_new_quote():
    assert "Durable facts are room_area_m2" in PLANNER_SYSTEM_PROMPT
    assert "Use layer\nprofile when the customer confirmed" in PLANNER_SYSTEM_PROMPT
    assert "Use layer working when the choice is not" in PLANNER_SYSTEM_PROMPT
    assert "Do not write stock, promotions, the current selling price" in PLANNER_SYSTEM_PROMPT
    assert "stored value" in PLANNER_SYSTEM_PROMPT
    assert "pricing.get_quote" in PLANNER_SYSTEM_PROMPT


def test_memory_write_accepts_evidence_from_an_earlier_sentence():
    from src.tools.tool_repository import memory_write

    runtime = runtime_for("ngân sách năm triệu")
    runtime.state = {
        "customer_id": "C1",
        "messages": [HumanMessage(content="phòng ba mươi lăm mét")],
        "current_call_context": {"original_text": "ngân sách năm triệu"},
    }
    token = current_turn.set(runtime)
    try:
        result = memory_write.invoke({
            "key": "room_area_m2",
            "value": 35,
            "evidence": "ba mươi lăm mét",
            "layer": "profile",
        })
    finally:
        current_turn.reset(token)
    assert result["status"] == "queued_for_session_commit"
    assert result["value"] == 35


def test_accepted_memory_write_lands_in_slots_and_not_in_the_brief():
    context = {"slots": {}}
    slots = slots_from_memory_writes(
        context,
        [
            {"name": "memory.write", "args": {"key": "room_area_m2", "value": 25}},
            {"name": "memory.write", "args": {"key": "note", "value": "tạm"}},
        ],
        [
            {"status": "queued_for_session_commit", "key": "room_area_m2", "value": 25},
            {"status": "rejected", "error": "memory_rejects_small_talk", "key": "note"},
        ],
        "T1",
    )
    assert slots["room_area_m2"]["value"] == 25
    assert slots["room_area_m2"]["status"] == "active"
    assert "note" not in slots
    assert "call_brief" not in context


def test_commit_keeps_area_budget_and_children_the_model_did_not_write():
    events = [{
        "event_id": "EVT000009",
        "session_id": "S1",
        "payload": {
            "created_at": "2026-10-15T00:00:00+00:00",
            "current_call_context": {"call_date": "2026-10-15", "slots": {}},
            "messages": [
                {"type": "human", "data": {"content": "Nhà chị có bé nhỏ, ngân sách tầm 5.000.000 đồng thôi em. Phòng ngủ khoảng 25 mét vuông."}},
                {"type": "human", "data": {"content": "phòng anh ba mươi lăm mét vuông. ngân sách anh tầm năm triệu rưỡi thôi"}},
            ],
            "tool_calls": [],
            "tool_results": [],
        },
    }]
    written = {item["key"]: item["value"] for item in _successful_profile_updates(events)}
    assert written["room_area_m2"] == 35
    assert written["budget_vnd"] == 5_500_000
    assert written["has_children"] is True


def test_session_commit_promotes_a_durable_working_fact_only():
    events = [{
        "event_id": "EVT000001",
        "session_id": "S1",
        "payload": {
            "created_at": "2026-10-15T00:00:00+00:00",
            "current_call_context": {"call_date": "2026-10-15", "slots": {}},
            "tool_calls": [
                {"id": "area", "args": {"key": "room_area_m2", "value": 25, "layer": "working"}},
                {"id": "note", "args": {"key": "note", "value": "sẽ xem lại", "layer": "working"}},
            ],
            "tool_results": [
                {"name": "memory.write", "tool_call_id": "area", "result": {"status": "accepted", "layer": "working"}},
                {"name": "memory.write", "tool_call_id": "note", "result": {"status": "accepted", "layer": "working"}},
            ],
        },
    }]
    written = {item["key"]: item["value"] for item in _successful_profile_updates(events)}
    assert written["room_area_m2"] == 25
    assert "note" not in written


def test_episode_blocker_comes_from_memory_write():
    events = [{
        "event_id": "EVT000002",
        "session_id": "S1",
        "payload": {
            "messages": [],
            "tool_calls": [{"id": "block", "args": {"key": "blocker", "value": "hỏi ông xã", "layer": "profile"}}],
            "tool_results": [{
                "name": "memory.write",
                "tool_call_id": "block",
                "result": {"status": "queued_for_session_commit", "layer": "profile"},
            }],
        },
    }]
    episode = _episode_from_events(events, {"call_brief": {"open_blockers": ["brief cũ"]}})
    assert episode["open_blockers"] == ["hỏi ông xã"]
    assert "call_brief_snapshot" not in episode


def test_carryover_reads_competitor_price_and_objection():
    from src.graph.nodes.input_nodes import _carryover_facts

    facts = _carryover_facts(
        [{"sku": "SKU-AP-X", "variant_sku": "SKU-AP-X-DEN"}],
        [],
        {"competitor_price_vnd": 4_590_000, "objection": "đắt hơn chỗ khác"},
    )
    assert facts["competitor_price_vnd"] == 4_590_000
    assert facts["objection"] == "đắt hơn chỗ khác"
    assert facts["variant_sku"] == "SKU-AP-X-DEN"


def test_same_call_does_not_rewrite_the_loaded_brief(monkeypatch):
    from src.graph.nodes import input_nodes

    class Store:
        def get_session_events(self, *args, **kwargs):
            return []

    monkeypatch.setattr(input_nodes, "get_postgres_memory_store", lambda: Store())
    loaded = {
        "customer_id": "C1",
        "customer_phone": "0900000001",
        "session_id": "S1",
        "is_returning": True,
        "n_previous_sessions": 1,
        "last_session": None,
        "products_advised": [],
        "open_blockers": [],
        "must_not_ask": [],
        "suggested_opening": "Chào chị",
        "generated_at": "2026-10-15T00:00:00+00:00",
        "latency_ms": 1,
        "memory_status": "loaded",
        "current_need": "máy lọc phòng cũ",
    }
    result = input_nodes.build_call_brief_node({
        "customer_id": "C1",
        "session_id": "S1",
        "needs_identity": False,
        "customer_info": {"phone": "0900000001", "_input_text": "hôm nay hỏi giá mới"},
        "call_brief": loaded,
        "facts_available_for_trace": {"room_area_m2": 25},
        "messages": [],
        "current_call_context": {"slots": {}},
    })
    assert result["call_brief"]["current_need"] == "máy lọc phòng cũ"
    assert result["facts_available_for_trace"] == {"room_area_m2": 25}


def test_mem0_merge_keeps_postgres_price_and_ignores_orders(monkeypatch):
    class Client:
        def search(self, query, user_id=None):
            assert user_id == "C1"
            return [
                {"metadata": {"key": "price_quoted_vnd", "value": 100}},
                {"metadata": {"key": "order", "value": "OD1"}},
                {"metadata": {"key": "objection", "value": "đắt hơn"}},
                {"metadata": {"key": "budget_vnd", "value": "năm triệu"}},
            ]

    monkeypatch.setattr("src.memory.mem0_outbox._mem0_client", lambda: Client())
    merged = merge_mem0_profile("C1", {"price_quoted_vnd": 4_890_000})
    assert merged["price_quoted_vnd"] == 4_890_000
    assert merged["objection"] == "đắt hơn"
    assert "order" not in merged
    assert "budget_vnd" not in merged

    class Down:
        def search(self, *args, **kwargs):
            raise RuntimeError("mem0 down")

    monkeypatch.setattr("src.memory.mem0_outbox._mem0_client", lambda: Down())
    assert merge_mem0_profile("C1", {"price_quoted_vnd": 4_890_000}) == {"price_quoted_vnd": 4_890_000}


def test_outbox_upsert_uses_customer_id_after_postgres(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE memory_outbox (outbox_id TEXT PRIMARY KEY, fact_version_id TEXT, "
            "operation TEXT, status TEXT, attempts INTEGER, mem0_memory_id TEXT, "
            "created_at TEXT DEFAULT CURRENT_TIMESTAMP, processed_at TEXT)"
        ))
        connection.execute(text(
            "CREATE TABLE profile_facts (fact_id TEXT PRIMARY KEY, customer_id TEXT, profile_key TEXT, current_value TEXT)"
        ))
        connection.execute(text(
            "CREATE TABLE profile_fact_versions (version_id TEXT PRIMARY KEY, fact_id TEXT, value TEXT)"
        ))
        connection.execute(text(
            "INSERT INTO profile_facts VALUES ('PF000001', 'C1', 'room_area_m2', '25')"
        ))
        connection.execute(text(
            "INSERT INTO profile_fact_versions VALUES ('PF000001-V001', 'PF000001', '25')"
        ))

    class Store:
        def _optional_columns(self, name):
            with engine.connect() as connection:
                return {row[1] for row in connection.execute(text(f"PRAGMA table_info({name})"))}

    store = Store()
    store.engine = engine
    enqueue_fact_versions(store, ["PF000001-V001"])

    class Client:
        def add(self, content, user_id=None, metadata=None):
            assert user_id == "C1"
            assert metadata["key"] == "room_area_m2"
            return {"id": "mem_1"}

    assert process_memory_outbox(store, client=Client()) == 1
    with engine.connect() as connection:
        row = connection.execute(text("SELECT status, mem0_memory_id FROM memory_outbox")).mappings().one()
    assert row["status"] == "done"
    assert row["mem0_memory_id"] == "mem_1"


def test_valid_reply_does_not_refresh_the_brief():
    assert route_after_output_guardrail({"output_valid": True}) == "finalize_reply"


def runtime_for(text=""):
    from src.graph.runtime import TurnRuntime
    import time
    return TurnRuntime(
        session_id="S1",
        turn_id="S1-T001",
        call_date="2026-10-15",
        customer_text=text,
        started_ns=time.perf_counter_ns(),
    )
