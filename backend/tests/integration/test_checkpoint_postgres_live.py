"""Kiểm tra checkpoint thật bằng dữ liệu giả và dọn đúng thread của ca thử."""

from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import TypedDict
from uuid import uuid4

import psycopg
import pytest
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

from src.eval.checkpoint_pool import ScopedConnectionPool
from src.eval.environment import data_schema, evaluation_storage
from src.graph.builder import _CHECKPOINTER_POOL_KWARGS
from src.memory.working.postgres_store import checkpointer_database_url

pytestmark = pytest.mark.skipif(
    os.getenv("SC2026_VERIFY_CHECKPOINTS") != "true",
    reason="Cần bật kiểm tra checkpoint PostgreSQL live một cách tường minh",
)


class ProbeState(TypedDict):
    count: int
    payload: dict[str, list[str]]


def _build_probe(saver: PostgresSaver) -> CompiledStateGraph:
    """Graph nhỏ kiểm tra lưu/resume, không dùng làm benchmark hệ thống."""
    def pause(state: ProbeState) -> dict[str, int]:
        interrupt("checkpoint-verification")
        return {"count": state["count"] + 1}

    workflow = StateGraph(ProbeState)
    workflow.add_node("pause", pause)
    workflow.add_edge(START, "pause")
    workflow.add_edge("pause", END)
    return workflow.compile(checkpointer=saver)


@pytest.mark.parametrize("evaluate", [False, True])
def test_resume_after_reopening_pool(evaluate: bool) -> None:
    thread_id = "checkpoint-verification-" + uuid4().hex
    config = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    expected = {"count": 1, "payload": {"items": ["dữ liệu giả", "M"]}}
    with evaluation_storage() if evaluate else nullcontext():
        try:
            with ScopedConnectionPool(
                checkpointer_database_url(), min_size=1, max_size=1,
                kwargs=_CHECKPOINTER_POOL_KWARGS,
            ) as pool:
                graph = _build_probe(PostgresSaver(pool))
                graph.invoke(expected, config)
                assert graph.get_state(config).values == expected

            with ScopedConnectionPool(
                checkpointer_database_url(), min_size=1, max_size=1,
                kwargs=_CHECKPOINTER_POOL_KWARGS,
            ) as pool:
                saver = PostgresSaver(pool)
                graph = _build_probe(saver)
                assert graph.get_state(config).values == expected
                time.sleep(2)
                result = graph.invoke(Command(resume=True), config)
                assert result == {**expected, "count": 2}
                saved = saver.get_tuple(config)
                restored_payload = saved.checkpoint["channel_values"]["payload"]
                assert restored_payload == expected["payload"]
        finally:
            # Dọn cả trường hợp pool đầu tiên lỗi sau khi đã commit checkpoint.
            with ScopedConnectionPool(
                checkpointer_database_url(), min_size=1, max_size=1,
                kwargs=_CHECKPOINTER_POOL_KWARGS,
            ) as pool:
                PostgresSaver(pool).delete_thread(thread_id)


def test_checkout_after_sql_error_uses_correct_schema() -> None:
    with ScopedConnectionPool(
        checkpointer_database_url(), min_size=1, max_size=1,
        kwargs=_CHECKPOINTER_POOL_KWARGS,
    ) as pool:
        with evaluation_storage():
            with pytest.raises(psycopg.errors.DivisionByZero):
                with pool.connection() as connection:
                    schema = connection.execute(
                        "SELECT current_schema()"
                    ).fetchone()[0]
                    assert schema == data_schema()
                    connection.execute("SELECT 1 / 0")
        with pool.connection() as connection:
            schema = connection.execute("SELECT current_schema()").fetchone()[0]
            assert schema == "public"


def test_checkpoint_survives_python_process_restart() -> None:
    thread_id = "checkpoint-process-verification-" + uuid4().hex
    script = """
import sys
sys.path.insert(0, sys.argv[1])
from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.postgres import PostgresSaver
from src.eval.checkpoint_pool import ScopedConnectionPool
from src.eval.environment import evaluation_storage
from src.graph.builder import _CHECKPOINTER_POOL_KWARGS
from src.memory.working.postgres_store import checkpointer_database_url
config = {'configurable': {'thread_id': sys.argv[2], 'checkpoint_ns': ''}}
with evaluation_storage(), ScopedConnectionPool(
    checkpointer_database_url(), min_size=1, max_size=1,
    kwargs=_CHECKPOINTER_POOL_KWARGS,
) as pool:
    saver = PostgresSaver(pool)
    if sys.argv[3] == 'write':
        checkpoint = empty_checkpoint()
        checkpoint['channel_values'] = {'payload': {'items': ['fake-data']}}
        checkpoint['channel_versions'] = {'payload': '1'}
        saver.put(config, checkpoint, {'source': 'input', 'step': 0},
                  checkpoint['channel_versions'])
    else:
        saved = saver.get_tuple(config)
        assert saved.checkpoint['channel_values']['payload'] == {
            'items': ['fake-data']}
"""
    backend = str(Path(__file__).resolve().parents[2])
    try:
        for phase in ("write", "read"):
            subprocess.run(
                [sys.executable, "-c", script, backend, thread_id, phase],
                check=True, capture_output=True, timeout=120,
            )
    finally:
        with evaluation_storage(), ScopedConnectionPool(
            checkpointer_database_url(), min_size=1, max_size=1,
            kwargs=_CHECKPOINTER_POOL_KWARGS,
        ) as pool:
            PostgresSaver(pool).delete_thread(thread_id)
