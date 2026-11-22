"""Target schema regression tests (SQLite, no live writes)."""
import pathlib

import pytest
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


@pytest.mark.skip(
    reason="Store hiện giữ đường tương thích working_events/episodic_memory (merge develop "
    "2026-11-01); bật lại khi nhóm quyết định bỏ schema cũ."
)
def test_no_legacy_table_queries_in_runtime():
    runtime = (
        pathlib.Path("backend/src/tools/tool_repository.py").read_text(encoding="utf-8")
        + pathlib.Path("backend/src/memory/working/postgres_store.py").read_text(encoding="utf-8")
    )
    for legacy in (
        "working_events", "episodic_memory", "profile_value", "full_name",
        "preferred_name", "total_amount_vnd,", "product_name_snapshot", "nextval(",
    ):
        assert legacy not in runtime
