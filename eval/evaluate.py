"""Official metrics plus coverage, qualification and latency-protocol reporting."""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import reference_eval as official
from src.eval.trace_export import prepare_trace, mask


def load_scenarios(directory):
    scenarios, hashes = {}, {}
    for path in sorted(directory.rglob("*.json")):
        if path.name.startswith("_"):
            continue
        value = json.loads(path.read_text(encoding="utf-8"))
        sid = value.get("scenario_id")
        if not isinstance(sid, str) or not sid or not isinstance(value.get("calls"), dict) or not value["calls"]:
            raise ValueError(f"Invalid scenario: {path}")
        if sid in scenarios:
            raise ValueError(f"Duplicate scenario_id: {sid}")
        scenarios[sid] = value
        hashes[sid] = hashlib.sha256(path.read_bytes()).hexdigest()
    if not scenarios:
        raise ValueError(f"No scenarios found in {directory}")
    return scenarios, hashes


def load_trace(path, scenarios, config):
    if path.suffix.lower() == ".json":
        rows = json.loads(path.read_text(encoding="utf-8"))
    else:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not isinstance(rows, list):
        raise ValueError("Trace JSON must be an array")
    seen, run_ids, grouped = set(), set(), defaultdict(list)
    for index, row in enumerate(rows, 1):
        if prepare_trace(row) != row:
            raise ValueError(f"Trace row {index} contains unmasked PII")
        sid, call, turn = row["scenario_id"], row["call"], row["turn"]
        if sid not in scenarios or call not in scenarios[sid]["calls"]:
            raise ValueError(f"Trace row {index} references unknown scenario/call: {sid}/{call}")
        if row["config"] != config:
            raise ValueError(f"Trace row {index} must use config={config}")
        key = sid, call, turn
        if key in seen:
            raise ValueError(f"Duplicate logical turn: {key}")
        seen.add(key)
        run_ids.add(row["run_id"])
        grouped[sid, call].append(row)
    if len(run_ids) > 1:
        raise ValueError("One trace file must not mix run IDs")
    for values in grouped.values():
        values.sort(key=lambda row: row["turn"])
    return rows, grouped, run_ids


def coverage(scenarios, grouped):
    missing, unexpected, unknown_scripts = [], [], []
    expected_total = 0
    for sid, scenario in scenarios.items():
        for call, spec in scenario["calls"].items():
            script = spec.get("customer_turns_asr") if "customer_turns_asr" in spec else spec.get("customer_turns")
            observed = {row["turn"] for row in grouped.get((sid, call), [])}
            if not isinstance(script, list) or not script:
                unknown_scripts.append({"scenario_id": sid, "call": call})
                if not observed:
                    missing.append({"scenario_id": sid, "call": call, "turn": None})
                continue
            expected = set(range(1, len(script) + 1))
            expected_total += len(script)
            missing.extend({"scenario_id": sid, "call": call, "turn": turn} for turn in sorted(expected - observed))
            unexpected.extend({"scenario_id": sid, "call": call, "turn": turn} for turn in sorted(observed - expected))
    return {"complete": not missing and not unexpected and not unknown_scripts,
            "expected_turns": expected_total, "observed_turns": sum(map(len, grouped.values())),
            "missing_turns": missing, "unexpected_turns": unexpected, "unknown_script_lengths": unknown_scripts}


def stats(values):
    return None if not values else {"n": len(values), "p50_ms": int(statistics.median(values)),
                                   "p95_ms": int(official.p95(values)), "max_ms": max(values)}


