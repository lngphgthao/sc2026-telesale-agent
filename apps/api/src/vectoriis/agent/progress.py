"""What the turn is doing, as a generic stage key for the chat UI.

Fixed keys only: no model call, no customer data, nothing that needs review. The UI words them.
Only the interactive chat route listens; evaluation and other channels get no events.
"""
from __future__ import annotations

from functools import wraps
from typing import Any, Callable, Dict

_NODE_STAGES = {"resolve_identity": "identity", "build_call_brief": "history", "prefetch": "lookup", "plan_step": "thinking",
                "qa_agent": "compose", "output_guardrail": "review", "handoff_to_human": "handoff"}
# Most meaningful first: one batch often reads several things and also writes.
_TOOL_STAGES = (("order", ("order.create", "order.update", "order.status")), ("callback", ("schedule.callback",)),
                ("handoff", ("handoff.transfer",)), ("price", ("pricing.get_quote", "pricing.quote_order", "inventory.check")),
                ("search", ("catalog.search",)), ("policy", ("policy.lookup",)))


def stage_for(node: str, state: Dict[str, Any]) -> str | None:
    if node != "tools":
        return _NODE_STAGES.get(node)
    messages = state.get("messages") or []
    names = {call.get("name") for call in getattr(messages[-1], "tool_calls", None) or []} if messages else set()
    return next((stage for stage, tools in _TOOL_STAGES if names & set(tools)), None)


def announced(node: str, function: Callable) -> Callable:
    """Tell the listening UI which stage starts, then run the node unchanged."""
    @wraps(function)
    def run(state, *args, **kwargs):
        from vectoriis.agent.runtime import current_turn
        runtime = current_turn.get()
        if runtime is not None and runtime.on_status is not None:
            runtime.status(stage_for(node, state))
        return function(state, *args, **kwargs)
    return run
