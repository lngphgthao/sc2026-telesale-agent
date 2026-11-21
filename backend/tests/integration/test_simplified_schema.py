"""Target schema regression tests (SQLite, no live writes)."""
from sqlalchemy import text

from tests.target_schema import new_sqlite_store


def test_profile_upsert_keeps_current_value_and_versions_provenance(tmp_path):
    store = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'facts.sqlite3'}")
    try:
        with store.engine.begin() as connection:
            connection.execute(text(
                "INSERT INTO conversation_sessions (session_id, customer_id) "
                "VALUES ('S1', 'C001'), ('S2', 'C001')"
            ))
        for session_id in ("S1", "S2"):
            store.append_turn(
                session_id=session_id, turn_id=f"{session_id}-T1", customer_id="C001",
                created_at="2026-10-19T00:00:00+00:00", payload={"messages": []},
            )
        store.save_profile_facts(
            customer_id="C001", facts=[{"key": "size", "value": "M"}], session_id="S1",
            updated_at="2026-10-19T00:00:00+00:00",
            source_event_id=store.get_session_events("S1")[0]["event_id"],
        )
        store.save_profile_facts(
            customer_id="C001", facts=[{"key": "size", "value": "L"}], session_id="S2",
            updated_at="2026-10-19T01:00:00+00:00",
            source_event_id=store.get_session_events("S2")[0]["event_id"],
        )
        assert store.get_profile_facts("C001") == {"size": "L"}
        provenance = store.get_profile_facts_with_provenance("C001")
        assert provenance["size"]["source_session_id"] == "S2"
        with store.engine.connect() as connection:
            versions = connection.execute(text(
                "SELECT value FROM profile_fact_versions ORDER BY recorded_at"
            )).scalars().all()
        assert versions == ['"M"', '"L"']
    finally:
        store.close()
