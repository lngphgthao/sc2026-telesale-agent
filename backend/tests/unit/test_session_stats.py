"""session_stats aggregate: không cần tải toàn bộ turns để đếm KPI."""

from __future__ import annotations

from sqlalchemy import text

from src.services import read_repository
from tests.target_schema import new_sqlite_store


def test_session_stats_aggregates_without_loading_all_turn_bodies(tmp_path):
    store = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'stats.sqlite3'}")
    try:
        with store.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO customers (customer_id, name, phone) "
                    "VALUES ('C001', 'Lan', '0912345678')"
                )
            )
        store.ensure_session(session_id="S000001", customer_id="C001", channel="hotline")
        store.ensure_session(session_id="S000002", customer_id="C001", channel="zalo_oa")
        store.ensure_session(session_id="S000003", customer_id="C001", channel="hotline")
        with store.engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE conversation_sessions SET call_date = '2026-10-15', "
                    "started_at = CASE session_id "
                    "WHEN 'S000001' THEN '2026-10-15T09:00:00' "
                    "WHEN 'S000002' THEN '2026-10-15T10:00:00' "
                    "ELSE '2026-10-15T11:00:00' END"
                )
            )
            connection.execute(
                text(
                    "UPDATE conversation_sessions SET status = 'ended', outcome = 'chot_don', "
                    "ended_at = '2026-10-15T11:30:00' WHERE session_id = 'S000003'"
                )
            )
            connection.execute(
                text(
                    "UPDATE conversation_sessions SET status = 'ended', outcome = 'chuyen_may', "
                    "ended_at = '2026-10-15T10:30:00' WHERE session_id = 'S000002'"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO turns (turn_id, session_id, turn_number, total_latency_ms, ttft_ms, created_at) "
                    "VALUES ('S000003-T001', 'S000003', 1, 1200, 400, '2026-10-15T11:05:00')"
                )
            )

        stats = read_repository.session_stats(store.engine, call_date="2026-10-15")

        assert stats["active"] == 1
        assert stats["ended"] == 2
        assert stats["handoff"] == 1
        assert stats["by_outcome"]["chot_don"] == 1
        assert stats["by_outcome"]["chuyen_may"] == 1
        assert stats["calls_to_close"] == {"customers": 1, "average": 3.0}
        assert stats["latency"]["samples"] == 1
        assert stats["latency"]["p50_ms"] == 1200
        assert stats["latency"]["ttft_p50_ms"] == 400
    finally:
        store.close()
