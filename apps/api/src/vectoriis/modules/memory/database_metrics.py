"""Request-local database timings; SQL parameters and raw statements stay private."""
from contextvars import ContextVar
import hashlib
import time

from sqlalchemy import event
from sqlalchemy.pool import QueuePool

from vectoriis.agent.timing import current_timing, timing_span

_connection_time = ContextVar("physical_connection_ms", default=0.)


def record(key, milliseconds=0., count=0):
    collector = current_timing.get()
    if collector:
        collector.record_database(key, milliseconds + count)
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    if runtime:
        with runtime.lock:
            runtime.database_metrics[key] = round(runtime.database_metrics.get(key, 0.) + milliseconds + count, 3)


class TimedQueuePool(QueuePool):
    def _do_get(self):
        started, before = time.perf_counter(), _connection_time.get()
        try:
            return super()._do_get()
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            record("pool_acquire_ms", elapsed)
            record("pool_wait_ms", max(0., elapsed - (_connection_time.get() - before)))

    def connect(self):
        started = time.perf_counter()
        try:
            return super().connect()
        finally:
            record("checkout_ms", (time.perf_counter() - started) * 1000)
            record("checkout_count", count=1)


def instrument_engine(engine):
    if getattr(engine, "_sc2026_metrics", False):
        return
    engine._sc2026_metrics = True

    @event.listens_for(engine, "do_connect", retval=True)
    def connect(dialect, connection_record, args, kwargs):
        started = time.perf_counter()
        try:
            return dialect.connect(*args, **kwargs)
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            _connection_time.set(_connection_time.get() + elapsed)
            record("connect_ms", elapsed)
            record("connect_count", count=1)

    @event.listens_for(engine, "before_cursor_execute")
    def before(connection, cursor, statement, parameters, context, executemany):
        context._sc2026_started = time.perf_counter()
        context._sc2026_span = timing_span("sql")
        context._sc2026_span.__enter__()

    @event.listens_for(engine, "after_cursor_execute")
    def after(connection, cursor, statement, parameters, context, executemany):
        span = getattr(context, "_sc2026_span", None)
        if span:
            span.__exit__(None, None, None)
            context._sc2026_span = None
        elapsed = (time.perf_counter() - context._sc2026_started) * 1000
        record("query_ms", elapsed)
        record("query_count", count=1)
        operation = statement.lstrip().split(None, 1)[0].lower() if statement.strip() else "other"
        record(f"{operation}_ms", elapsed)
        from vectoriis.agent.runtime import current_turn
        runtime = current_turn.get()
        if runtime:
            fingerprint = hashlib.sha256(statement.encode()).hexdigest()[:16]
            with runtime.lock:
                groups = runtime.database_metrics.setdefault("queries", {})
                entry = groups.setdefault(fingerprint, {"operation": operation, "count": 0, "duration_ms": 0.})
                entry["count"] += 1
                entry["duration_ms"] = round(entry["duration_ms"] + elapsed, 3)

    @event.listens_for(engine, "handle_error")
    def failed(context):
        span = getattr(context.execution_context, "_sc2026_span", None)
        if span:
            error = context.original_exception
            span.__exit__(type(error), error, error.__traceback__)
            context.execution_context._sc2026_span = None
        record("error_count", count=1)
