"""Chat and evaluation share a process without sharing mutable storage."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

from sqlalchemy import event

from src.eval.context import EvaluationScope, scope
from src.eval import environment


def test_transaction_schema_is_selected_per_request_and_reset():
    engine = Mock()
    engine.dialect.name = "postgresql"
    callbacks = []
    original = event.listens_for
    event.listens_for = lambda *_args: lambda callback: callbacks.append(callback)
    try:
        environment.scope_engine(engine)
    finally:
        event.listens_for = original
    connection = Mock()
    callbacks[0](connection)
    assert '"public"' in connection.exec_driver_sql.call_args.args[0]
    with environment.evaluation_storage():
        callbacks[0](connection)
        assert '"sc2026_eval_data"' in connection.exec_driver_sql.call_args.args[0]
    callbacks[0](connection)
    assert '"public"' in connection.exec_driver_sql.call_args.args[0]


def test_concurrent_eval_and_chat_contexts_do_not_leak():
    barrier = Barrier(2)
    def evaluate():
        token = scope.set(EvaluationScope("ctx", "full", ("C051",), "S000051", "2026-10-15"))
        try:
            barrier.wait()
            return environment.storage_schema()
        finally:
            scope.reset(token)
    def chat():
        barrier.wait()
        return environment.storage_schema()
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(evaluate)
        second = pool.submit(chat)
        assert first.result() == "sc2026_eval_data"
        assert second.result() == "public"


def test_session_schema_cache_is_only_for_known_session_connections():
    assert environment.supports_session_schema_cache("postgresql://user:secret@aws-0-x.pooler.supabase.com:5432/postgres")
    assert not environment.supports_session_schema_cache("postgresql://user:secret@aws-0-x.pooler.supabase.com:6543/postgres")
    assert not environment.supports_session_schema_cache("postgresql://user:secret@unknown.local:5432/postgres")


def test_cached_checkout_switches_schema_before_reusing_connection(monkeypatch):
    engine = Mock()
    engine.dialect.name = "postgresql"
    engine.url = "postgresql://user:secret@aws-0-x.pooler.supabase.com:5432/postgres"
    callbacks = []
    monkeypatch.setattr(event, "listens_for", lambda *_args: lambda callback: callbacks.append(callback))
    environment.scope_engine(engine)
    connection = Mock(autocommit=False)
    record = Mock(info={})
    checkout = callbacks[0]
    with environment.evaluation_storage():
        checkout(connection, record, None)
        checkout(connection, record, None)
        assert connection.cursor.return_value.execute.call_count == 1
        assert record.info["sc2026_schema"] == "sc2026_eval_data"
    checkout(connection, record, None)
    assert record.info["sc2026_schema"] == "public"
    assert '"public"' in connection.cursor.return_value.execute.call_args.args[0]
    assert connection.autocommit is False


def test_local_settings_cannot_override_database_credentials(monkeypatch):
    monkeypatch.setenv("SUPABASE_DATABASE_URL", "postgresql://original")
    monkeypatch.delenv("SC2026_EVAL_TOKEN", raising=False)
    monkeypatch.setattr(environment, "dotenv_values", lambda _: {
        "SUPABASE_DATABASE_URL": "postgresql://other", "SC2026_EVAL_TOKEN": "test-token"})
    monkeypatch.setenv("SC2026_EVAL_ENABLED", "false")
    environment.load_local_settings()
    assert environment.os.environ["SUPABASE_DATABASE_URL"] == "postgresql://original"
    assert environment.os.environ["SC2026_EVAL_TOKEN"] == "test-token"
    assert not environment.enabled()


def test_checkpoint_checkout_restores_public_after_error(monkeypatch):
    from contextlib import contextmanager
    from src.eval.checkpoint_pool import ScopedConnectionPool, ConnectionPool
    connection = Mock(closed=False)
    @contextmanager
    def checkout(self, timeout=None):
        yield connection
    monkeypatch.setattr(ConnectionPool, "connection", checkout)
    pool = object.__new__(ScopedConnectionPool)
    import pytest
    with environment.evaluation_storage():
        with pytest.raises(RuntimeError, match="test failure"):
            with pool.connection():
                assert '"sc2026_eval_data"' in connection.execute.call_args.args[0]
                raise RuntimeError("test failure")
    assert connection.execute.call_args.args[0] == 'SET search_path TO public, pg_catalog'
