"""Đóng phiên idle và xóa phiên trống không có tin khách."""

from __future__ import annotations

import logging
import os
import threading
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)

DEFAULT_IDLE_SECONDS = 300
DEFAULT_SWEEP_INTERVAL_SECONDS = 30

_stop = threading.Event()
_thread: Optional[threading.Thread] = None
_lock = threading.Lock()


def idle_timeout_seconds() -> int:
    raw = os.getenv("SESSION_IDLE_TIMEOUT_SECONDS", str(DEFAULT_IDLE_SECONDS))
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_IDLE_SECONDS


def sweep_interval_seconds() -> int:
    raw = os.getenv("SESSION_IDLE_SWEEP_INTERVAL_SECONDS", str(DEFAULT_SWEEP_INTERVAL_SECONDS))
    try:
        return max(5, int(raw))
    except ValueError:
        return DEFAULT_SWEEP_INTERVAL_SECONDS


def _session_busy(session_id: str) -> bool:
    try:
        from vectoriis.api.routers.sessions import session_has_in_flight
        return bool(session_has_in_flight(session_id))
    except Exception:
        return False


def discard_empty_session(store, session_id: str) -> Dict[str, Any]:
    """Xóa phiên không có tin khách; idempotent khi row đã mất."""
    if store.session_has_customer_turns(session_id):
        raise RuntimeError(f"session {session_id} has customer turns; refuse discard")
    deleted = store.delete_session(session_id)
    try:
        from vectoriis.api.routers.graph_runner import forget_live_session
        forget_live_session(session_id)
    except Exception:
        logger.debug("live cleanup skipped for discarded %s", session_id, exc_info=True)
    return {
        "session_id": session_id,
        "status": "empty_session",
        "action": "deleted" if deleted else "already_absent",
        "empty_session": True,
        "finalized": True,
    }


def close_idle_session(store, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Một phiên idle: xóa nếu trống, finalize nếu có nội dung (outcome theo nội dung)."""
    session_id = row.get("session_id")
    if not session_id:
        return None
    if _session_busy(session_id):
        logger.info("skip idle close for %s: turn in flight", session_id)
        return None
    # Race: tin mới vừa tới sau khi list idle.
    still = store.list_idle_open_sessions(idle_seconds=idle_timeout_seconds())
    if not any(item.get("session_id") == session_id for item in still):
        return None
    has_turns = bool(row.get("has_customer_turns")) or store.session_has_customer_turns(session_id)
    if not has_turns:
        result = discard_empty_session(store, session_id)
        logger.info("idle discarded empty session %s", session_id)
        return result
    from vectoriis.api.routers.graph_runner import finalize_session, forget_live_session
    finalized = finalize_session(
        session_id=session_id,
        customer_id=row.get("customer_id"),
    )
    forget_live_session(session_id)
    logger.info(
        "idle finalized session %s status=%s outcome=%s",
        session_id,
        finalized.get("status"),
        finalized.get("episode_outcome"),
    )
    return finalized


def sweep_idle_sessions(store=None) -> Dict[str, int]:
    """Quét một vòng: đếm discarded / finalized / skipped."""
    timeout = idle_timeout_seconds()
    if timeout <= 0:
        return {"discarded": 0, "finalized": 0, "skipped": 0, "disabled": 1}
    if store is None:
        from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store
        store = get_postgres_memory_store()
    counts = {"discarded": 0, "finalized": 0, "skipped": 0}
    try:
        idle_rows = store.list_idle_open_sessions(idle_seconds=timeout)
    except Exception:
        logger.exception("idle session listing failed")
        return counts
    for row in idle_rows:
        try:
            result = close_idle_session(store, row)
        except Exception:
            counts["skipped"] += 1
            logger.exception("idle close failed for %s", row.get("session_id"))
            continue
        if result is None:
            counts["skipped"] += 1
        elif result.get("empty_session"):
            counts["discarded"] += 1
        else:
            counts["finalized"] += 1
    if any(counts.values()):
        logger.info(
            "idle sweep discarded=%s finalized=%s skipped=%s",
            counts["discarded"],
            counts["finalized"],
            counts["skipped"],
        )
    return counts


def _loop() -> None:
    while not _stop.wait(sweep_interval_seconds()):
        try:
            sweep_idle_sessions()
        except Exception:
            logger.exception("idle sweeper loop failed")


def start_idle_sweeper() -> None:
    """Chạy nền trong process API; no-op khi timeout=0 hoặc đã chạy."""
    if idle_timeout_seconds() <= 0:
        logger.info("session idle sweeper disabled (SESSION_IDLE_TIMEOUT_SECONDS=0)")
        return
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        _stop.clear()
        _thread = threading.Thread(target=_loop, name="session-idle-sweeper", daemon=True)
        _thread.start()
        logger.info(
            "session idle sweeper started timeout=%ss interval=%ss",
            idle_timeout_seconds(),
            sweep_interval_seconds(),
        )


def stop_idle_sweeper() -> None:
    global _thread
    _stop.set()
    with _lock:
        thread = _thread
        _thread = None
    if thread is not None and thread.is_alive():
        thread.join(timeout=2)