def protocol_latency(rows, scenarios):
    measured = rows[3:]
    result = {"warmup_excluded_turns": [{key: row[key] for key in ("scenario_id", "call", "turn")} for row in rows[:3]],
              "n_total_turns": len(rows), "n_measured_turns": len(measured),
              "minimum_total_turns": 100, "enough_samples": len(rows) >= 100}
    for level in ("M1", "M2"):
        level_count = sum(scenarios[row["scenario_id"]].get("level", "M1") == level for row in rows)
        subset = [row for row in measured if scenarios[row["scenario_id"]].get("level", "M1") == level]
        result[level] = {key: stats([row["latency"][key] for row in subset if isinstance(row.get("latency", {}).get(key), (int, float))])
                         for key in ("ttft_ms", "total_ms", "ttfa_ms")}
        result[level]["call_brief_latency_ms"] = stats([row["call_brief_latency_ms"] for row in subset if isinstance(row.get("call_brief_latency_ms"), (int, float))])
        result[level].update(n_total_turns=level_count, n_measured_turns=len(subset), enough_samples=level_count >= 100)
    return result


def read_manifest(path, config, run_ids, hashes):
    manifest_path = path.with_suffix(".run.json")
    if not manifest_path.exists():
        return None, ["Run manifest missing; execution provenance is unverified"]
    value = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors = []
    if value.get("config") != config or run_ids != {value.get("run_id")}:
        errors.append("Run manifest does not match trace config/run_id")
    if {entry["scenario_id"]: entry.get("scenario_sha256") for entry in value.get("scenarios", [])} != hashes:
        errors.append("Scenario set/content differs from the run manifest")
    if value.get("status") != "completed" or value.get("failed_turns", 0):
        errors.append("Run is incomplete or contains failed turns")
    if not value.get("qualified_for_metrics"):
        errors.append("Trace labels require audit; collector marked the run unqualified")
    return value, errors


def criterion(value, target, operator, qualified):
    passed = None if value is None else value >= target if operator == ">=" else value <= target
    return {"value": value, "operator": operator, "target": target, "observed_pass": passed,
            "verdict": "not_evaluable" if passed is None else "provisional" if not qualified else "pass" if passed else "fail"}


