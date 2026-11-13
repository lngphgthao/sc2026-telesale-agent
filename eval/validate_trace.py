"""Validate completed trace rows, chronology and scripted coverage without calling the agent."""
from __future__ import annotations
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from src.eval.trace_export import prepare_trace, mask


def read_rows(path):
    if path.suffix.lower() == ".json":
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(rows, list):
            raise ValueError("JSON trace must be an array of turn objects")
        return rows
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError as error:
                raise ValueError(f"Invalid JSONL at line {number}") from error
    return rows


def trace_coverage(scenarios, grouped):
    missing, unexpected, unknown = [], [], []
    expected_total = 0
    for sid, scenario in scenarios.items():
        for call, spec in scenario["calls"].items():
            script = spec.get("customer_turns_asr", spec.get("customer_turns"))
            observed = {row["turn"] for row in grouped.get((sid, call), [])}
            if not isinstance(script, list) or not script:
                unknown.append({"scenario_id": sid, "call": call})
                continue
            expected = set(range(1, len(script) + 2))
            expected_total += len(script) + 1
            missing.extend({"scenario_id": sid, "call": call, "turn": n} for n in sorted(expected - observed))
            unexpected.extend({"scenario_id": sid, "call": call, "turn": n} for n in sorted(observed - expected))
    return {"complete": not missing and not unexpected and not unknown,
            "expected_turns": expected_total, "observed_turns": sum(map(len, grouped.values())),
            "missing_turns": missing, "unexpected_turns": unexpected, "unknown_script_lengths": unknown}


def inspect_trace(path, scenarios=None, config=None):
    rows = read_rows(path)
    errors, warnings, seen, run_ids = [], [], set(), set()
    grouped, last = defaultdict(list), {}
    for number, row in enumerate(rows, 1):
        try:
            if prepare_trace(row) != row:
                raise ValueError("Trace still contains unmasked PII")
            key = tuple(row[name] for name in ("run_id", "config", "scenario_id", "call", "turn"))
            if key in seen:
                raise ValueError("Duplicate logical turn")
            seen.add(key)
            if row["turn"] <= last.get(key[:-1], 0):
                raise ValueError("Out-of-order logical turn")
            last[key[:-1]] = row["turn"]
            if config and row["config"] != config:
                raise ValueError(f"Trace config must be {config}")
            if scenarios is not None and (row["scenario_id"] not in scenarios or row["call"] not in scenarios[row["scenario_id"]]["calls"]):
                raise ValueError("Unknown scenario/call in trace")
            if row["call"] != "call_1" and row["turn"] == 1 and row.get("call_brief_latency_ms") is None:
                warnings.append({"line": number, "code": "call_brief_not_measured", "scenario_id": row["scenario_id"], "call": row["call"]})
            run_ids.add(row["run_id"])
            grouped[row["scenario_id"], row["call"]].append(row)
        except Exception as error:
            errors.append({"line": number, "error": mask(str(error))})
    if len(run_ids) > 1:
        errors.append({"error": "One trace must not mix run IDs"})
    if len({row.get("config") for row in rows if isinstance(row, dict)}) > 1:
        errors.append({"error": "One trace must not mix configurations"})
    coverage = trace_coverage(scenarios, grouped) if scenarios is not None else None
    return {"rows": rows, "grouped": grouped, "run_ids": run_ids, "errors": errors, "warnings": warnings,
            "coverage": coverage, "schema_valid": not errors,
            "complete": not errors and bool(coverage and coverage["complete"])}


def validate(path: Path, scenarios=None, config=None) -> int:
    result = inspect_trace(path, scenarios, config)
    for error in result["errors"]:
        print(f"line {error.get('line', '?')}: {error['error']}")
    for warning in result["warnings"]:
        print(f"warning: {warning['code']} at line {warning['line']}")
    print(f"{len(result['rows'])} lines checked; {len(result['errors'])} invalid")
    if result["coverage"]:
        print("Coverage:", json.dumps(result["coverage"], ensure_ascii=False))
    else:
        print("Coverage not checked; provide --scenarios for a complete-run check")
    return 1 if result["errors"] or scenarios is not None and not result["complete"] else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--scenarios", type=Path)
    parser.add_argument("--scenario", action="append")
    parser.add_argument("--config", choices=("full", "baseline_no_memory"))
    args = parser.parse_args(argv)
    try:
        scenarios = None
        if args.scenarios:
            from check_dataset import inspect_dataset
            entries = inspect_dataset(args.scenarios, args.scenario)
            if not entries:
                raise ValueError("No scenarios selected")
            scenarios = {entry["scenario_id"]: json.loads(Path(entry["path"]).read_text(encoding="utf-8-sig")) for entry in entries}
        return validate(args.trace, scenarios, args.config)
    except (OSError, ValueError, KeyError) as error:
        print(mask(str(error)), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
