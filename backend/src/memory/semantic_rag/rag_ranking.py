"""Ranking rules shared by retrieval and its tests (the `combo-x1` recipe).

Measured in runs/rag-20261116/ablation-gaps: enrich + active + xref_slots=1
reached R@5 98.3 and Full multi-hop@5 83.3 on the 60 BTC questions.
"""
import re
from typing import Any, Callable, Dict, List, Optional

KEEP = 5
SECTION_ID = re.compile(r"^[A-Z]{2,4}(?:-[A-Z0-9]+)+$")
SECTION_REF = re.compile(r"\b([A-Z]{2,4}-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b")
OLD_POLICY = re.compile(r"cũ|hết hiệu lực|het hieu luc|trước đây|truoc day|bản cũ|ban cu", re.IGNORECASE)


def section_id_of(doc: Dict[str, Any]) -> str:
    return str(doc.get("section_id") or doc.get("chunk_id") or "").split("#")[0]


def mentions_old_policy(query: str) -> bool:
    return bool(OLD_POLICY.search(query or ""))


def section_docs(docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Keep chunks that carry a section code such as FAQ-18; fall back to all."""
    sectioned = [doc for doc in docs if SECTION_ID.match(section_id_of(doc))]
    return sectioned or docs


def drop_expired(query: str, docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if mentions_old_policy(query):
        return docs
    kept = [doc for doc in docs if doc.get("visibility") != "expired"]
    return kept or docs


def keep_sections(docs: List[Dict[str, Any]], limit: int = KEEP) -> List[Dict[str, Any]]:
    """Keep `limit` distinct sections; chunks of one section are joined into one entry."""
    seen: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for doc in docs:
        sid = section_id_of(doc)
        if not sid:
            continue
        text = str(doc.get("embedding_text") or "").strip()
        if sid in seen:
            current = str(seen[sid].get("embedding_text") or "")
            if text and text not in current:
                seen[sid]["embedding_text"] = (current.rstrip() + "\n" + text).strip()
            continue
        if len(order) == limit:
            continue
        seen[sid] = dict(doc)
        order.append(sid)
    return [seen[sid] for sid in order]


def xref_slots(
    kept: List[Dict[str, Any]],
    fetch: Callable[[str], Optional[Dict[str, Any]]],
    slots: int = 1,
    limit: int = KEEP,
) -> List[Dict[str, Any]]:
    """Keep the first `limit - slots` sections; fill the last slots with sections
    cited by the top 3. `fetch(section_id)` returns a customer-visible payload or None."""
    if slots <= 0:
        return kept[:limit]
    base = kept[: limit - slots]
    have = {section_id_of(doc) for doc in base}
    refs: List[Dict[str, Any]] = []
    ref_ids: set = set()
    for doc in kept[:3]:
        for ref in doc.get("xrefs") or SECTION_REF.findall(doc.get("embedding_text") or ""):
            if ref in have or ref in ref_ids:
                continue
            found = fetch(ref)
            if found:
                ref_ids.add(ref)
                refs.append(found)
    return (base + refs[:slots] + kept[limit - slots:])[:limit]
