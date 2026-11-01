"""Request-scoped benchmark controls shared by the normal graph and tools."""
from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any


@dataclass
class EvaluationScope:
    context_id: str
    config: str
    customer_ids: tuple[str, ...]
    session_id: str
    call_date: str
    identity_metadata: dict[str, Any] = field(default_factory=dict)
    executed_tools: list[dict[str, Any]] = field(default_factory=list)


scope: ContextVar[EvaluationScope | None] = ContextVar("evaluation_scope", default=None)


def cross_session_memory_enabled() -> bool:
    current = scope.get()
    return current is None or current.config == "full"
