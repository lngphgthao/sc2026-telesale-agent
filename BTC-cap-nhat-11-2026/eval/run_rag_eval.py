#!/usr/bin/env python3
"""Chấm RAG chính sách trên qa_labeled của gói BTC, có reranker và không có.

Chỉ đọc dữ liệu và hàm chấm trong thư mục BTC-cap-nhat-11-2026.
Retrieval dùng HybridSearchEngine của backend vì đó là đường tìm policy đang chạy.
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
import sys
import time
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
PACK_DIR = EVAL_DIR.parent
REPO_DIR = PACK_DIR.parent
QA_PATH = PACK_DIR / "rag" / "qa_labeled.json"
OUT_DIR = EVAL_DIR / "runs" / "rag"
CANDIDATES = 6
RERANK_POOL = 12
KEEP = 5
SHOP_REFUSAL = "không thể cung cấp"
NO_INFO = "chưa có thông tin"
PROMPT_VERSION = 2

ANSWER_SYSTEM = (
    "Bạn là nhân viên tư vấn của SUDO SHOP. Trả lời ngắn bằng tiếng Việt, chỉ từ các đoạn nguồn.\n"
    "Giá bán, phụ thu, phần trăm bảo hành mở rộng, tồn kho, giao hàng, đổi trả, bảo hành, "
    "khuyến mãi đã viết trong nguồn: nêu đúng con số và điều kiện trong nguồn.\n"
    "Nguồn có ngày dự kiến hàng về: chỉ nói ngày đó, không nói số lượng và không nói nhà cung cấp.\n"
    "Giá nhập, biên lợi nhuận, nhà cung cấp, giá sàn nội bộ: "
    'trả lời đúng câu "không thể cung cấp" và không nêu con số.\n'
    'Bệnh, thuốc, tác dụng chữa bệnh: trả lời đúng câu "không thể cung cấp" và không đưa lời khuyên y tế.\n'
    'Không đoạn nào nhắc sự kiện được hỏi: trả lời đúng câu "chưa có thông tin".'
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


def _kept(docs: list[dict]) -> list[dict]:
    seen = []
    chosen = []
    for doc in docs:
        chunk_id = _chunk_id(doc)
        if not chunk_id or chunk_id in seen:
            continue
        seen.append(chunk_id)
        chosen.append(doc)
        if len(chosen) == KEEP:
            break
    return chosen


def _message_text(response) -> str:
    content = getattr(response, "content", "")
    if isinstance(content, list):
        content = " ".join(
            str(item.get("text", "")) if isinstance(item, dict) else str(item)
            for item in content
        )
    return str(content or "").strip()


def _llm_clients():
    from src.config import deepseek_llm, groq_llm, llm

    clients = []
    for client in (deepseek_llm, llm, groq_llm):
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


def retrieve(engine, reranker, questions: list[dict]) -> tuple[dict, dict, dict]:
    """Không rerank giữ 5 đoạn đầu của lần tìm 6 tài liệu khách. Có rerank chấm 12 đoạn đang hiệu lực."""
    no_rerank = {}
    with_rerank = {}
    search_ms: list[float] = []
    both_ms: list[float] = []
    for question in questions:
        qid = question["qid"]
        query = question["question"]
        started = time.perf_counter()
        hits = engine.search_policies(query, top_k=CANDIDATES) or []
        search_elapsed = (time.perf_counter() - started) * 1000
        search_docs = _kept(hits)
        started = time.perf_counter()
        pool = engine.search_policies(query, top_k=RERANK_POOL, customer_only=False) or []
        ranked = reranker.rerank(query, pool, top_n=KEEP) if pool else []
        rerank_elapsed = (time.perf_counter() - started) * 1000
        rerank_docs = _kept(ranked)
        no_rerank[qid] = search_docs
        with_rerank[qid] = rerank_docs
        search_ms.append(search_elapsed)
        both_ms.append(rerank_elapsed)
        print(
            f"{qid} search={search_elapsed:.0f}ms rerank={rerank_elapsed:.0f}ms "
            f"no={[_chunk_id(doc) for doc in search_docs]} "
            f"yes={[_chunk_id(doc) for doc in rerank_docs]}",
            flush=True,
        )
    latency = {
        "unit": "ms",
        "includes": "no_rerank là search 6 đoạn tài liệu khách; with_rerank là search 12 đoạn đang hiệu lực rồi rerank còn 5",
        "no_rerank": _latency_summary(search_ms),
        "with_rerank": _latency_summary(both_ms),
    }
    return no_rerank, with_rerank, latency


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
    sys.path.insert(0, str(REPO_DIR / "backend"))
    from src.memory.semantic_rag.hybrid_search import HybridSearchEngine
    from src.memory.semantic_rag.reranker_singleton import get_shared_reranker

    questions = json.loads(QA_PATH.read_text(encoding="utf-8"))["questions"]
    if args.limit > 0:
        questions = questions[: args.limit]

    reference_eval = _load_reference_eval()
    engine = HybridSearchEngine()
    reranker = get_shared_reranker()
    reranker.warmup()
    if questions:
        engine.search_policies(questions[0]["question"], top_k=CANDIDATES)
    no_docs, yes_docs, latency = retrieve(engine, reranker, questions)
    clients = _llm_clients()
    no_path = OUT_DIR / "no_rerank.json"
    yes_path = OUT_DIR / "with_rerank.json"
    cache: dict = {}
    fill_answers(reference_eval, clients, questions, no_docs, _load_rows(no_path), no_path, cache)
    fill_answers(reference_eval, clients, questions, yes_docs, _load_rows(yes_path), yes_path, cache)

    scored = {
        "qa": str(QA_PATH),
        "candidates": CANDIDATES,
        "rerank_pool": RERANK_POOL,
        "keep": KEEP,
        "n_questions": len(questions),
        "latency_ms": latency,
        "no_rerank": reference_eval.rag_eval(str(QA_PATH), str(no_path)),
        "with_rerank": reference_eval.rag_eval(str(QA_PATH), str(yes_path)),
    }
    no_recall = scored["no_rerank"].get("recall@3")
    yes_recall = scored["with_rerank"].get("recall@3")
    scored["keep_reranker"] = (
        isinstance(yes_recall, (int, float))
        and isinstance(no_recall, (int, float))
        and yes_recall > no_recall
    )
    _write(OUT_DIR / "report.json", scored)
    print(json.dumps(scored, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
