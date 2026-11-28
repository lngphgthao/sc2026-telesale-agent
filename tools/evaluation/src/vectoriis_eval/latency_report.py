"""So sánh latency trước/sau từ execution thật, xuất JSON và bảng console."""
from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import Counter
from pathlib import Path


def stats(values: list[float]) -> dict:
    values = sorted(value for value in values if math.isfinite(value))
    if not values:
        return {"n": 0}
    return {
        "n": len(values), "mean": statistics.mean(values),
        "p50": statistics.median(values),
        "p95": values[math.ceil(0.95 * len(values)) - 1], "max": max(values),
    }


def load_run(path: Path) -> tuple[dict, dict]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    diagnostics = path.with_name(path.name.replace(".run.json", ".diagnostics.jsonl"))
    executions = {}
    for line in diagnostics.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("category") != "execution":
            continue
        key = (row["scenario_id"], row["call"], row["turn"])
        if key in executions:
            raise ValueError("Diagnostics trùng execution cho cùng logical turn")
        executions[key] = row
    return manifest, executions


def summarize(manifest: dict, executions: dict) -> dict:
    rows = list(executions.values())
    observed = [row["evidence"] for row in rows
                if "fast_path_decisions" in row.get("evidence", {})]
    decisions = Counter()
    for evidence in observed:
        decisions.update(evidence["fast_path_decisions"])
    spans = {}
    for row in rows:
        for span in row.get("evidence", {}).get("spans", []):
            name = span["name"]
            total = spans.setdefault(name, {"calls": 0, "errors": 0, "inclusive_ms": 0., "exclusive_ms": 0.})
            total["calls"] += 1
            total["errors"] += span.get("status") == "error"
            total["inclusive_ms"] += span["duration_ms"]
            total["exclusive_ms"] += span["exclusive_ms"]
    for total in spans.values():
        total["mean_call_ms"] = total["inclusive_ms"] / total["calls"]
        total["inclusive_ms_per_turn"] = total["inclusive_ms"] / len(rows)
        total["exclusive_ms_per_turn"] = total["exclusive_ms"] / len(rows)
    return {
        "manifest": {key: manifest.get(key) for key in (
            "run_id", "status", "expected_turns", "attempted_turns", "completed_agent_turns",
            "traced_turns", "failed_turns", "unexecuted_turns", "qualified_for_metrics",
        )},
        "returned_executions": len(rows),
        "completion_status": dict(Counter(
            row.get("evidence", {}).get("completion_status", "unknown") for row in rows
        )),
        "review_methods": dict(Counter(
            row.get("evidence", {}).get("output_review_method") or "unspecified" for row in rows
        )),
        "fast_path": {
            "diagnostic_turns": len(observed),
            "attempted_turns": sum(bool(item["fast_path_decisions"]) for item in observed),
            "not_attempted_turns": sum(not item["fast_path_decisions"] for item in observed),
            "read_turns": sum(item["fast_path_decisions"].get("read", 0) > 0 for item in observed),
            "reply_turns": sum(item["fast_path_decisions"].get("reply", 0) > 0 for item in observed),
            "approved_turns": sum(row.get("evidence", {}).get("output_review_method")
                                  == "deterministic_price_stock"
                                  and bool(row.get("evidence", {}).get("output_review_passed"))
                                  and row.get("evidence", {}).get("reply_source") == "planner"
                                  for row in rows),
            "decisions": dict(decisions),
        },
        "spans": spans,
    }


def timing_versions(manifest: dict, rows: dict) -> set[int]:
    versions = {row.get("evidence", {}).get("timing_protocol_version") for row in rows.values()}
    versions.discard(None)
    if versions:
        return versions
    execution = (manifest.get("backend") or {}).get("execution") or {}
    return {execution.get("timing_protocol_version") or (
        2 if execution.get("answer_protocol") == "guarded_buffered_v2" else 1
    )}


