"""Specialized planners (experimental, ``SPECIALIZED_PLANNERS=true``).

``plan_step`` stays the single engine. A planner is configuration: which parts of the planner
prompt it keeps, an extra instruction and which tools it may call. A planner that lacks what
the turn needs calls ``switch_planner`` once; that call never reaches tool execution.
"""
from __future__ import annotations

import os
from typing import Any, Literal

from langchain_core.tools import tool

PLANNERS = ("consultation", "order", "care")
SWITCH_TOOL = "switch_planner"

# Prompt blocks, found by their first and last words. A block that is not found (an edited
# Langfuse prompt) is simply kept: the planner then sees more rules, never fewer.
_SHORTLIST_SEARCH = ("For recommendations search once", "products the reply may name is set in FINAL ANSWER.")
_ORDER_RULES = ("Use order.create only when your interpretation", "ask only about that conflict.")
_SHORTLIST_REPLY = ("When several shortlisted results fit", "not give the alternative a price.")
_OTHER_MODELS = ("When this call is already about one kind of product", "ask at most one question about which kind they want.")

_BROWSING = (_SHORTLIST_SEARCH, _SHORTLIST_REPLY, _OTHER_MODELS)
_DROPPED = {"consultation": (_ORDER_RULES,), "order": _BROWSING, "care": _BROWSING}

_INSTRUCTIONS = {
    "consultation": (
        "You are the CONSULTATION planner: products, prices, promotions, stock and policy questions. "
        "You cannot create or change orders. When the customer agrees to buy, asks to place an order or gives a "
        "delivery place for one, call switch_planner with planner=order. When they ask to exchange or return "
        "goods, claim warranty on an order or complain, call switch_planner with planner=care."),
    "order": (
        "You are the ORDER planner: collect what an order needs, confirm and create or update it. "
        "When the customer wants to compare or discover other products, call switch_planner with "
        "planner=consultation. For complaints, returns or a callback request, call switch_planner with planner=care."),
    "care": (
        "You are the CUSTOMER CARE planner: objections, postponed decisions, callbacks, exchanges, returns, "
        "warranty and complaints. You cannot create a new order: when the customer decides to buy, call "
        "switch_planner with planner=order. When they ask for other products, switch to planner=consultation."),
}

_SHARED_TOOLS = {"crm.get_customer", "catalog.search", "inventory.check", "pricing.get_quote", "policy.lookup",
                 "memory.read", "memory.write", "handoff.transfer", "order.status", "privacy.request_deletion",
                 "schedule.callback"}
_TOOLS = {
    "consultation": _SHARED_TOOLS | {"pricing.quote_order"},
    "order": _SHARED_TOOLS | {"pricing.quote_order", "order.create", "order.update"},
    "care": _SHARED_TOOLS | {"order.update"},
}


def enabled() -> bool:
    return os.getenv("SPECIALIZED_PLANNERS", "false").strip().lower() in {"1", "true", "yes", "on"}


@tool(SWITCH_TOOL)
def switch_planner(planner: Literal["consultation", "order", "care"], reason: str = "") -> str:
    """Hand this turn to another planner when the request needs rules or tools you do not have.
    Call it alone, before any other tool or reply. Never switch to the planner you already are."""
    return planner


def profile_name(route: str | None) -> str:
    return route if route in PLANNERS else "consultation"


def system_prompt(prompt: str, route: str | None) -> str:
    name = profile_name(route)
    for first, last in _DROPPED[name]:
        start = prompt.find(first)
        end = prompt.find(last, start) if start >= 0 else -1
        if end >= 0:
            prompt = prompt[:start] + prompt[end + len(last):].lstrip(" ")
    return f"{prompt.rstrip()}\n\nPLANNER ROLE:\n{_INSTRUCTIONS[name]}\n"


def tools_for(route: str | None, tools: list, *, allow_switch: bool) -> list:
    scoped = [item for item in tools if item.name in _TOOLS[profile_name(route)]]
    return scoped + ([switch_planner] if allow_switch else [])


_bound: dict[tuple, Any] = {}


def candidates(tools: list) -> list:
    """Provider candidates bound to this planner's tools, in the configured order."""
    from vectoriis.bootstrap import PROVIDER_ORDER, deepseek_planner_llm, openai_llm
    from vectoriis.agent.nodes.planner import _capped_deepseek

    limit = int(os.getenv("PLANNER_MAX_OUTPUT_TOKENS", "0"))
    models = {"deepseek": (os.getenv("DEEPSEEK_MODEL", "deepseek-flash"), deepseek_planner_llm),
              "openai": (os.getenv("OPENAI_MODEL", "gpt-4.1-mini"), openai_llm)}
    result = []
    for provider in PROVIDER_ORDER:
        model_name, model = models[provider]
        if model is None:
            continue
        key = (provider, model_name, limit, tuple(item.name for item in tools))
        if key not in _bound:
            bound = model.bind_tools(tools)
            if provider == "deepseek":
                _bound[key] = _capped_deepseek(bound)
            else:
                _bound[key] = bound.bind(max_tokens=limit) if limit > 0 else bound
        result.append((provider, model_name, _bound[key]))
    return result
