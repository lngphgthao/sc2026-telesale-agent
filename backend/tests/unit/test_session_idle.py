"""Idle timeout: xóa phiên trống, finalize phiên có tin với outcome theo nội dung."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from src.services import session_idle
from tests.target_schema import new_sqlite_store


@pytest.fixture
def store(tmp_path):
    memory = new_sqlite_store(f"sqlite+pysqlite:///{tmp_path / 'idle.sqlite3'}")
    yield memory
    memory.close()


def _age_session(store, session_id: str, *, minutes: int) -> None:
    stamp = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    with store.engine.begin() as connection:
        connection.execute(
            text("UPDATE conversation_sessions SET started_at = :stamp WHERE session_id = :sid"),
            {"stamp": stamp, "sid": session_id},
        )


def test_idle_discards_empty_session(store, monkeypatch):
    monkeypatch.setenv("SESSION_IDLE_TIMEOUT_SECONDS", "300")
    session_id = store.create_session("web_chat", call_date="2026-10-15")
    _age_session(store, session_id, minutes=10)

    counts = session_idle.sweep_idle_sessions(store)

    assert counts["discarded"] == 1
    assert store.get_session(session_id) is None


def test_idle_finalizes_session_with_turns_as_khac(store, monkeypatch):
    monkeypatch.setenv("SESSION_IDLE_TIMEOUT_SECONDS", "300")
    monkeypatch.setattr(
        "src.memory.working.postgres_store.get_postgres_memory_store",
        lambda: store,
    )
    monkeypatch.setattr(
        "src.api.routers.graph_runner.get_postgres_memory_store",
        lambda: store,
    )
    monkeypatch.setattr(
        "src.graph.nodes.persistence_nodes.get_working_memory_store",
        lambda: store,
    )
    session_id = store.create_session("web_chat", call_date="2026-10-15")
    store.ensure_session(session_id=session_id, customer_id=None, channel="web_chat")
    store.append_turn(
        session_id=session_id,
        turn_id="T0000000000000000000001",
        customer_id=None,
        created_at=(datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(),
        payload={
            "messages": [
                {"type": "human", "data": {"content": "Cho em hỏi giá điều hòa"}},
                {"type": "ai", "data": {"content": "Dạ em gửi bảng giá ạ."}},
            ],
            "tool_calls": [],
            "tool_results": [],
        },
    )
    _age_session(store, session_id, minutes=10)
    with store.engine.begin() as connection:
        connection.execute(
            text("UPDATE turns SET created_at = :stamp WHERE session_id = :sid"),
            {
                "stamp": (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat(),
                "sid": session_id,
            },
        )

    counts = session_idle.sweep_idle_sessions(store)

    assert counts["finalized"] == 1
    session = store.get_session(session_id)
    assert session is not None
    assert session["status"] == "ended"
    episode = store.get_episode(session_id)
    assert episode is not None
    # Không order/callback/handoff → khac theo nội dung hiện có.
    assert episode.get("outcome") == "khac"


def test_idle_skips_fresh_session(store, monkeypatch):
    monkeypatch.setenv("SESSION_IDLE_TIMEOUT_SECONDS", "300")
    session_id = store.create_session("web_chat", call_date="2026-10-15")

    counts = session_idle.sweep_idle_sessions(store)

    assert counts == {"discarded": 0, "finalized": 0, "skipped": 0}
    assert store.get_session(session_id)["status"] == "active"


def test_discard_refuses_session_with_turns(store):
    session_id = store.create_session("web_chat", call_date="2026-10-15")
    store.append_turn(
        session_id=session_id,
        turn_id="T0000000000000000000002",
        customer_id=None,
        created_at=datetime.now(timezone.utc).isoformat(),
        payload={"messages": [{"type": "human", "data": {"content": "Hi"}}]},
    )
    with pytest.raises(RuntimeError):
        session_idle.discard_empty_session(store, session_id)