def make_report(scenarios_path, trace_path, baseline_path):
    scenarios, hashes = load_scenarios(scenarios_path)
    full_rows, full, full_ids = load_trace(trace_path, scenarios, "full")
    base_rows, baseline, base_ids = load_trace(baseline_path, scenarios, "baseline_no_memory")
    full_manifest, reasons = read_manifest(trace_path, "full", full_ids, hashes)
    base_manifest, base_reasons = read_manifest(baseline_path, "baseline_no_memory", base_ids, hashes)
    reasons.extend(base_reasons)
    full_coverage, base_coverage = coverage(scenarios, full), coverage(scenarios, baseline)
    if not full_coverage["complete"] or not base_coverage["complete"]:
        reasons.append("Trace coverage is incomplete; missing scenarios/turns remain in the denominator")
    pair_verified = False
    if full_manifest and base_manifest:
        left, right = full_manifest.get("backend", {}), base_manifest.get("backend", {})
        pair_verified = all(key in left and left[key] == right.get(key) for key in ("models", "execution", "application_sha256"))
        reference_hash = left.get("environment", {}).get("reference_sha256")
        pair_verified = pair_verified and bool(reference_hash) and reference_hash == right.get("environment", {}).get("reference_sha256")
        pair_verified = pair_verified and full_manifest.get("options", {}).get("stream", False) == base_manifest.get("options", {}).get("stream", False)
    if not pair_verified:
        reasons.append("Same model/code/reference/stream configuration could not be verified")
    system, base = official.evaluate(scenarios, full), official.evaluate(scenarios, baseline)
    rqr, base_rqr = system["repeat_question_rate"]["value"], base["repeat_question_rate"]["value"]
    reduction = None if rqr is None or not base_rqr else (base_rqr - rqr) / base_rqr * 100
    full_latency, base_latency = protocol_latency(full_rows, scenarios), protocol_latency(base_rows, scenarios)
    qualified = not reasons
    thresholds = {"rqr_relative_reduction_pct": criterion(reduction, 40, ">=", qualified),
                  "tsr_pct": criterion(system["task_success_rate"]["value"], 70, ">=", qualified),
                  "hr_price_promo_pct": criterion(system["hallucination_rate"]["price_promo_only"]["value"], 5, "<=", qualified)}
    if not base_rqr:
        thresholds["rqr_relative_reduction_pct"]["reason"] = "Baseline RQR is zero or unmeasured; relative reduction is undefined"
    for level, key, target, statistic in (("M1", "ttft_ms", 3000, "p95_ms"), ("M1", "total_ms", 8000, "p95_ms"),
                                         ("M1", "call_brief_latency_ms", 5000, "max_ms"), ("M2", "call_brief_latency_ms", 3000, "max_ms"),
                                         ("M2", "ttfa_ms", 2500, "p95_ms")):
        values = full_latency[level][key]
        enough_samples = full_latency[level]["enough_samples"]
        item = criterion(values[statistic] if values else None, target, "<=", qualified and enough_samples)
        item.update(statistic=statistic, samples=values["n"] if values else 0,
                    enough_samples=enough_samples)
        thresholds[f"{level}_{key}"] = item
    hard_groups = {}
    for label in sorted({str(s["hard_case"]) for s in scenarios.values() if s.get("hard_case")}):
        subset = {sid: value for sid, value in scenarios.items() if value.get("hard_case") and str(value["hard_case"]) == label}
        hard_groups[label] = {"system": official.task_success_rate(subset, full), "baseline": official.task_success_rate(subset, baseline)}
    return {"n_scenarios": len(scenarios), "n_hard_scenarios": sum(bool(s.get("hard_case")) for s in scenarios.values()),
            "system": system, "baseline": base,
            "comparison": {"rqr_relative_reduction_pct": round(reduction, 1) if reduction is not None else None}, "thresholds": thresholds,
            "hard_case_breakdown": hard_groups,
            "coverage": {"full": full_coverage, "baseline": base_coverage},
            "latency_protocol": {"full": full_latency, "baseline": base_latency},
            "qualification": {"qualified_for_metrics": qualified, "paired_configuration_verified": pair_verified,
                              "reasons": sorted(set(reasons)), "official_evaluator_modified": False},
            "additional_data_requirements": {
                "tool_call_accuracy": "not_evaluable: requires per-turn expected tool-call annotations; success_if is not a complete call inventory",
                "cost_per_call": "not_evaluable: requires actual billed usage/cost or a dated provider price schedule; no cost is fabricated",
                "asr": "requires separate ASR ground truth and hypotheses",
                "rag": "requires separate labeled retrieval results",
                "guardrail_audit": "Official counts cover observable trace violations; masked PII cannot establish whether the original response leaked PII. Audit pre-mask guardrail evidence separately",
                "voice": "TTFA is reported only when genuinely measured in trace; text-only calls are not voice measurements"}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.out.exists() and not args.overwrite:
            raise FileExistsError("Report exists; use --overwrite")
        if args.out.resolve() in {args.trace.resolve(), args.baseline.resolve()}:
            raise ValueError("Report path must not replace an input trace")
        report = make_report(args.scenarios, args.trace, args.baseline)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.out.with_suffix(args.out.suffix + ".tmp")
        temporary.write_text(json.dumps(mask(report), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(args.out)
        for name, key in (("RQR", "repeat_question_rate"), ("CCR", "context_carryover_rate"), ("TSR", "task_success_rate")):
            print(f"{name}: full={report['system'][key]['value']}%; baseline={report['baseline'][key]['value']}%")
        print("HR price/promo:", report["system"]["hallucination_rate"]["price_promo_only"]["value"])
        print("Average turns/call:", report["system"]["avg_turns_per_call"])
        print("Qualified:", report["qualification"]["qualified_for_metrics"])
        print("Report:", args.out)
        return 0 if report["qualification"]["qualified_for_metrics"] else 3
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Evaluation failed: {mask(str(error))}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
