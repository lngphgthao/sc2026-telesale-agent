"""Microbench nhanh cho session_stats aggregate (local only)."""

from __future__ import annotations

from time import perf_counter

from sqlalchemy import text

from src.services import read_repository
from tests.target_schema import new_sqlite_store


def main() -> None:
    store = new_sqlite_store("sqlite+pysqlite:///:memory:")
    try:
        with store.engine.begin() as connection:
            connection.execute(
                text("INSERT INTO customers (customer_id, name) VALUES ('C001', 'A')")
            )
        for index in range(1, 201):
            store.ensure_session(
                session_id=f"S{index:06d}",
                customer_id="C001",
                channel="web_chat",
            )
        with store.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE conversation_sessions SET
                        call_date = '2026-10-15',
                        status = CASE WHEN session_id < 'S000100' THEN 'ended' ELSE 'active' END,
                        outcome = CASE
                            WHEN session_id < 'S000050' THEN 'chot_don'
                            WHEN session_id < 'S000100' THEN 'chuyen_may'
                            ELSE NULL
                        END
                    """
                )
            )
        started = perf_counter()
        stats = read_repository.session_stats(store.engine, call_date="2026-10-15")
        elapsed_ms = (perf_counter() - started) * 1000
        print(
            "active={active} ended={ended} handoff={handoff} elapsed_ms={elapsed:.1f}".format(
                active=stats["active"],
                ended=stats["ended"],
                handoff=stats["handoff"],
                elapsed=elapsed_ms,
            )
        )
    finally:
        store.close()


if __name__ == "__main__":
    main()
