"""Time checkpoint operations without changing durability or storage selection."""
import time
from langgraph.checkpoint.postgres import PostgresSaver
from vectoriis.modules.memory.database_metrics import record


class TimedPostgresSaver(PostgresSaver):
    def get_tuple(self, *args, **kwargs):
        started = time.perf_counter()
        try:
            return super().get_tuple(*args, **kwargs)
        finally:
            record("checkpoint_read_ms", (time.perf_counter() - started) * 1000)
            record("checkpoint_read_count", count=1)

    def put(self, *args, **kwargs):
        started = time.perf_counter()
        try:
            return super().put(*args, **kwargs)
        finally:
            record("checkpoint_write_ms", (time.perf_counter() - started) * 1000)
            record("checkpoint_write_count", count=1)

    def put_writes(self, *args, **kwargs):
        started = time.perf_counter()
        try:
            return super().put_writes(*args, **kwargs)
        finally:
            record("checkpoint_pending_write_ms", (time.perf_counter() - started) * 1000)
            record("checkpoint_pending_write_count", count=1)
