"""The product a conversation is about right now: ``current_call_context["interested_sku"]``.

One place decides it so a remembered product cannot outlive the customer's interest:

* a product the customer names becomes the focus;
* a ``catalog.search`` that settles on one product makes it the focus, several or none clear it;
* last session's product (Call Brief) is a focus only while the customer greets, gives an identity
  or points back at it ("cái đó", "lần trước"); the next message drops it unless pointed at again.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, Optional

from langchain_core.messages import ToolMessage

FOCUS_KEY = "interested_sku"
SOURCE_KEY = "interested_source"

# Pointing back at a product already discussed (text is folded: no accents, lowercase).
_POINTING = re.compile(
    r"cai do|cai nay|cai ay|cai kia|cai vua|may do|con do|doi do|chiec do|san pham do|mau do|"
    r"hom truoc|lan truoc|ban dau|luc nay|o tren"
)
_PHONE = re.compile(r"(?<!\d)0\d{9}(?!\d)")
_GREETING = re.compile(r"^(?:xin )?chao\b|^alo\b|^hello\b|^hi\b|^a lo\b")
_GREETING_MAX_WORDS = 6


def _fold(text: Any) -> str:
    from vectoriis.agent.nodes.prefetch import _fold as fold
    return fold(text)


def points_back(text: str) -> bool:
    return bool(_POINTING.search(_fold(text)))


def brief_product_applies(text: str) -> bool:
    """True when this message may be answered with the product of the previous session.

    Only a greeting, an identity answer (name and phone) or a pointer such as "cái lần trước"
    qualifies. A message that asks for something ("tìm giày đi bộ", "giá bao nhiêu") is about
    what it says, not about last time.
    """
    folded = _fold(text)
    if _POINTING.search(folded) or _PHONE.search(text):
        return True
    return bool(_GREETING.search(folded)) and len(folded.split()) <= _GREETING_MAX_WORDS


def _parent_sku(sku: str) -> str:
    from vectoriis.agent.nodes.prefetch import _parent
    parent = _parent(sku)
    return parent["sku"] if parent else sku


def _parsed(message: ToolMessage) -> Any:
    try:
        return json.loads(message.content)
    except (TypeError, ValueError):
        return {}


def search_focus(calls: Iterable[Dict[str, Any]], results: Iterable[Any]) -> Optional[Optional[str]]:
    """Outcome of the last ``catalog.search`` of a tool batch.

    ``None``: no search ran (leave the focus alone). ``""``: the search settled on nothing or on
    several products (clear it). Otherwise the one product it settled on.
    """
    outcome: Optional[Optional[str]] = None
    for call, result in zip(calls, results):
        if call.get("name") != "catalog.search" or not isinstance(result, dict) or result.get("error"):
            continue
        items = [item for item in result.get("items") or [] if isinstance(item, dict) and item.get("sku")]
        skus = {_parent_sku(str(item["sku"])) for item in items}
        wanted = (call.get("args") or {}).get("sku")
        if wanted and skus:
            outcome = _parent_sku(str(wanted))
        elif len(skus) == 1:
            outcome = skus.pop()
        else:
            outcome = ""
    return outcome


def with_focus(context: Dict[str, Any], sku: Optional[str], source: str = "") -> Dict[str, Any]:
    """Copy of ``context`` with the focus set (``sku``) or cleared (falsy ``sku``)."""
    updated = dict(context)
    if sku:
        updated[FOCUS_KEY] = sku
        updated[SOURCE_KEY] = source
    else:
        updated.pop(FOCUS_KEY, None)
        updated.pop(SOURCE_KEY, None)
    return updated


def expire_brief_focus(context: Dict[str, Any], text: str) -> Dict[str, Any]:
    """Drop a focus that only came from the previous session once the customer moves on."""
    if context.get(SOURCE_KEY) == "brief" and not points_back(text):
        return with_focus(context, None)
    return context


def products_named(text: str) -> set[str]:
    """Catalog products whose name appears in ``text`` (a reply or a customer message)."""
    from vectoriis.agent.nodes.prefetch import _KIND_PREFIX, _fold as fold, _products
    folded = f" {fold(text)} "
    found = set()
    for item in _products():
        full = fold(item["name"])
        for term in {full, _KIND_PREFIX.sub("", full).strip()}:
            if len(term) >= 4 and f" {term} " in folded:
                found.add(item["sku"])
    return found


def last_proposed(state: Dict[str, Any]) -> Optional[str]:
    """The one product the assistant named in its last reply (what "cái đó", "giá bao nhiêu" refers to)."""
    for message in reversed(state.get("messages") or []):
        if getattr(message, "type", None) == "ai" and not getattr(message, "tool_calls", None):
            text = message.content if isinstance(message.content, str) else ""
            if not text.strip():
                continue
            named = products_named(text)
            return next(iter(named)) if len(named) == 1 else None
    return None


def display_focus(context: Dict[str, Any], reply: str) -> Optional[str]:
    """Product the chat UI shows as "being discussed": the focus, else the one product the reply names."""
    sku = context.get(FOCUS_KEY) or context.get("selected_sku")
    if isinstance(sku, str) and sku:
        return _parent_sku(sku)
    named = products_named(reply)
    return next(iter(named)) if len(named) == 1 else None