def build_report(before_path: Path, after_path: Path) -> dict:
    before_manifest, before = load_run(before_path)
    after_manifest, after = load_run(after_path)
    common = sorted(before.keys() & after.keys())
    if not common:
        raise ValueError("Hai run không có logical turn chung để so sánh")
    backend_before = before_manifest.get("backend") or {}
    backend_after = after_manifest.get("backend") or {}
    hashes_before = {row["scenario_id"]: row.get("scenario_sha256")
                     for row in before_manifest.get("scenarios", [])}
    hashes_after = {row["scenario_id"]: row.get("scenario_sha256")
                    for row in after_manifest.get("scenarios", [])}
    scenarios = {key[0] for key in common}
    versions_before = timing_versions(before_manifest, before)
    versions_after = timing_versions(after_manifest, after)
    comparability = {
        "timing_protocol": len(versions_before) == 1 and versions_before == versions_after,
        "config": before_manifest.get("config") == after_manifest.get("config"),
        "stream": (before_manifest.get("options", {}).get("stream")
                   == after_manifest.get("options", {}).get("stream")),
        "models": (backend_before.get("models") is not None
                   and backend_before.get("models") == backend_after.get("models")),
        "reference": (bool(backend_before.get("reference_runtime_sha256"))
                      and backend_before.get("reference_runtime_sha256")
                      == backend_after.get("reference_runtime_sha256")),
        "scenario_hashes": all(
            hashes_before.get(sid) is not None and hashes_before.get(sid) == hashes_after.get(sid)
            for sid in scenarios
        ),
    }
    metrics = {name: {} for name in ("http_seconds", "ttft_seconds", "total_seconds", "call_brief_seconds")}
    for label, executions in (("before", before), ("after", after)):
        rows = [executions[key] for key in common]
        metrics["http_seconds"][label] = stats([
            row["http_seconds"] for row in rows if row.get("http_seconds") is not None
        ])
        for name, mark in (("ttft_seconds", "first_answer"), ("total_seconds", "last_answer")):
            values = []
            if comparability["timing_protocol"]:
                for row in rows:
                    value = row.get("evidence", {}).get("marks_ms", {}).get(mark)
                    if value is not None:
                        values.append(value / 1000)
            metrics[name][label] = stats(values)
        briefs = []
        if comparability["timing_protocol"]:
            for row in rows:
                marks = row.get("evidence", {}).get("marks_ms", {})
                if "brief_ready" in marks and "phone_recognized" in marks:
                    briefs.append((marks["brief_ready"] - marks["phone_recognized"]) / 1000)
        metrics["call_brief_seconds"][label] = stats(briefs)
    return {
        "before": summarize(before_manifest, before),
        "after": summarize(after_manifest, after),
        "matched_turns": len(common), "before_only_turns": len(before.keys() - after.keys()),
        "after_only_turns": len(after.keys() - before.keys()),
        "comparability": comparability, "metrics": metrics,
        "method": {
            "sample": "Mọi execution trả về có cùng scenario/call/turn, kể cả incomplete và export error.",
            "outliers_removed": False, "warmup_removed": False, "p95": "nearest-rank",
            "spans": "Tổng theo tên trên toàn bộ execution của từng run. Inclusive có thể lồng/chồng nhau.",
            "acceptance_kpi": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = build_report(args.before, args.after)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f"Không tạo được báo cáo ({type(error).__name__}).\n")
    print(f"Matched turns = {report['matched_turns']}")
    print("Comparability = " + json.dumps(report["comparability"]))
    for label in ("before", "after"):
        print(f"Fast path {label} = " + json.dumps(report[label]["fast_path"]))
    print(f"{'Metric':<18} {'Before mean':>12} {'After mean':>12} {'Before p95':>12} {'After p95':>12}")
    for name, values in report["metrics"].items():
        formatted = [f"{values[label].get(stat):.3f}" if values[label].get(stat) is not None else "n/a"
                     for stat in ("mean", "p95") for label in ("before", "after")]
        print(f"{name:<18} " + " ".join(f"{value:>12}" for value in formatted))
    print(f"JSON = {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
