"""Side-by-side metrics of runs of the same scenarios (planner variants, prompts, models).

    python -X utf8 compare_variants.py --scenarios <dir> off=runs/x/off.jsonl p3=runs/x/p3.jsonl

Quality metrics come from the BTC evaluator; cost and routing figures from the diagnostics
written next to each trace. Only scenarios finished by every variant are compared.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("btc_reference_eval", ROOT / "BTC-cap-nhat-11-2026/eval/reference_eval.py")
official = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(official)


def _percentile(values: list, q: float):
    values = sorted(values)
    return values[min(len(values) - 1, max(0, round(q * (len(values) - 1))))] if values else None


def _complete_scenarios(trace: Path) -> set[str]:
    report = json.loads(trace.with_suffix(".run.json").read_text(encoding="utf-8"))
    return {item["scenario_id"] for item in report["scenarios"] if item["status"] == "completed"}


def _scenarios(directory: Path, keep: set[str]) -> dict:
    loaded = {}
    for path in directory.rglob("*.json"):
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        if value.get("scenario_id") in keep:
            loaded[value["scenario_id"]] = value
    return loaded


def _diagnostics(trace: Path, keep: set[str]) -> list[dict]:
    events = []
    for line in trace.with_suffix(".diagnostics.jsonl").read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event.get("evidence") and event.get("scenario_id") in keep:
            events.append(event["evidence"])
    return events


def measure(scenarios: dict, trace: Path) -> dict:
    grouped = official.load_trace(trace)
    grouped = {key: rows for key, rows in grouped.items() if key[0] in scenarios}
    result = official.evaluate(scenarios, grouped)
    rows = [row for values in grouped.values() for row in values if row.get("customer_text")]
    total = [row["latency"]["total_ms"] for row in rows]
    ttft = [row["latency"]["ttft_ms"] for row in rows]
    evidence = _diagnostics(trace, set(scenarios))
    providers = [event for item in evidence for event in item.get("provider_events") or []]
    usage = [event.get("usage") or {} for event in providers]
    hard = result["task_success_rate"].get("hard_cases") or {}
    return {
        "turns": len(rows),
        "TSR %": result["task_success_rate"]["value"],
        "TSR passed": f"{result['task_success_rate']['passed']}/{result['task_success_rate']['total']}",
        "TSR hard %": hard.get("value"),
        "CCR %": result["context_carryover_rate"]["value"],
        "RQR %": result["repeat_question_rate"]["value"],
        "HR %": result["hallucination_rate"]["value"],
        "HR price/promo %": result["hallucination_rate"]["price_promo_only"]["value"],
        "guardrail violations": result["guardrail_violations"]["total"],
        "total p50 ms": _percentile(total, 0.5),
        "total p95 ms": _percentile(total, 0.95),
        "total mean ms": round(statistics.mean(total)) if total else None,
        "ttft p50 ms": _percentile(ttft, 0.5),
        "ttft p95 ms": _percentile(ttft, 0.95),
        "LLM calls": len(providers),
        "LLM calls/turn": round(len(providers) / len(rows), 2) if rows else None,
        "input tokens": sum(int(item.get("input_tokens") or 0) for item in usage),
        "output tokens": sum(int(item.get("output_tokens") or 0) for item in usage),
        "turns with rejected draft": sum(bool(item.get("guardrail_feedback_history")) for item in evidence),
        "fallback replies": sum(item.get("reply_source") == "safe_fallback" for item in evidence),
        "planner switches": sum("switched_to" in (item.get("router_decision") or {}) for item in evidence),
        "Q&A outcomes": dict(Counter((item.get("qa_agent") or {}).get("outcome") for item in evidence if item.get("qa_agent"))),
        "failed": sorted(f"{item['scenario']}/{item['call']}" for item in result["task_success_rate"]["failures"]),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("variants", nargs="+", help="name=trace.jsonl")
    args = parser.parse_args(argv)
    traces = {name: Path(path) for name, path in (item.split("=", 1) for item in args.variants)}
    shared = set.intersection(*(_complete_scenarios(path) for path in traces.values()))
    scenarios = _scenarios(args.scenarios, shared)
    table = {name: measure(scenarios, path) for name, path in traces.items()}
    print(f"Scenarios completed by every variant: {len(scenarios)}")
    print("| metric | " + " | ".join(table) + " |")
    print("|---|" + "---:|" * len(table))
    for key in next(iter(table.values())):
        if key != "failed":
            print(f"| {key} | " + " | ".join(str(table[name][key]) for name in table) + " |")
    for name in table:
        print(f"{name} failed: {', '.join(table[name]['failed'])}")
    if args.out:
        args.out.write_text(json.dumps({"scenarios": sorted(scenarios), "variants": table},
                                       ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
