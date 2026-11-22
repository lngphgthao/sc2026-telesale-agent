"""Sweep the `combo-x1` pool size on the production retrieval path; never changes production.

Two retrieval paths are scored for every pool:

* ``customer``: ``RagRetriever.retrieve_policies`` exactly as ``policy.lookup`` calls it
  (customer-visible ``policies`` collection only).
* ``knowledge``: the same ranking over ``policies`` + ``internal`` merged. This is the agent's
  whole knowledge base, used only to report Recall@k on all 60 BTC questions. The customer
  path still never reads ``internal``.

Scoring uses ``rag_eval`` from ``BTC-cap-nhat-11-2026/eval/reference_eval.py`` unchanged.

Usage (Qdrant running, from the repo root):
    python scripts/development/rag_pool_sweep.py --pools 10 15 20 30 --out runs/rag-<date>/pool-sweep
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
QA = ROOT / "BTC-cap-nhat-11-2026" / "rag" / "qa_labeled.json"
REFERENCE_EVAL = ROOT / "BTC-cap-nhat-11-2026" / "eval" / "reference_eval.py"


def load_rag_eval() -> Callable[[Path, Path], Dict[str, Any]]:
    spec = importlib.util.spec_from_file_location("reference_eval", REFERENCE_EVAL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.rag_eval


def retrieve_for_eval(retriever: Any, query: str, pool: int, k: int = 5) -> List[str]:
    """combo-x1 ranking over `policies` (customer filter) and `internal` (unfiltered), merged.

    Each collection returns its own RRF scores; both are rank-based, so they are merged by score.
    """
    from src.memory.semantic_rag import index_manifest
    from src.memory.semantic_rag.rag_ranking import drop_expired, keep_sections, section_docs, section_id_of, xref_slots
    from src.memory.semantic_rag.retrieval import policy_filter
    from qdrant_client import models

    customer, _ = retriever._search("policies", query, pool, policy_filter(query, None))
    internal, _ = retriever._search("internal", query, pool, models.Filter())
    docs = sorted(customer + internal, key=lambda doc: doc.get("_score") or 0.0, reverse=True)
    docs = drop_expired(query, section_docs(docs))
    kept = keep_sections(docs, k)

    def fetch(section_id: str) -> Optional[Dict[str, Any]]:
        found = retriever._policy_section(section_id, query=query)
        if found:
            return found
        rows = retriever.store.payloads_by_field(index_manifest.alias_name("internal"), "section_id", section_id, limit=4)
        return dict(rows[0]) if rows else None

    final = xref_slots(kept, fetch, slots=1, limit=k) if kept else []
    return [section_id_of(doc) for doc in final]


def percentile(values: List[float], q: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return round(ordered[index], 1)


def run(pools: List[int], out: Path) -> Dict[str, Any]:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    from src.memory.semantic_rag.retrieval import RagRetriever
    from src.memory.semantic_rag.sources import policy_records
    from src.services.embedding_guard import default_embedder

    rag_eval = load_rag_eval()
    questions = json.loads(QA.read_text(encoding="utf-8"))["questions"]
    customer_ids = {record["payload"]["section_id"] for record in policy_records()["policies"]}
    customer_qids = {q["qid"] for q in questions if q["relevant_chunk_ids"] and set(q["relevant_chunk_ids"]) <= customer_ids}
    retriever = RagRetriever(embedder=default_embedder(interactive=False))

    # Embed every question once so the timings below measure search + ranking only.
    for q in questions:
        retriever.embedder.embed_query(q["question"])

    out.mkdir(parents=True, exist_ok=True)
    summary: Dict[str, Any] = {"n_questions": len(questions), "n_customer": len(customer_qids), "pools": {}}
    for pool in pools:
        customer: Dict[str, Any] = {}
        knowledge: Dict[str, Any] = {}
        timings: List[float] = []
        degraded = 0
        for q in questions:
            started = time.perf_counter()
            result = retriever.retrieve_policies(q["question"], pool=pool)
            timings.append((time.perf_counter() - started) * 1000)
            degraded += bool(result["degraded"])
            customer[q["qid"]] = {"retrieved_chunk_ids": [item["id"] for item in result["retrieved"]], "abstained": False, "answer": ""}
            knowledge[q["qid"]] = {"retrieved_chunk_ids": retrieve_for_eval(retriever, q["question"], pool), "abstained": False, "answer": ""}

        target = out / f"p{pool}"
        target.mkdir(exist_ok=True)
        subset = {qid: row for qid, row in customer.items() if qid in customer_qids}
        files = {"customer": customer, "customer46": subset, "knowledge": knowledge}
        scores: Dict[str, Any] = {}
        for name, rows in files.items():
            path = target / f"rag_results_{name}.json"
            path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
            report = rag_eval(QA, path)
            scores[name] = {key: report[key] for key in ("recall@3", "recall@5", "multi_hop_full_recall@3", "multi_hop_full_recall@5")}
            scores[name]["by_type_recall@5"] = report["by_type_recall@5"]
        scores["latency_ms"] = {"p50": percentile(timings, 0.5), "p95": percentile(timings, 0.95),
                                "mean": round(statistics.mean(timings), 1)}
        scores["degraded"] = degraded
        summary["pools"][pool] = scores
        print(f"pool={pool:>3}  customer46 R@3={scores['customer46']['recall@3']} R@5={scores['customer46']['recall@5']} "
              f"FMH@5={scores['customer46']['multi_hop_full_recall@5']}  knowledge R@3={scores['knowledge']['recall@3']} "
              f"R@5={scores['knowledge']['recall@5']} FMH@5={scores['knowledge']['multi_hop_full_recall@5']}  "
              f"p95={scores['latency_ms']['p95']}ms degraded={degraded}")
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pools", type=int, nargs="+", default=[10, 15, 20, 30])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    run(args.pools, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
