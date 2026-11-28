"""Coalesce the same message sent twice while the first copy is still running.

This only covers double clicks and repeated ASR segments. Idempotency keys (``retry_key``,
``turn_id``) stay the contract for retries, and nothing here replays a finished write.
"""
from __future__ import annotations

import hashlib
import os
import time
from concurrent.futures import Future
from threading import Lock

_running: dict[tuple, tuple[Future, float]] = {}
_lock = Lock()


def window_seconds() -> float:
    return float(os.getenv("GATEWAY_DEBOUNCE_SECONDS", "10"))


def content_key(session_id: str, message: str, *extra) -> tuple:
    return (session_id, hashlib.sha256(message.strip().encode("utf-8")).hexdigest(), *extra)


def claim(key: tuple) -> tuple[bool, Future]:
    """``(True, future)`` for the request that must run; ``(False, future)`` for a duplicate."""
    now = time.monotonic()
    with _lock:
        current = _running.get(key)
        if current and now - current[1] <= window_seconds():
            return False, current[0]
        future: Future = Future()
        if window_seconds() > 0:
            _running[key] = (future, now)
        return True, future


def release(key: tuple, future: Future) -> None:
    with _lock:
        if _running.get(key, (None,))[0] is future:
            del _running[key]


def run_once(key: tuple, work, *, timeout: float = 120):
    """Run ``work`` once for concurrent identical requests; duplicates get the same result."""
    owner, future = claim(key)
    if not owner:
        return future.result(timeout=timeout)
    try:
        result = work()
    except BaseException as error:
        future.set_exception(error)
        raise
    else:
        future.set_result(result)
        return result
    finally:
        release(key, future)
