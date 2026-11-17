"""Đo vòng đời request bằng đồng hồ monotonic, không thu nội dung nghiệp vụ."""
from __future__ import annotations

import json
import logging
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
from threading import Lock
from typing import Callable, Iterator, ParamSpec, TypeVar
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

P = ParamSpec("P")
R = TypeVar("R")
# Payload chỉ gồm nhãn cố định/số đo. Filter PII văn bản có thể làm hỏng số JSON.
logger = logging.getLogger(__name__)
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
logger.setLevel(logging.INFO)
logger.propagate = False


@dataclass
class RequestTiming:
    """Collector dùng chung giữa request, graph và các worker đọc song song."""

    started_ns: int = field(default_factory=time.perf_counter_ns)
    correlation_id: str = field(default_factory=lambda: uuid4().hex)
    spans: list[dict] = field(default_factory=list)
    marks: dict[str, int] = field(default_factory=dict)
    database_metrics: dict[str, float] = field(default_factory=dict)
    lock: Lock = field(default_factory=Lock)

    def mark(self, name: str) -> None:
        with self.lock:
            self.marks.setdefault(name, time.perf_counter_ns())

    def record_database(self, key: str, value: float) -> None:
        with self.lock:
            self.database_metrics[key] = self.database_metrics.get(key, 0.) + value

    def snapshot(self) -> dict:
        """Exclusive trừ hợp khoảng thời gian con, kể cả các con chạy song song."""
        now = time.perf_counter_ns()
        with self.lock:
            spans = [dict(item) for item in self.spans]
            marks = dict(self.marks)
            database = dict(self.database_metrics)
        children = {}
        for span in spans:
            children.setdefault(span["parent"], []).append(span)
        rows = []
        for item in spans:
            end = item.get("ended_ns", now)
            intervals = sorted(
                (max(item["started_ns"], child["started_ns"]),
                 min(end, child.get("ended_ns", now)))
                for child in children.get(item["id"], [])
            )
            covered, last = 0, item["started_ns"]
            for left, right in intervals:
                if right > max(last, left):
                    covered += right - max(last, left)
                last = max(last, right)
            duration = max(0, end - item["started_ns"])
            rows.append({
                "id": item["id"], "parent": item["parent"], "name": item["name"],
                "start_ms": (item["started_ns"] - self.started_ns) / 1e6,
                "duration_ms": duration / 1e6,
                "exclusive_ms": max(0, duration - covered) / 1e6,
                "status": item.get("status", "running"),
                **({"error_type": item["error_type"]} if "error_type" in item else {}),
            })
        return {
            "timing_protocol_version": 2, "correlation_id": self.correlation_id,
            "spans": rows,
            "marks_ms": {k: (v - self.started_ns) / 1e6 for k, v in marks.items()},
            "request_database_metrics": database,
            "request_database_metrics_scope": "request_start_through_snapshot",
        }


current_timing: ContextVar[RequestTiming | None] = ContextVar("request_timing", default=None)
current_span: ContextVar[int | None] = ContextVar("timing_parent", default=None)


@contextmanager
def timing_span(name: str) -> Iterator[dict[str, str]]:
    """Chỉ tên stage cố định được truyền vào span, lỗi chỉ lưu tên lớp."""
    outcome = {"status": "ok"}
    collector = current_timing.get()
    if collector is None:
        yield outcome
        return
    with collector.lock:
        item = {"id": len(collector.spans), "parent": current_span.get(),
                "name": name, "started_ns": time.perf_counter_ns()}
        collector.spans.append(item)
    token = current_span.set(item["id"])
    error_type = None
    try:
        yield outcome
    except BaseException as error:
        outcome["status"], error_type = "error", type(error).__name__
        raise
    finally:
        with collector.lock:
            item["ended_ns"] = time.perf_counter_ns()
            item["status"] = "error" if outcome["status"] == "error" else "ok"
            if error_type:
                item["error_type"] = error_type
        current_span.reset(token)


def timed(name: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Đo hàm đồng bộ, giữ nguyên chữ ký cho router và caller hiện tại."""
    def decorate(function: Callable[P, R]) -> Callable[P, R]:
        @wraps(function)
        def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
            with timing_span(name):
                return function(*args, **kwargs)
        return wrapped
    return decorate


class RequestTimingMiddleware:
    """Theo dõi toàn bộ ASGI response và luôn thu dọn context của request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        collector = RequestTiming()
        scope["sc2026_received_ns"] = collector.started_ns
        scope["sc2026_timing"] = collector
        token = current_timing.set(collector)
        parent_token = current_span.set(None)
        outcome = "completed"

        async def measured_receive() -> Message:
            nonlocal outcome
            message = await receive()
            if message["type"] == "http.disconnect":
                outcome = "disconnected"
                collector.mark("client_disconnected")
            return message

        async def measured_send(message: Message) -> None:
            await send(message)
            if message["type"] == "http.response.start":
                collector.mark("response_started")
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                collector.mark("asgi_send_complete")

        try:
            await self.app(scope, measured_receive, measured_send)
        except BaseException:
            outcome = "error"
            raise
        finally:
            collector.mark("request_finished")
            if outcome == "disconnected" and "asgi_send_complete" in collector.marks:
                outcome = "completed"
            try:
                snapshot = collector.snapshot()
                if outcome != "completed":
                    logger.info("request_timing %s", json.dumps({"status": outcome, **snapshot}))
            finally:
                current_span.reset(parent_token)
                current_timing.reset(token)
