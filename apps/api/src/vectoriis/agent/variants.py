"""Size and colour the customer stated, and the catalog variant they pick out.

The planner does not always call memory.write for these, and an order placed on a later call
then went to the parent SKU at the wrong price. Both are read from the customer's own words.
"""
from __future__ import annotations

import re
from typing import Iterable

_SIZE = re.compile(r"\b(?:size|sz|cỡ)\s*(?:số\s*)?(\d{2}|xxl|xl|xs|s|m|l)(?![\wÀ-ỹ])", re.I)
_COLORS = {"xám": "xam", "xam": "xam", "đen": "den", "den": "den", "trắng": "trang", "trang": "trang",
           "navy": "navy", "be": "be"}
_COLOR = re.compile(r"\b(?:màu|mau)\s+(?:xanh\s+)?(" + "|".join(_COLORS) + r")(?![\wÀ-ỹ])", re.I)
_REFUSED = re.compile(r"(?:không|ko|đừng|chưa)\s+(?:\w+\s+){0,2}$", re.I)


def stated_variant(text: str) -> dict[str, str]:
    """Last size and colour stated. A question ("còn màu đen không?") or a refusal states nothing."""
    found: dict[str, str] = {}
    for sentence in re.split(r"(?<=[.!?\n])", text or ""):
        if sentence.rstrip().endswith("?"):
            continue
        for key, pattern in (("size", _SIZE), ("color", _COLOR)):
            for match in pattern.finditer(sentence):
                if _REFUSED.search(sentence[:match.start()]):
                    continue
                value = match.group(1)
                found[key] = _COLORS[value.lower()] if key == "color" else value.upper()
    return found


def known_variant(texts: Iterable[str], slots: dict, profile: dict) -> dict[str, str]:
    """Saved profile first, then this call's slots, then the customer's messages (latest wins)."""
    known: dict[str, str] = {}
    for key in ("size", "color"):
        slot = (slots or {}).get(key) or {}
        value = slot.get("value") if slot.get("status") == "active" else (profile or {}).get(key)
        if value not in (None, ""):
            known[key] = str(value)
    for text in texts:
        known.update(stated_variant(text))
    return known


def matching_variant(product: dict, known: dict) -> dict | None:
    """The single variant matching every attribute this product varies by, else None."""
    variants = (product or {}).get("variants") or []
    wanted = {}
    for key in ("size", "color"):
        if any(item.get(key) is not None for item in variants):
            if not known.get(key):
                return None
            wanted[key] = str(known[key]).casefold()
    matches = [item for item in variants
               if all(str(item.get(key)).casefold() == value for key, value in wanted.items())]
    return matches[0] if wanted and len(matches) == 1 else None
