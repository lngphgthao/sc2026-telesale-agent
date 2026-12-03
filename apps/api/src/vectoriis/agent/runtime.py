"""Request-local execution state; never serialized into model prompts/checkpoints."""
from __future__ import annotations

import hashlib
import json
import os
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Lock, RLock
from typing import Any, Callable


@dataclass
class TurnRuntime:
    session_id: str
    turn_id: str
    call_date: str
    customer_text: str
    started_ns: int
    identity: dict = field(default_factory=dict)
    read_results: dict = field(default_factory=dict)
    write_results: dict = field(default_factory=dict)
    executed_tools: list = field(default_factory=list)
    planner_steps: int = 0
    planning_started_ns: int | None = None
    cache_hits: int = 0
    on_segment: Callable[[str], None] | None = None
    emitted_segments: list[str] = field(default_factory=list)
    first_answer_ns: int | None = None
    last_answer_ns: int | None = None
    first_token_ns: int | None = None
    brief_started_ns: int | None = None
    brief_ready_ns: int | None = None
    lock: Any = field(default_factory=Lock)
    vault: Any = None
    state: dict = field(default_factory=dict)
    phases: dict = field(default_factory=dict)
    _key_locks: dict = field(default_factory=dict)
    request_fingerprint: str = ""
    created_order: dict | None = None
    order_price_mismatch: dict | None = None
    execution_claimed: bool = False
    infrastructure_errors: list[str] = field(default_factory=list)
    node_started: dict = field(default_factory=dict)
    fallback_provider: str | None = None
    provider_events: list = field(default_factory=list)
    database_metrics: dict = field(default_factory=dict)
    session_events: list | None = None
    incomplete_reason: str | None = None
    eval_metadata: dict = field(default_factory=dict)
    # Every output-guardrail rejection of this turn (stage + reason), for diagnostics.
    guardrail_feedback_history: list = field(default_factory=list)
    repair_steps: int = 0
    prefetch: dict = field(default_factory=dict)
    router_decision: dict = field(default_factory=dict)
    # Where the open call's state came from: checkpoint, memory (no checkpointer) or events (rebuilt).
    state_source: str | None = None
    qa_agent: dict = field(default_factory=dict)
    # Template acknowledgement: its own event, never part of the reply or of answer timing.
    on_ack: Callable[[str], None] | None = None
    ack_ns: int | None = None
    ack_line: str = ""
    honorific: str = ""   # set once identity is known; the opening line addresses the customer with it

    on_status: Callable[[str], None] | None = None
    last_status: str | None = None

    def status(self, stage: str | None) -> None:
        """A generic progress stage for the UI; repeated or unknown stages are not sent."""
        with self.lock:
            if not self.on_status or not stage or stage == self.last_status:
                return
            self.last_status = stage
        self.on_status(stage)

    def acknowledge(self, text: str) -> bool:
        # Sent under the lock: the timer thread must not speak after the answer or a finished turn.
        with self.lock:
            if not self.on_ack or self.ack_ns is not None or self.emitted_segments:
                return False
            self.ack_ns = time.perf_counter_ns()
            self.ack_line = text
            self.on_ack(text)
            return True

    def close_acknowledgement(self) -> None:
        with self.lock:
            self.on_ack = None

    def __post_init__(self):
        from vectoriis.agent.guardrails.privacy import PrivacyVault
        self.vault = PrivacyVault()
        self.vault.learn(self.identity)

    def remaining(self) -> float:
        budget = float(os.getenv("GRAPH_TURN_TIMEOUT_SECONDS", "60"))
        if self.planning_started_ns is None:
            return budget
        return max(0., budget - (time.perf_counter_ns() - self.planning_started_ns) / 1e9)

    def planning_elapsed(self) -> float:
        if self.planning_started_ns is None:
            return 0.0
        return (time.perf_counter_ns() - self.planning_started_ns) / 1e9

    def soft_budget_exceeded(self) -> bool:
        """Soft per-turn planning budget (M1 total p95 target is 8 s). Past it the planner
        stops reading and answers from the evidence it already has."""
        return self.planning_elapsed() >= float(os.getenv("PLANNER_SOFT_BUDGET_SECONDS", "7"))

    def note_guardrail_feedback(self, stage: str, reason) -> None:
        text = str(reason or "")[:500]
        with self.lock:
            self.guardrail_feedback_history.append({"stage": stage, "reason": text})

    def key_lock(self, key: str):
        with self.lock:
            return self._key_locks.setdefault(key, RLock())

    def recognize_phone(self, phone: str | None, started_ns: int | None = None) -> None:
        """Đồng hồ brief chỉ thuộc lượt hiện tại, không đi vào state lưu bền."""
        from vectoriis.modules.commerce.repository import _is_valid_phone, _normalize_phone
        if isinstance(phone, str) and _is_valid_phone(_normalize_phone(phone)):
            self.brief_started_ns = self.brief_started_ns or started_ns or time.perf_counter_ns()
            from vectoriis.agent.timing import current_timing
            collector = current_timing.get()
            if collector:
                with collector.lock:
                    collector.marks.setdefault("phone_recognized", self.brief_started_ns)

    def note_first_token(self) -> None:
        """Stamp the first model token. Publication stays buffered until review."""
        now = time.perf_counter_ns()
        with self.lock:
            if self.first_token_ns is not None:
                return
            self.first_token_ns = now
        from vectoriis.agent.timing import current_timing
        collector = current_timing.get()
        if collector:
            with collector.lock:
                collector.marks.setdefault("first_token", now)

    def discard_uncommitted_token(self) -> None:
        """A reset stream discarded the prefix, so that token is not the answer."""
        with self.lock:
            self.first_token_ns = None
        from vectoriis.agent.timing import current_timing
        collector = current_timing.get()
        if collector:
            with collector.lock:
                collector.marks.pop("first_token", None)

    def emit(self, text: str) -> None:
        if not text:
            return
        now = time.perf_counter_ns()
        with self.lock:
            self.first_answer_ns = self.first_answer_ns or now
            self.last_answer_ns = now
            self.emitted_segments.append(text)
        if self.on_segment:
            self.on_segment(text)
        from vectoriis.agent.timing import current_timing
        collector = current_timing.get()
        if collector:
            with collector.lock:
                collector.marks.setdefault("first_answer", now)
                collector.marks["last_answer"] = now


current_turn: ContextVar[TurnRuntime | None] = ContextVar("graph_turn", default=None)


def invocation_key(name: str, args: dict) -> str:
    return hashlib.sha256(json.dumps([name, args], sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def json_result(value):
    value = getattr(value, "content", value)
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value
