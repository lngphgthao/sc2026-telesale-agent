"""Build the numbers shown on the web "Đánh giá" page from real run artifacts.

Usage (repo root):
  python reference/eval/reference_eval.py --scenarios <golden> --trace <run>/full.jsonl \
      --baseline <run>/baseline.jsonl --out <run>/reference_report.json
  python -m vectoriis_eval.export_eval_summary --run runs/r1-1127
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from vectoriis.paths import REPO_ROOT as ROOT
OUT = ROOT / "apps/web/src/features/evaluation/data/eval-summary.json"

# deepseek-flash, USD per 1M tokens, peak rates. Source: api-docs.deepseek.com/quick_start/pricing
PRICE = {"cache_hit": 0.006, "cache_miss": 0.3, "output": 1.2, "checked_on": "2026-11-27"}
# Retrieval benchmark recorded on 2026-11-23 (docs/rag-implementation.md at commit 1e66e1f); not rerun.
RAG = {"recall_at_3": 89.8, "recall_at_5": 96.6, "questions": 60, "measured_on": "2026-11-23", "rerun": False}


ASR_RESULTS = ROOT / "docs/ASR_RESULTS.json"


def asr_summary() -> dict | None:
    """WER and CER of the BTC export, read from the published ASR evidence (docs/ASR_RESULTS.json).

    Entity accuracy is one combined figure there, not split into phone and money, so it is not exported:
    the page keeps those two tiles at "not measured" rather than put a combined number under a split label."""
    if not ASR_RESULTS.exists():
        return None
    block = json.loads(ASR_RESULTS.read_text(encoding="utf-8"))["results"]["BTC_metrics"]
    return {"wer": block["WER"], "cer": block["CER"], "dialogues": block["n_dialogues"], "source": "docs/ASR_RESULTS.json"}


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def percentile(values: list[float], p: int) -> int | None:
    values = sorted(values)
    return round(values[max(0, (p * len(values) + 99) // 100 - 1)]) if values else None


def metrics(block: dict) -> dict:
    return {"rqr": block["repeat_question_rate"]["value"], "ccr": block["context_carryover_rate"]["value"],
            "tsr": block["task_success_rate"]["value"], "hr": block["hallucination_rate"]["value"],
            "hr_price": block["hallucination_rate"]["price_promo_only"]["value"]}


def run_identity(run: Path) -> dict:
    """Commit and date from the run manifest; a run recovered from the database has none, so keep
    what the previous export of the same run recorded."""
    manifest = run / "full.run.json"
    if manifest.exists():
        data = json.loads(manifest.read_text(encoding="utf-8"))
        return {"code_revision": data["code_revision"], "date": data["started_at"][:10]}
    previous = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if previous.get("run") != run.name:
        raise SystemExit(f"{run.name} has no full.run.json and no earlier export to take commit and date from")
    return {key: previous[key] for key in ("code_revision", "date")}


def tool_accuracy(path: Path, run: Path) -> dict | None:
    """Human-labelled tool metrics, only when they were computed on this run's trace."""
    if not path.exists():
        return None
    report = json.loads(path.read_text(encoding="utf-8"))
    if report["trace_sha256"] != hashlib.sha256((run / "full.jsonl").read_bytes()).hexdigest():
        raise SystemExit(f"{path} was computed on a different trace than {run.name}")
    block = report["tool_calls"]
    percent = lambda key: round(block[key] * 100, 1)
    return {"precision": percent("precision"), "recall": percent("recall"), "f1": percent("f1"),
            "parameter_match": percent("parameter_exact_match"), "labeled_turns": block["labeled_turns"],
            "total_turns": block["labeled_turns"] + block["unlabeled_turns"]}


def summarize(run: Path, tools: Path) -> dict:
    report = json.loads((run / "reference_report.json").read_text(encoding="utf-8"))
    identity = run_identity(run)
    rows = read_jsonl(run / "full.jsonl")
    spoken = [row for row in rows if row.get("customer_text")]
    turns = [d["evidence"] for d in read_jsonl(run / "full.diagnostics.jsonl") if d.get("category") == "execution"]
    answered = [t["marks_ms"]["first_answer"] for t in turns if (t.get("marks_ms") or {}).get("first_answer")]
    tokens_in = cache = tokens_out = 0
    for turn in turns:
        for event in turn.get("provider_events") or []:
            usage = event.get("usage") or {}
            tokens_in += usage.get("input_tokens", 0)
            tokens_out += usage.get("output_tokens", 0)
            cache += (usage.get("input_token_details") or {}).get("cache_read", 0)
    answer = {"answer_p50": percentile(answered, 50), "answer_p95": percentile(answered, 95)}
    if not answered and OUT.exists():
        # A recovered trace lost this timing mark: keep what was measured from the original run.
        previous = json.loads(OUT.read_text(encoding="utf-8"))
        if previous.get("run") == run.name:
            answer = {key: previous["latency_ms"][key] for key in answer}
    calls = len({(row["scenario_id"], row["call"]) for row in rows})
    cost = ((tokens_in - cache) * PRICE["cache_miss"] + cache * PRICE["cache_hit"] + tokens_out * PRICE["output"]) / 1e6
    system = report["system"]
    return {
        "run": run.name, **identity, "tool_calls": tool_accuracy(tools, run),
        "scenarios": report["n_scenarios"], "calls": calls, "turns": len(rows), "customer_turns": len(spoken),
        "system": metrics(system), "baseline": metrics(report["baseline"]),
        "rqr_relative_reduction": report["comparison"]["rqr_relative_reduction_pct"],
        "turns_per_call": system["avg_turns_per_call"],
        "calls_to_close": system["calls_to_close"]["value"], "closed": system["calls_to_close"]["n_closed"],
        "latency_ms": {
            "ttft_p50": percentile([r["latency"]["ttft_ms"] for r in spoken], 50),
            "ttft_p95": percentile([r["latency"]["ttft_ms"] for r in spoken], 95),
            **answer,
            "total_p50": percentile([r["latency"]["total_ms"] for r in spoken], 50),
            "total_p95": percentile([r["latency"]["total_ms"] for r in spoken], 95),
            "call_brief_p95": (system["latency"].get("call_brief") or {}).get("p95_ms"),
        },
        "tokens": {"input": tokens_in, "input_cached": cache, "output": tokens_out},
        "cost_per_call_usd": {"peak": round(cost / calls, 5), "off_peak": round(cost / calls / 2, 5)},
        "price": PRICE, "rag": RAG, "asr": asr_summary(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--tool-metrics", type=Path, default=ROOT / "runs/tool-metrics.json")
    args = parser.parse_args()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(summarize(args.run.resolve(), args.tool_metrics), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(OUT.relative_to(ROOT))
