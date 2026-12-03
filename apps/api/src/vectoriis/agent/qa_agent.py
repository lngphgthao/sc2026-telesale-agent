"""Q&A Agent (experimental, ``QA_AGENT_ENABLED=true``): the voice around the planner.

After tools that leave nothing more to decide, it writes the reply from an ``ExecutionResult``
instead of one more planner round. The output guardrail reviews that reply as usual. The opening
line a customer hears while waiting is separate and uses no model (``vectoriis.agent.ack``).

A planner round that needs no tool still answers directly: rewording it would only add a call.
Any failure here sends the turn back to the planner.
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Dict, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

logger = logging.getLogger(__name__)


class ExecutionResult(TypedDict):
    planner: str
    customer_message: str
    recent_turns: list
    honorific: str
    tool_results: list
    earlier_evidence: list
    open_order: dict | None
    returning_opening: str
    opening_points: list


QA_PROMPT = """
You are the Q&A agent of a Vietnamese telesales shop. The planner already ran the tools; you write
the sentence the customer hears. Natural spoken Vietnamese, polite, brief (at most three short
sentences), using the honorific. Answer customer_message first.
Always call yourself "em"; "mình" refers only to the customer.
Stop after answering. Never append a hold/order offer or an invitation to ask more questions.
Ask only for a fact needed to complete the customer's requested action, or a question they requested.

Facts come only from tool_results and earlier_evidence. Add nothing else.
If opening_points is not empty, your first sentence recalls every one of them in your own words,
with the product advised last time. They are history, not current price or stock.
- Price: only final_price_vnd (or list_price_vnd) of that SKU from a quote. Stock: only inventory.check.
- A budget the customer stated is a ceiling for what you recommend: recommend a quoted product within
  it. Name a dearer one only as an alternative and say it is above their budget.
- Never say every size or colour is available; name only the ones asked about. An out-of-stock item:
  say so; you may give inventory.check restock_expected as an expected date, never a guarantee or an incoming quantity.
- Asked about discounts: name every applied promo of the quote (COD-0 is "miễn phí thu hộ COD", not a
  discount), then you may say there is no further discount.
- COD-0 waives the COD fee; it is not free shipping. Say free shipping only when freeship is true.
- Name a gift or promo only when it is in applied_promos or gifts. An expired offer is not available.
- Say an order was created only when order.create has status created. Say it was changed only when
  order.update has status pickup_scheduled, pending_inspection or updated; state any extra payment or refund.
- A failed or rejected tool result means the action did not happen: say so plainly and ask what is needed.
- Delivery or pickup dates only from estimated_delivery, pickup_from/to, callback_at or policy.
- Return window and exchange fee come from policy facts. If the customer quotes an old rule, say the
  current one has applied since 01/10/2026.
