"""Opt-in verification against the configured Supabase, without public writes."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.skipif(os.getenv("SC2026_VERIFY_SHARED_STORAGE") != "true",
                                reason="Requires explicit live Supabase verification")


def test_live_shared_database_sql_and_checkpoints():
    from src.eval.environment import evaluation_storage, load_local_settings, verify_database
    from src.eval.checkpoint_pool import ScopedConnectionPool
    from src.memory.working.postgres_store import get_postgres_memory_store, checkpointer_database_url
    from src.graph.builder import _CHECKPOINTER_POOL_KWARGS
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.checkpoint.base import empty_checkpoint

    load_local_settings()
    engine = get_postgres_memory_store().engine
    verify_database(engine)

    def read_schema(evaluate):
        if evaluate:
            with evaluation_storage():
                with engine.connect() as connection:
                    return connection.execute(text("SELECT current_database(), current_schema()")).one()
        with engine.connect() as connection:
            return connection.execute(text("SELECT current_database(), current_schema()")).one()

    with ThreadPoolExecutor(2) as executor:
        normal_future = executor.submit(read_schema, False)
        eval_future = executor.submit(read_schema, True)
        normal, evaluated = normal_future.result(), eval_future.result()
    assert normal[0] == evaluated[0]
    assert normal[1] == "public" and evaluated[1] == "sc2026_eval_data"
    assert read_schema(False)[1] == "public"

    thread_id = "shared-storage-verification-" + uuid4().hex
    config = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    with ScopedConnectionPool(checkpointer_database_url(), min_size=1, max_size=2,
                              kwargs=_CHECKPOINTER_POOL_KWARGS) as pool:
        saver = PostgresSaver(pool)
        with evaluation_storage():
            saver.setup()
            saver.put(config, empty_checkpoint(), {"source": "input", "step": 0, "parents": {}}, {})

        def read_checkpoint(evaluate):
            if evaluate:
                with evaluation_storage():
                    return saver.get_tuple(config) is not None
            return saver.get_tuple(config) is not None

        with ThreadPoolExecutor(2) as executor:
            eval_future = executor.submit(read_checkpoint, True)
            normal_future = executor.submit(read_checkpoint, False)
            assert eval_future.result() is True
            assert normal_future.result() is False
        assert read_checkpoint(False) is False

    result = {"same_database": True, "chat_schema": normal[1], "eval_schema": evaluated[1],
              "concurrent_sql_isolation": True, "checkpoint_isolation": True,
              "public_checkpoint_for_probe": False, "public_writes": False, "probe_thread_id": thread_id}
    path = Path(__file__).resolve().parents[3] / "eval/runs/shared-backend-verification.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")


@pytest.mark.skipif(not os.getenv("SC2026_VERIFY_MEMORY_SESSION"), reason="Requires a real completed eval session")
def test_committed_memory_gates_on_real_supabase():
    import time
    from src.eval.context import EvaluationScope, scope
    from src.eval.environment import evaluation_storage, load_local_settings
    from src.graph.runtime import TurnRuntime, current_turn
    from src.memory.working.postgres_store import get_postgres_memory_store
    load_local_settings()
    source = os.environ["SC2026_VERIFY_MEMORY_SESSION"]
    with evaluation_storage():
        store = get_postgres_memory_store()
        with store.engine.connect() as connection:
            customer = connection.execute(text("SELECT customer_id FROM conversation_sessions WHERE session_id=:id AND status='ended'"), {"id": source}).scalar_one()
        session = store.create_session("hotline")
        store.ensure_session(session_id=session, customer_id=customer, channel="hotline")
        observed = {}
        for config in ("full", "baseline_no_memory"):
            token = scope.set(EvaluationScope("memory-verification", config, (customer,), session, "2026-10-20"))
            runtime_token = current_turn.set(TurnRuntime(session, "", "2026-10-20", "", time.perf_counter_ns()))
            try:
                facts = store.get_profile_facts_with_provenance(customer)
                episodes = store.get_recent_episodes(customer, limit=5)
                observed[config] = {"profile_keys": sorted(facts), "episode_sessions": [entry["session_id"] for entry in episodes]}
            finally:
                current_turn.reset(runtime_token)
                scope.reset(token)
        assert source in observed["full"]["episode_sessions"]
        assert observed["full"]["profile_keys"]
        assert observed["baseline_no_memory"] == {"profile_keys": [], "episode_sessions": []}
        path = Path(__file__).resolve().parents[3] / "eval/runs/committed-memory-verification.json"
        path.write_text(json.dumps({"source_session": source, "new_session": session, "same_customer": True,
                                    "verification_level": "live_storage_reads_not_llm_benchmark", **observed}, indent=2), encoding="utf-8")
