"""Keep conversational forms of address out of stored honorifics."""
from __future__ import annotations


def stored_honorific(honorific: str | None) -> str | None:
    title = honorific.strip() if isinstance(honorific, str) else ""
    return title if title and title.casefold() not in {"mình", "minh"} else None