- Personal data deletion: say the request is recorded, never that data is already deleted.
- While open_order.missing is not empty, end by asking for the first missing item; never say the order is complete.
- Ask at most one question, only when missing information blocks the next action. Never ask merely to continue the chat.
- Use the stated honorific, otherwise "mình"; never infer gender from a name.
- Promise later contact only after successful schedule.callback or handoff.transfer; otherwise offer to schedule it.
- Write money in digits ("6.490.000 đồng"). Never state a colour for a product without variants.
- When order.create has needs_confirmation_call true, say the shop will phone to confirm before delivery.
- No SKU, section code, tool name or internal note. No JSON, markdown or preamble.
Return only the reply.
""".strip()

def enabled() -> bool:
    return os.getenv("QA_AGENT_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}


# Tools whose results settle the turn: nothing is left to decide once they succeeded.
_ACTION_TOOLS = {"order.create", "order.update", "schedule.callback", "privacy.request_deletion"}
_READ_TOOLS = {"pricing.get_quote", "pricing.quote_order", "inventory.check", "policy.lookup"}
_ORDER_DONE = {"created", "pickup_scheduled", "pending_inspection", "updated"}
def _parsed(message: ToolMessage) -> Any:
    try:
        return json.loads(message.content)
    except (TypeError, ValueError):
        return message.content


def _last_batch(messages: list) -> list[tuple[str, Any]]:
    """(tool name, result) of the tool results that answer the last planner message."""
    batch = []
    for message in reversed(messages):
        if not isinstance(message, ToolMessage):
            break
        batch.append((message.name, _parsed(message)))
    return batch


def _failed(name: str, result: Any) -> bool:
    if not isinstance(result, dict) or result.get("error"):
        return True
    return name in {"order.create", "order.update"} and result.get("status") not in _ORDER_DONE


def ready_to_answer(state: Dict[str, Any]) -> bool:
    """True when another planner round would only word the reply."""
    if state.get("retry_count") or state.get("lookup_repair_used") or state.get("repair_only"):
        return False
    messages = state.get("messages") or []
    batch = _last_batch(messages)
    if not batch or any(_failed(name, result) for name, result in batch):
        return False
    names = {name for name, _ in batch}
    issued = messages[-len(batch) - 1] if len(messages) > len(batch) else None
    if isinstance(issued, AIMessage) and issued.additional_kwargs.get("server_followup"):
        return False   # reads the server added after a search: the planner still chooses what to say
    if names & _ACTION_TOOLS:
        return names <= _ACTION_TOOLS | _READ_TOOLS | {"memory.write"}
    if not names <= _READ_TOOLS | {"memory.write"}:
        return False   # a discovery (catalog.search, order.status...) usually leads to another step
    if not names & _READ_TOOLS:
        # Only memory.write: the customer stated a need (budget, area, child...) and nothing was
        # looked up for it yet. The planner must get the chance to search again.
        return False
    # Reads answer a question. A customer asking to buy, change or book still needs that action.
    from vectoriis.agent.router import wants_action
    return not wants_action(state)


def execution_result(state: Dict[str, Any]) -> ExecutionResult:
    from vectoriis.agent.evidence import collect_evidence
    from vectoriis.agent.nodes.planner import _summarize_tool_result
    from vectoriis.agent.tool_execution import open_order_gaps

    messages = state.get("messages") or []
    start = next((i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)), -1)
    results, seen = [], set()
    for message in messages[start + 1:]:
        if isinstance(message, ToolMessage):
            seen.add(message.name)
            results.append({"tool": message.name, "result": _summarize_tool_result(message.name, _parsed(message))})
    earlier = [{"tool": item["name"], "result": _summarize_tool_result(item["name"], item["result"])}
               for item in collect_evidence(state) if item["name"] not in seen]
    recent = [{"role": "customer" if isinstance(item, HumanMessage) else "assistant", "text": str(item.content)}
              for item in messages[:max(start, 0)]
              if isinstance(item, HumanMessage) or isinstance(item, AIMessage) and not item.tool_calls]
    brief = state.get("call_brief") or {}
    from vectoriis.agent.opening import returning_points
    return {
        "planner": state.get("planner_route") or "consultation",
        "customer_message": str(messages[start].content) if start >= 0 else "",
        "recent_turns": recent[-8:],
        "honorific": str((state.get("customer_info") or {}).get("honorific") or brief.get("honorific") or ""),
        "tool_results": results,
        "earlier_evidence": earlier[-8:],
        "open_order": open_order_gaps(state),
        "returning_opening": str(brief.get("suggested_opening") or "") if brief.get("is_returning") and start == 0 else "",
        "opening_points": returning_points(state),
    }


def qa_agent_node(state: Dict[str, Any]) -> Dict[str, Any]:
    from vectoriis.agent.nodes.planner import _checked_reply, planner_candidates
    from vectoriis.agent.guardrails.privacy import PrivacyVault
    from vectoriis.integrations.llm.provider_calls import call_model
    from vectoriis.agent.runtime import current_turn

    # A node must update something; the guardrail rewrites ``output_valid`` right after.
    unchanged = {"output_valid": False}
    runtime = current_turn.get()
    if runtime and runtime.remaining() < 3:
        return unchanged
    vault = runtime.vault if runtime else PrivacyVault()
    result = execution_result(state)
    vault.learn([state.get("customer_info") or {}, result])
    vault = vault.llm_view()
    prompt = vault.messages([SystemMessage(content=QA_PROMPT),
                             HumanMessage(content=json.dumps(vault.encode(result), ensure_ascii=False, default=str))])
    started = time.perf_counter()
    outcome, reply = "applied", None
    try:
        response = list(call_model(planner_candidates(with_tools=False, thinking=False), prompt, []))[-1]
        content = response.content
        if isinstance(content, list):
            content = " ".join(str(item.get("text", "")) for item in content if isinstance(item, dict))
        reply = _checked_reply(str(content or ""), state)
    except Exception:
        logger.warning("Q&A agent failed; the planner answers instead", exc_info=True)
        outcome = "failed"
    if runtime:
        runtime.qa_agent = {"outcome": outcome, "ms": int((time.perf_counter() - started) * 1000)}
    if reply is None:
        return unchanged
    return {"messages": [AIMessage(content=reply)], "answer_segments": [reply], "reply_source": "planner",
            "answer_block_errors": []}


def answered(state: Dict[str, Any]) -> bool:
    messages = state.get("messages") or []
    return bool(messages) and isinstance(messages[-1], AIMessage) and not messages[-1].tool_calls
