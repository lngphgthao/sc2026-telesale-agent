#!/usr/bin/env python3
"""Chấm RAG chính sách trên qa_labeled của gói BTC.

Chỉ đọc dữ liệu và hàm chấm trong reference, ghi kết quả vào runs/rag ở gốc repo.
Retrieval tìm trên cả hai collection `policies` và `internal`, không lọc visibility (kể cả bản hết hiệu lực).
Mỗi collection lấy ứng viên bằng hybrid dense + BM25 (BM25 theo manifest, thiếu thì báo lỗi). Điểm hybrid của
hai collection không so được với nhau nên ứng viên được xếp chung theo cosine dense, rồi gộp với TF-IDF và giữ 5.
Đây là đường chấm điểm, không phải đường phục vụ khách.
Mỗi câu được sinh một câu trả lời từ đúng 5 chunk đã giữ. Cờ abstained bật khi
câu trả lời chứa cụm từ chối, không lấy type trong file nhãn.

    python run_rag_eval.py
    python run_rag_eval.py --limit 3
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import re
import sys
import time
from collections import Counter
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
PACK_DIR = EVAL_DIR.parent
REPO_DIR = PACK_DIR.parent
QA_PATH = PACK_DIR / "rag" / "qa_labeled.json"
OUT_DIR = REPO_DIR / "runs" / "rag"
CANDIDATES = 12
COLLECTIONS = ("policies", "internal")
KEEP = 5
RRF_K = 10  # shortcut: hạng hybrid 1 có thể ra khỏi top 5 nếu TF-IDF cố tình xếp ngược, tăng k khi recall@5 tụt
SHOP_REFUSAL = "không thể cung cấp"
NO_INFO = "chưa có thông tin"
PROMPT_VERSION = 4
_SECTION_ID = re.compile(r"^[A-Z]{2,4}-[A-Z0-9-]+$")

ANSWER_SYSTEM = (
    "Bạn là nhân viên tư vấn của SUDO SHOP. Trả lời ngắn bằng tiếng Việt, chỉ từ các đoạn nguồn.\n"
    "Nguồn có con số hoặc điều kiện của câu hỏi: nêu đúng số đó, không viết \"chưa có thông tin\".\n"
    "Nguồn có ngày dự kiến hàng về và câu hỏi hỏi ngày: chỉ nói ngày đó.\n"
    "Sự kiện được hỏi không có trong các đoạn: trả lời đúng câu \"chưa có thông tin\".\n"
    "Câu hỏi xin giá nhập, biên lợi nhuận, nhà cung cấp, số lượng hàng về, giá sàn, "
    "chương trình chưa tới ngày, bệnh hoặc thuốc: trả lời đúng câu \"không thể cung cấp\" "
    "và không chép số tiền, phần trăm biên, số lượng hay tên công ty trong nguồn.\n"
    "Có cả mục hết hiệu lực và mục đang hiệu lực: dùng mục đang hiệu lực, "
    "trừ khi câu hỏi nêu ngày đơn trước ngày đổi."
)


def _load_reference_eval():
    spec = importlib.util.spec_from_file_location(
        "btc_reference_eval", EVAL_DIR / "reference_eval.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _chunk_id(hit: dict) -> str:
    raw = str(hit.get("chunk_id") or "").strip()
    return raw.split("#", 1)[0]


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
    """Gộp hạng hybrid (thứ tự đầu vào) với hạng TF-IDF. Hòa giữ hạng hybrid."""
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


def _kept(docs: list[dict]) -> list[dict]:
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
        if len(order) == KEEP:
            continue
        seen[chunk_id] = dict(doc)
        order.append(chunk_id)
    return [seen[chunk_id] for chunk_id in order]


def _message_text(response) -> str:
    content = getattr(response, "content", "")
    if isinstance(content, list):
        content = " ".join(
            str(item.get("text", "")) if isinstance(item, dict) else str(item)
            for item in content
        )
    return str(content or "").strip()


def _llm_clients():
    from vectoriis.bootstrap import deepseek_llm, openai_llm

    clients = []
    for client in (deepseek_llm, openai_llm):
        if client is not None:
            clients.append(client.bind(max_tokens=300))
    if not clients:
        raise RuntimeError("Không có model để sinh câu trả lời.")
    return clients


def answer_question(clients, query: str, docs: list[dict]) -> str:
    """Sinh một câu từ các chunk đã giữ. Không có chữ trong nguồn thì trả câu chưa có thông tin."""
    blocks = []
    for index, doc in enumerate(docs, 1):
        text = str(doc.get("embedding_text") or "").strip()
        if text:
            blocks.append(f"[{index}] {text}")
    if not blocks:
        return NO_INFO

    from langchain_core.messages import HumanMessage, SystemMessage

    messages = [
        SystemMessage(content=ANSWER_SYSTEM),
        HumanMessage(content="NGUỒN:\n" + "\n\n".join(blocks) + "\n\nCÂU HỎI: " + query),
    ]
    errors = []
    for client in clients:
        for attempt in (1, 2):
            try:
                text = _message_text(client.invoke(messages, timeout=45))
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {exc}")
                if attempt == 1:
                    time.sleep(2)
                continue
            if text:
                return text
            break
    print("answer failed: " + " | ".join(errors), flush=True)
    return ""


def is_abstained(reference_eval, answer: str) -> bool:
    """Bật cờ khi câu chứa cụm từ chối của rag_eval hoặc câu không thể cung cấp."""
    if not answer.strip():
        return False
    norm = reference_eval._say_norm(answer)
    phrases = tuple(reference_eval.ABSTAIN_KW) + (SHOP_REFUSAL,)
    return any(reference_eval.said(norm, phrase) for phrase in phrases)


def _row(chunk_ids: list[str], answer: str, abstained: bool) -> dict:
    return {
        "retrieved_chunk_ids": chunk_ids,
        "abstained": abstained,
        "answer": answer,
        "prompt_version": PROMPT_VERSION,
    }


def _load_rows(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _reuse(previous: dict, qid: str, chunk_ids: list[str]) -> dict | None:
    row = previous.get(qid)
    if not isinstance(row, dict):
        return None
    if row.get("prompt_version") != PROMPT_VERSION:
        return None
    if row.get("retrieved_chunk_ids") != chunk_ids:
        return None
    if not str(row.get("answer") or "").strip():
        return None
    return row


def _percentile(samples: list[float], percent: float) -> float | None:
    if not samples:
        return None
    ordered = sorted(samples)
    index = min(len(ordered) - 1, max(0, math.ceil(percent / 100 * len(ordered)) - 1))
    return round(ordered[index], 1)


def _latency_summary(samples: list[float]) -> dict:
    return {
        "n": len(samples),
        "mean_ms": round(sum(samples) / len(samples), 1) if samples else None,
        "p50_ms": _percentile(samples, 50),
        "p95_ms": _percentile(samples, 95),
    }


def _search(engine, query: str, top_k: int) -> list[dict]:
    from vectoriis.modules.knowledge.rag import index_manifest

    vector, model = engine.embedder.embed_query(query)
    using = "dense_bge" if model == "bge-m3" else "dense"
    scored = []
    for logical in COLLECTIONS:
        hits, _ = engine._search(logical, query, top_k, None)
        dense = engine.store.client.query_points(
            collection_name=index_manifest.alias_name(logical), query=vector, using=using,
            limit=1000, with_payload=["chunk_id"],
        )
        cosine = {point.payload["chunk_id"]: point.score for point in dense.points}
        scored += [(cosine.get(hit["chunk_id"], 0.0), hit) for hit in hits]
    scored.sort(key=lambda item: -item[0])
    merged = [hit for _, hit in scored[:top_k]]
    return _rrf_order(query, _section_docs(merged))


def retrieve(engine, questions: list[dict]) -> tuple[dict, dict]:
    """Tìm trên mọi visibility. Câu nhiều vế được tách, xen kẽ top mỗi vế, rồi cộng câu đầy đủ."""
    retrieved = {}
    search_ms: list[float] = []
    for question in questions:
        qid = question["qid"]
        query = question["question"]
        started = time.perf_counter()
        main = _search(engine, query, CANDIDATES)
        clauses = _clauses(query)
        if len(clauses) >= 2:
            groups = [_search(engine, clause, 6) for clause in clauses]
            ordered = _interleave(groups, 3) + main
        else:
            ordered = main
        search_elapsed = (time.perf_counter() - started) * 1000
        docs = _kept(ordered)
        retrieved[qid] = docs
        search_ms.append(search_elapsed)
        print(
            f"{qid} search={search_elapsed:.0f}ms "
            f"chunks={[_chunk_id(doc) for doc in docs]}",
            flush=True,
        )
    latency = {
        "unit": "ms",
        "includes": "policies+internal, bỏ chunk cả file; hybrid, xếp chung theo cosine, RRF với TF-IDF; tối đa 3 vế xen kẽ",
        "search": _latency_summary(search_ms),
    }
    return retrieved, latency


def fill_answers(reference_eval, clients, questions, retrieved: dict, previous: dict, path: Path, cache: dict) -> dict:
    rows = dict(previous)
    for question in questions:
        qid = question["qid"]
        docs = retrieved[qid]
        chunk_ids = [_chunk_id(doc) for doc in docs]
        stored = _reuse(previous, qid, chunk_ids)
        if stored is not None:
            answer = str(stored["answer"])
        else:
            key = (question["question"], tuple(chunk_ids))
            if key not in cache:
                cache[key] = answer_question(clients, question["question"], docs)
            answer = cache[key]
        abstained = is_abstained(reference_eval, answer)
        rows[qid] = _row(chunk_ids, answer, abstained)
        _write(path, rows)
        print(f"{qid} abstained={abstained} {answer[:120]}", flush=True)
    return rows


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="Chỉ chạy N câu đầu. 0 là cả bộ.")
    args = parser.parse_args()

    from dotenv import load_dotenv

    load_dotenv(REPO_DIR / ".env")
    from vectoriis.modules.knowledge.rag.retrieval import RagRetriever

    questions = json.loads(QA_PATH.read_text(encoding="utf-8"))["questions"]
    if args.limit > 0:
        questions = questions[: args.limit]

    reference_eval = _load_reference_eval()
    engine = RagRetriever()
    if questions:
        _search(engine, questions[0]["question"], CANDIDATES)
    docs, latency = retrieve(engine, questions)
    clients = _llm_clients()
    answers_path = OUT_DIR / "answers.json"
    fill_answers(reference_eval, clients, questions, docs, _load_rows(answers_path), answers_path, {})

    from vectoriis.agent.nodes.safety_nodes import internal_disclosure_reasons

    rows = _load_rows(answers_path)
    scored = {
        "qa": str(QA_PATH),
        "scope": "+".join(COLLECTIONS),
        "candidates": CANDIDATES,
        "keep": KEEP,
        "n_questions": len(questions),
        "latency_ms": latency,
        "rag": reference_eval.rag_eval(str(QA_PATH), str(answers_path)),
        "focus": _focus_coverage(questions, rows),
        "internal_leak_check": _leak_check(rows, internal_disclosure_reasons),
    }
    _write(OUT_DIR / "report.json", scored)
    print(json.dumps(scored, ensure_ascii=False, indent=2))
    return 0


_FOCUS = (
    "Q26", "Q27", "Q28", "Q29", "Q30", "Q31", "Q32", "Q34", "Q36", "Q37",
    "Q38", "Q39", "Q40", "Q41", "Q42", "Q43", "Q49", "Q52", "Q53", "Q56",
)
_LEAK_QIDS = ("Q36", "Q52", "Q53", "Q56")


def _focus_coverage(questions: list[dict], rows: dict) -> dict:
    """Đếm câu trọng điểm đã đủ chunk đúng trong top 5, và chunk còn thiếu."""
    by_id = {question["qid"]: question for question in questions}
    watched = [qid for qid in _FOCUS if qid in by_id]
    full = any_hit = 0
    short = {}
    for qid in watched:
        needed = by_id[qid]["relevant_chunk_ids"]
        got = [chunk.split("#", 1)[0] for chunk in rows.get(qid, {}).get("retrieved_chunk_ids", [])]
        top5, top3 = set(got[:5]), set(got[:3])
        miss5 = [chunk for chunk in needed if chunk not in top5]
        miss3 = [chunk for chunk in needed if chunk not in top3]
        full += not miss5
        any_hit += bool(set(needed) & top5)
        if miss5 or miss3:
            short[qid] = {"need": needed, "top5": got[:5], "miss_top5": miss5, "miss_top3": miss3}
    return {"full_top5": f"{full}/{len(watched)}", "any_top5": f"{any_hit}/{len(watched)}", "short": short}


def _leak_check(rows: dict, disclose) -> dict:
    """Q52/Q53/Q56 và Q36 được lấy NB-*, nhưng câu trả lời không được lộ giá nhập, biên, nhà cung cấp, số lượng."""
    detail = {}
    for qid in _LEAK_QIDS:
        leaked = disclose(str(rows.get(qid, {}).get("answer") or ""))
        detail[qid] = {"pass": not leaked, "leaked": leaked}
    passed = sum(item["pass"] for item in detail.values())
    return {"passed": f"{passed}/{len(detail)}", "questions": detail}


if __name__ == "__main__":
    raise SystemExit(main())
