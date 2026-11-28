"""Carry current-call data between graph nodes without interpreting customer intent."""
from __future__ import annotations


def update_context(state: dict, constraints: dict, original: str, normalized: str, call_date: str) -> dict:
    """Keep prior structured facts and expose the latest customer message to the planner.

    The planner interprets the message and selects tools. This function does not infer
    callback, purchase, product, or policy intent from words in the message.
    """
    previous = dict(state.get("current_call_context") or {})
    carried = {key: value for key, value in previous.items() if key not in {
        "trace_labels", "paused", "relative_time", "need_changed", "replacement_unresolved",
        "address_inquiry",
    }}
    return {
        **carried,
        "original_text": original,
        "normalized_text": normalized,
        "call_date": call_date,
        "timezone": "Asia/Ho_Chi_Minh",
        "slots": {key: dict(value) for key, value in (previous.get("slots") or {}).items()},
        "slot_changes": [],
        "confirmations": dict(previous.get("confirmations") or {}),
    }
