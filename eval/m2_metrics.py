"""Đo tool-call, usage, chi phí và RAG từ execution cùng nhãn có nguồn."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "BTC-cap-nhat-11-2026" / "eval"))
import reference_eval as official

from data_gen.storage import write_json


def logical_key(row: dict) -> tuple:
    return tuple(row[key] for key in ("run_id", "config", "scenario_id", "call", "turn"))


def _assign_calls(actual: list[dict], targets: list[dict], name_only_count: int = 0) -> dict[int, int]:
    """Maximum one-to-one matching; required name matches precede optional exact matches."""
    assigned: dict[int, int] = {}

    def exact(target: dict, call: dict) -> bool:
        return official.args_match(target.get("args_match", {}), call.get("args", {}))

    def match(target_index: int, visited: set[int]) -> bool:
        target = targets[target_index]
        # Prefer correct parameters even when this metric only requires the tool name.
        candidates = sorted(range(len(actual)), key=lambda index: not exact(target, actual[index]))
        for actual_index in candidates:
            call = actual[actual_index]
            if (actual_index in visited or call["name"] != target["name"]
                    or (target_index >= name_only_count and not exact(target, call))):
                continue
            visited.add(actual_index)
            if actual_index not in assigned or match(assigned[actual_index], visited):
                assigned[actual_index] = target_index
                return True
        return False

    for index in range(len(targets)):
        match(index, set())
    return assigned


def tool_metrics(rows: list[dict], labels: list[dict], trace_sha256: str) -> dict:
    """Ghép một-một từng lần gọi, giữ FP/FN và tham số thành hai kết quả riêng."""
    expected = {}
    allowed = {}
    for label in labels:
        key = logical_key(label)
        if key in expected:
            raise ValueError("Nhãn tool trùng logical turn")
        if label.get("trace_sha256") != trace_sha256 or not label.get("reviewer"):
            raise ValueError("Nhãn tool cần reviewer và hash trace hiện hành")
        if label.get("complete") is not True or not isinstance(label.get("expected_tools"), list):
            raise ValueError("Nhãn phải mô tả đầy đủ tools, gồm danh sách rỗng khi không cần tool")
        expected[key] = label["expected_tools"]
        if not isinstance(label.get("allowed_tools", []), list):
            raise ValueError("allowed_tools phải là danh sách tool được phép, không bắt buộc")
        allowed[key] = label.get("allowed_tools", [])
    tp = fp = fn = args_ok = args_n = labeled_turns = 0
    allowed_calls = actual_calls = 0
    missing = []
    for row in rows:
        key = logical_key(row)
        if key not in expected:
            missing.append(key)
            continue
        labeled_turns += 1
        actual = list(row.get("tool_calls", []))
        targets = expected[key]
        assigned = _assign_calls(actual, targets + allowed[key], name_only_count=len(targets))
        required_matches = sum(index < len(targets) for index in assigned.values())
        optional_matches = len(assigned) - required_matches
        tp += required_matches
        allowed_calls += optional_matches
        actual_calls += len(actual)
        fp += len(actual) - len(assigned)
        fn += len(targets) - required_matches
        args_n += len(targets)
        args_ok += len(_assign_calls(actual, targets))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None
    extra = set(expected) - {logical_key(row) for row in rows}
    if extra:
        raise ValueError("Nhãn tham chiếu logical turn ngoài trace")
    return {"precision": precision, "recall": recall, "f1": f1,
            "tp": tp, "fp": fp, "fn": fn,
            "parameter_exact_match": args_ok / args_n if args_n else None,
            "matched_parameters": args_ok, "expected_calls": args_n,
            "actual_calls": actual_calls, "allowed_calls": allowed_calls,
            "allowed_tools_policy": "one_to_one_name_and_args; ignored_in_precision_recall; absence_not_fn",
            "labeled_turns": labeled_turns, "unlabeled_turns": len(missing),
            "status": "reviewed" if rows and not missing else "provisional"}


def usage_cost(diagnostics: list[dict], prices: list[dict]) -> dict:
    """Chỉ dùng token provider đã báo, ngày giá phải bao phủ ngày execution."""
    calls, missing, input_tokens, output_tokens, known_cost = set(), [], 0, 0, 0.0
    currencies = set()
    for row in diagnostics:
        if row.get("category") != "execution":
            continue
        key = tuple(row.get(field) for field in ("run_id", "config", "scenario_id", "call"))
        calls.add(key)
        events = row.get("evidence", {}).get("provider_events")
        if not isinstance(events, list) or not events:
            missing.append("provider_usage_unavailable")
            continue
        for event in events:
            usage = event.get("usage")
            if (not isinstance(usage, dict)
                    or any(type(usage.get(field)) is not int or usage[field] < 0
                           for field in ("input_tokens", "output_tokens"))):
                missing.append("provider_usage_unavailable")
                continue
            input_tokens += usage["input_tokens"]
            output_tokens += usage["output_tokens"]
            observed = event.get("observed_at") or row.get("observed_at")
            if not observed:
                missing.append("execution_date_unavailable")
                continue
            on = date.fromisoformat(observed[:10])
            matches = [price for price in prices if price.get("provider") == event.get("provider")
                       and price.get("model") == event.get("model") and price.get("source_url")
                       and date.fromisoformat(price["effective_from"]) <= on <= date.fromisoformat(price["effective_until"])]
            if len(matches) != 1:
                missing.append("dated_price_unavailable_or_ambiguous")
                continue
            price = matches[0]
            currencies.add(price["currency"])
            cached = usage.get("input_token_details", {}).get("cache_read", 0)
            rates = [price.get("input_per_million"), price.get("output_per_million"),
                     price.get("cached_input_per_million", price.get("input_per_million") if not cached else None)]
            if (type(cached) is not int or not 0 <= cached <= usage["input_tokens"]
                    or any(type(rate) not in (int, float) or rate < 0 for rate in rates)):
                missing.append("token_price_breakdown_unavailable")
                continue
            known_cost += ((usage["input_tokens"] - cached) * rates[0]
                           + usage["output_tokens"] * rates[1] + cached * rates[2]) / 1_000_000
    complete = bool(calls) and not missing and len(currencies) == 1
    return {"input_tokens_reported": input_tokens, "output_tokens_reported": output_tokens,
            "total_cost": known_cost if complete else None,
            "cost_per_call": known_cost / len(calls) if complete else None,
            "currency": next(iter(currencies)) if len(currencies) == 1 else None,
            "calls": len(calls), "missing_evidence": dict(Counter(missing)),
            "status": "provider_usage_priced" if complete else "provisional",
            "scope": "agent_llm_only_simulator_judge_and_other_services_excluded",
            "basis": "provider_reported_usage_times_dated_rates"}


def calls_to_close(rows: list[dict]) -> dict:
    observed, closed = {}, {}
    for row in rows:
        key = row["run_id"], row["config"], row["scenario_id"]
        observed.setdefault(key, set()).add(row["call"])
        if any(call.get("name") == "order.create" and call.get("result", {}).get("order_id")
               and not call.get("result", {}).get("error") for call in row.get("tool_calls", [])):
            closed[key] = min(closed.get(key, 99), int(row["call"].split("_")[-1]))
    return {"mean_calls_to_close": statistics.mean(closed.values()) if closed else None,
            "closed_scenarios": len(closed), "unclosed_scenarios": len(observed) - len(closed),
            "per_scenario": [{"run_id": key[0], "config": key[1], "scenario_id": key[2], "calls": count}
                             for key, count in sorted(closed.items())]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--prices", type=Path)
    parser.add_argument("--rag-results", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    raw = args.trace.read_bytes()
    rows = json.loads(raw) if args.trace.suffix == ".json" else [json.loads(line) for line in raw.splitlines() if line.strip()]
    if len({logical_key(row) for row in rows}) != len(rows):
        raise ValueError("Trace trùng logical turn")
    diagnostics_path = args.trace.with_suffix(".diagnostics.jsonl")
    diagnostics = [json.loads(line) for line in diagnostics_path.read_text(encoding="utf-8").splitlines() if line.strip()] if diagnostics_path.exists() else []
    report = {"trace_sha256": hashlib.sha256(raw).hexdigest(), "qualified_for_metrics": False,
              "tool_calls": tool_metrics(rows, json.loads(args.labels.read_text(encoding="utf-8")) if args.labels else [], hashlib.sha256(raw).hexdigest()),
              "usage_and_cost": usage_cost(diagnostics, json.loads(args.prices.read_text(encoding="utf-8")) if args.prices else []),
              "calls_to_close": calls_to_close(rows)}
    if args.rag_results:
        result = json.loads(args.rag_results.read_text(encoding="utf-8"))
        questions = json.loads((ROOT / "data/rag/qa_labeled.json").read_text(encoding="utf-8"))["questions"]
        report["rag"] = {**official.rag_eval(ROOT / "data/rag/qa_labeled.json", args.rag_results),
                         "evaluated_questions": len(result), "expected_questions": len(questions),
                         "status": "provisional", "basis": "btc_retrieval_hit_recall"}
    write_json(args.out, report)


if __name__ == "__main__":
    main()
