"""Shared benchmark/runtime ranking, clause retrieval and section merging.

The caller controls source collections and eligibility filters on every search.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Callable

KEEP = 5
RRF_K = 10
_SECTION_ID = re.compile(r"^[A-Z]{2,4}-[A-Z0-9-]+$")


def _chunk_id(hit: dict) -> str:
    return str(hit.get("section_id") or hit.get("chunk_id") or "").strip().split("#", 1)[0]


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _tfidf_order(query: str, docs: list[dict]) -> list[dict]:
    """Xếp lại các đoạn hybrid theo cosine TF-IDF với câu hỏi. Điểm hòa giữ thứ tự hybrid."""
    corpus = [_tokens(str(doc.get("embedding_text") or "")) for doc in docs]
    query_tokens = _tokens(query)
    count = len(docs)
    if not count or not query_tokens:
        return docs
    document_frequency = Counter()
    for tokens in corpus:
        document_frequency.update(set(tokens))

    def weight(tokens: list[str]) -> dict[str, float]:
        counts = Counter(tokens)
        total = len(tokens) or 1
        return {
            term: (seen / total) * (math.log((1 + count) / (1 + document_frequency.get(term, 0))) + 1)
            for term, seen in counts.items()
        }

    query_weight = weight(query_tokens)
    query_norm = math.sqrt(sum(value * value for value in query_weight.values())) or 1.0
    scored = []
    for index, tokens in enumerate(corpus):
        doc_weight = weight(tokens)
        dot = sum(query_weight.get(term, 0.0) * value for term, value in doc_weight.items())
        doc_norm = math.sqrt(sum(value * value for value in doc_weight.values())) or 1.0
        scored.append((-dot / (query_norm * doc_norm), index))
    scored.sort()
    return [docs[index] for _, index in scored]


def _rrf_order(query: str, docs: list[dict]) -> list[dict]:
    """Gộp thứ hạng đầu vào (cosine dense) với hạng TF-IDF; hòa giữ thứ tự đầu vào."""
    if len(docs) < 2:
        return docs
    tfidf_rank = {id(doc): rank for rank, doc in enumerate(_tfidf_order(query, docs))}
    scored = []
    for hybrid_rank, doc in enumerate(docs):
        score = (1 / (RRF_K + hybrid_rank)) + (1 / (RRF_K + tfidf_rank[id(doc)]))
        scored.append((-score, hybrid_rank, doc))
    scored.sort()
    return [doc for _, _, doc in scored]


def _section_docs(docs: list[dict]) -> list[dict]:
    """Bỏ chunk cả file. Nhãn chỉ tính mã mục dạng FAQ-18, NB-01, DT-OLD-01."""
    sectioned = [doc for doc in docs if _SECTION_ID.match(_chunk_id(doc))]
    return sectioned or docs


def _clauses(question: str) -> list[str]:
    """Tách tối đa 3 vế. Vế giá/size của giày được gắn ý định bảng size, phụ thu."""
    parts = [part.strip(" ?.") for part in re.split(r"\s+và\s+|,\s*", question)]
    parts = [part for part in parts if len(part) >= 12]
    if len(parts) < 2:
        return []
    queries = []
    shoe = re.search(r"giày|RunLite|size", question, re.IGNORECASE)
    for part in parts[:3]:
        extra = ""
        if shoe and re.search(r"size|giá|phụ thu", part, re.IGNORECASE):
            extra = " bảng size phụ thu"
        queries.append((part + extra).strip())
    return queries


def _interleave(groups: list[list[dict]], per_group: int = 3) -> list[dict]:
    """Xen kẽ top của từng truy vấn con để mỗi vế còn đại diện."""
    merged = []
    for rank in range(per_group):
        for group in groups:
            if rank < len(group):
                merged.append(group[rank])
    return merged


def _kept(docs: list[dict], limit: int = KEEP) -> list[dict]:
    """Giữ 5 mã mục. Đoạn trùng mã được nối text, vẫn một id."""
    seen: dict[str, dict] = {}
    order: list[str] = []
    for doc in docs:
        chunk_id = _chunk_id(doc)
        if not chunk_id:
            continue
        text = str(doc.get("embedding_text") or "").strip()
        if chunk_id in seen:
            current = str(seen[chunk_id].get("embedding_text") or "")
            if text and text not in current:
                seen[chunk_id]["embedding_text"] = (current.rstrip() + "\n" + text).strip()
            continue
        if len(order) == limit:
            continue
        seen[chunk_id] = dict(doc)
        order.append(chunk_id)
    return [seen[chunk_id] for chunk_id in order]


def retrieve_sections(
    query: str,
    search: Callable[[str, int], list[dict]],
    k: int = KEEP,
    candidates: int = 12,
) -> list[dict]:
    """Retrieve the full question and up to three clauses with the same search policy."""
    main = search(query, max(candidates, k))
    clauses = _clauses(query)
    if len(clauses) >= 2:
        groups = [search(clause, 6) for clause in clauses]
        ordered = _interleave(groups, 3) + main
    else:
        ordered = main
    return _kept(ordered, limit=k)
