"""Hạng RRF, tách vế và nối đoạn trùng mã. Không gọi Qdrant hay model."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "BTC-cap-nhat-11-2026" / "eval" / "run_rag_eval.py"


def _load():
    spec = importlib.util.spec_from_file_location("run_rag_eval", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_rrf_keeps_hybrid_first_inside_top_5_when_tfidf_ranks_it_last():
    rag = _load()
    docs = [
        {"chunk_id": f"DT-{index:02d}", "embedding_text": "alpha"}
        for index in range(1, 13)
    ]
    docs[0]["embedding_text"] = "zzzz"
    ordered = rag._rrf_order("alpha", docs)
    assert docs[0] in ordered[:5]


def test_clauses_split_three_parts():
    rag = _load()
    parts = rag._clauses("Khách mua Karofi tháng bảy, máy hỏng bo mạch, bảo hành còn bao lâu nữa")
    assert len(parts) == 3


def test_kept_joins_text_of_same_section_into_one_id():
    rag = _load()
    kept = rag._kept([
        {"chunk_id": "DT-01", "embedding_text": "gia 100"},
        {"chunk_id": "DT-01", "embedding_text": "phi 30"},
        {"chunk_id": "DT-02", "embedding_text": "ship"},
    ])
    assert [doc["chunk_id"] for doc in kept] == ["DT-01", "DT-02"]
    assert "gia 100" in kept[0]["embedding_text"]
    assert "phi 30" in kept[0]["embedding_text"]


def test_chat_clients_exclude_gemini_and_groq(monkeypatch):
    from types import SimpleNamespace

    class Client:
        def bind(self, **kwargs):
            return kwargs

    monkeypatch.setitem(sys.modules, "src.config", SimpleNamespace(
        deepseek_llm=Client(), openai_llm=Client(), llm=Client(), groq_llm=Client()))
    assert _load()._llm_clients() == [
        {"max_tokens": 300}, {"max_tokens": 300}]


def test_ablation_mrr_excludes_queries_without_relevance_and_uses_top5():
    spec = importlib.util.spec_from_file_location("rag_ablation", ROOT / "scripts/development/rag_ablation.py")
    ablation = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ablation)
    questions = [
        {"qid": "a", "type": "multi_hop", "relevant_chunk_ids": ["DT-01", "DT-02"]},
        {"qid": "b", "type": "single", "relevant_chunk_ids": ["BH-01"]},
        {"qid": "c", "type": "unanswerable", "relevant_chunk_ids": []},
    ]
    rows = {
        "a": {"retrieved_chunk_ids": ["WRONG", "DT-01", "DT-02"]},
        "b": {"retrieved_chunk_ids": ["WRONG"] * 5 + ["BH-01"]},
        "c": {"retrieved_chunk_ids": []},
    }
    result = ablation.score(questions, rows)
    assert result["mrr_denominator"] == 2
    assert result["mrr_at_5"] == 0.25
    assert result["rag"]["recall@3"] == 50.0
    assert result["rag"]["multi_hop_full_recall@3"] == 100.0
    assert result["rag"]["abstain_rate_unanswerable"] is None
