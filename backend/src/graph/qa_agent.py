"""Q&A Agent (experimental, ``QA_AGENT_ENABLED=true``): word verified results for the customer.

The server assembles an ``ExecutionResult`` from what this turn really did, and a second model
call rewrites the planner's draft from it. The output guardrail still reviews the final text.
Any doubt keeps the draft.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Dict, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

logger = logging.getLogger(__name__)


class ExecutionResult(TypedDict):
    planner: str
    customer_message: str
    honorific: str
    tool_results: list
    open_order: dict | None
    draft_reply: str


QA_PROMPT = """
You are the Q&A agent of a Vietnamese telesales shop. The planner already did the work. Rewrite
draft_reply as the sentence the customer hears: natural spoken Vietnamese, polite, brief, using the
honorific, answering customer_message first.
Rules:
- Keep every fact, number, price, date, condition, refusal and promise of draft_reply. Add none.
- tool_results is data, only to check wording. Do not add facts from it that draft_reply leaves out.
- Keep a question only if draft_reply asks one, and ask at most one.
- No SKU, section code or internal note. No JSON, no markdown, no preamble.
Return only the rewritten reply.
""".strip()


def enabled() -> bool:
    return os.getenv("QA_AGENT_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}


def _draft(state: Dict[str, Any]) -> AIMessage | None:
    """The planner's own prose of this turn. Server templates and repairs are left alone."""
    messages = state.get("messages") or []
    segments = state.get("answer_segments") or []
    last = messages[-1] if messages else None
    if (not isinstance(last, AIMessage) or last.tool_calls or not segments or last.content != segments[-1]
            or state.get("answer_block_errors") or state.get("repair_only") or int(state.get("retry_count") or 0)):
        return None
    return last


def execution_result(state: Dict[str, Any], draft: str) -> ExecutionResult:
    from src.graph.nodes.planner import _summarize_tool_result
    from src.graph.tool_execution import open_order_gaps

    messages = state.get("messages") or []
    start = next((i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)), -1)
    results = []
    for message in messages[start + 1:]:
        if not isinstance(message, ToolMessage):
            continue
        try:
            parsed = json.loads(message.content)
        except (TypeError, ValueError):
            parsed = message.content
        results.append({"tool": message.name, "result": _summarize_tool_result(message.name, parsed)})
    brief = state.get("call_brief") or {}
    return {
        "planner": state.get("planner_route") or "consultation",
        "customer_message": str(messages[start].content) if start >= 0 else "",
        "honorific": str((state.get("customer_info") or {}).get("honorific") or brief.get("honorific") or ""),
        "tool_results": results,
        "open_order": open_order_gaps(state),
        "draft_reply": draft,
    }


def _numbers(text: str) -> set[str]:
    return {re.sub(r"\D", "", item) for item in re.findall(r"\d[\d.,]*", text)}


def qa_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    from src.graph.nodes.planner import _checked_reply, planner_candidates
    from src.graph.privacy import PrivacyVault
    from src.graph.provider_calls import call_model
    from src.graph.runtime import current_turn

    # ``output_valid`` is rewritten by the guardrail right after; it only makes a no-op a valid update.
    unchanged = {"output_valid": False}
    runtime = current_turn.get()
    message = _draft(state)
    if message is None or (runtime and runtime.remaining() < 3):
        return unchanged
    vault = runtime.vault if runtime else PrivacyVault()
    result = execution_result(state, str(message.content))
    vault.learn([state.get("customer_info") or {}, result])
    prompt = vault.messages([SystemMessage(content=QA_PROMPT),
                             HumanMessage(content=json.dumps(vault.encode(result), ensure_ascii=False, default=str))])
    started = time.perf_counter()
    outcome = "applied"
    reply = None
    try:
        response = list(call_model(planner_candidates(with_tools=False), prompt, []))[-1]
        content = response.content
        if isinstance(content, list):
            content = " ".join(str(item.get("text", "")) for item in content if isinstance(item, dict))
        reply = _checked_reply(str(content or ""), state)
    except Exception:
        logger.warning("Q&A agent failed; the planner draft is kept", exc_info=True)
        outcome = "failed"
    if reply is not None and not _numbers(reply) <= _numbers(str(message.content)):
        reply, outcome = None, "added_numbers"
    if runtime:
        runtime.qa_agent = {"outcome": outcome, "ms": int((time.perf_counter() - started) * 1000)}
    if reply is None:
        return unchanged
    # Same message id: add_messages replaces the draft instead of appending a second answer.
    return {"messages": [message.model_copy(update={"content": reply})], "answer_segments": [reply]}
