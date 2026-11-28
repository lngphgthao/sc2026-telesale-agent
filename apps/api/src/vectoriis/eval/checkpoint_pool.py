"""Select checkpoint storage on checkout, including background graph tasks."""
from contextlib import contextmanager, asynccontextmanager

from psycopg_pool import ConnectionPool, AsyncConnectionPool

from vectoriis.eval.environment import storage_schema, supports_session_schema_cache
import time
from vectoriis.modules.memory.database_metrics import record


class ScopedConnectionPool(ConnectionPool):
    @contextmanager
    def connection(self, timeout=None):
        schema = storage_schema()
        started = time.perf_counter()
        with super().connection(timeout=timeout) as connection:
            record("checkpoint_pool_acquire_ms", (time.perf_counter() - started) * 1000)
            record("checkpoint_checkout_count", count=1)
            cached = supports_session_schema_cache(getattr(self, "conninfo", ""))
            if not cached or getattr(connection, "_sc2026_schema", None) != schema:
                selected = time.perf_counter()
                connection.execute(f'SET search_path TO "{schema}", pg_catalog')
                record("checkpoint_schema_select_ms", (time.perf_counter() - selected) * 1000)
                connection._sc2026_schema = schema
            try:
                yield connection
            finally:
                if not cached and not connection.closed:
                    connection.execute('SET search_path TO public, pg_catalog')


class ScopedAsyncConnectionPool(AsyncConnectionPool):
    @asynccontextmanager
    async def connection(self, timeout=None):
        schema = storage_schema()
        started = time.perf_counter()
        async with super().connection(timeout=timeout) as connection:
            record("checkpoint_pool_acquire_ms", (time.perf_counter() - started) * 1000)
            record("checkpoint_checkout_count", count=1)
            cached = supports_session_schema_cache(getattr(self, "conninfo", ""))
            if not cached or getattr(connection, "_sc2026_schema", None) != schema:
                selected = time.perf_counter()
                await connection.execute(f'SET search_path TO "{schema}", pg_catalog')
                record("checkpoint_schema_select_ms", (time.perf_counter() - selected) * 1000)
                connection._sc2026_schema = schema
            try:
                yield connection
            finally:
                if not cached and not connection.closed:
                    await connection.execute('SET search_path TO public, pg_catalog')
