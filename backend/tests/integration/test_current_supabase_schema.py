"""Runtime compatibility checks for the current Supabase target schema."""

from sqlalchemy import text

from src.memory.working.postgres_store import PostgresMemoryStore


def test_runtime_store_uses_current_supabase_table_shapes():
    store = PostgresMemoryStore("sqlite://")
    engine = store.engine
    schema = (
        "CREATE TABLE customers(customer_id TEXT PRIMARY KEY, name TEXT)",
        "CREATE TABLE conversation_sessions(session_id TEXT PRIMARY KEY, customer_id TEXT, channel TEXT, call_date TEXT, call_brief_json TEXT, started_at TEXT, ended_at TEXT, status TEXT, outcome TEXT)",
        "CREATE TABLE turns(turn_id TEXT PRIMARY KEY, session_id TEXT, turn_number INTEGER, customer_id TEXT, client_retry_key TEXT, input_masked TEXT, normalized_input_masked TEXT, assistant_output_masked TEXT, trace_json TEXT, ttft_ms INTEGER, total_latency_ms INTEGER, created_at TEXT, UNIQUE(session_id, turn_number))",
        "CREATE TABLE profile_facts(fact_id TEXT PRIMARY KEY, customer_id TEXT, profile_key TEXT, current_value TEXT, status TEXT, updated_at TEXT, UNIQUE(customer_id, profile_key))",
        "CREATE TABLE profile_fact_versions(version_id TEXT PRIMARY KEY, fact_id TEXT, source_turn_id TEXT, value TEXT, source_kind TEXT, accepted BOOLEAN, recorded_at TEXT)",
        "CREATE TABLE episodes(episode_id TEXT PRIMARY KEY, session_id TEXT UNIQUE, customer_id TEXT, summary_masked TEXT, useful_context TEXT, generated_at TEXT)",
    )
    try:
        with engine.begin() as connection:
            for statement in schema:
                connection.execute(text(statement))
            connection.execute(text("INSERT INTO customers VALUES ('C001', 'Test')"))

        session_id = store.create_session()
        store.ensure_session(session_id=session_id, customer_id="C001")
        turn_id = store.allocate_turn_id(session_id)
        turn_number = store.append_turn(
            session_id=session_id,
            turn_id=turn_id,
            customer_id="C001",
            created_at="2026-10-29T00:00:00+00:00",
            payload={
                "messages": [
                    {"type": "human", "content": "hello"},
                    {"type": "ai", "content": "world"},
                ],
                "status": {},
            },
        )
        assert turn_number == 1
        assert store.get_session_events(session_id)[0]["payload"]["messages"]

        store.update_turn_latency(turn_id, ttft_ms=12, total_latency_ms=34)
        store.save_call_brief(session_id, "C001", {"current_need": "test"})
        store.save_episode(
            session_id=session_id,
            customer_id="C001",
            ended_at="2026-10-29T00:00:01+00:00",
            payload={"summary": "done", "event_ids": [turn_id], "outcome": "khac"},
        )
        assert store.get_episode(session_id)["event_ids"] == [turn_id]

        store.save_profile_facts(
            "C001",
            [{"key": "size", "value": "M", "source_event_id": turn_id}],
            session_id,
            "2026-10-29T00:00:02+00:00",
        )
        with engine.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM profile_facts")).scalar_one() == 1
        assert store.get_profile_facts("C001")["size"] == "M"
        provenance = store.get_profile_facts_with_provenance("C001")["size"]
        assert provenance["source_event_id"] == turn_id
        assert store.get_profile_fact_history("C001", "size")[0]["accepted"] is True
        with engine.connect() as connection:
            turn = connection.execute(
                text("SELECT input_masked, assistant_output_masked, ttft_ms, total_latency_ms "
                     "FROM turns WHERE turn_id=:id"),
                {"id": turn_id},
            ).one()
        assert tuple(turn) == ("hello", "world", 12, 34)
    finally:
        store.close()
