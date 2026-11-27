"""Official metrics plus coverage, qualification and latency-protocol reporting."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
BTC_EVAL = ROOT / "BTC-cap-nhat-11-2026" / "eval"
sys.path.insert(0, str(BTC_EVAL))
import reference_eval as official
from src.eval.trace_export import prepare_trace, mask


def load_scenarios(directory, selected=None):
    scenarios, hashes = {}, {}
    for path in sorted(directory.rglob("*.json")):
        if path.name.startswith("_"):
            continue
        value = json.loads(path.read_text(encoding="utf-8"))
        sid = value.get("scenario_id")
        if selected and sid not in selected:
            continue
        if not isinstance(sid, str) or not sid or not isinstance(value.get("calls"), dict) or not value["calls"]:
            raise ValueError(f"Invalid scenario: {path}")
        if sid in scenarios:
            raise ValueError(f"Duplicate scenario_id: {sid}")
        scenarios[sid] = value
        hashes[sid] = hashlib.sha256(path.read_bytes()).hexdigest()
    if not scenarios:
        raise ValueError(f"No scenarios found in {directory}")
    if selected and set(selected) - scenarios.keys():
        raise ValueError("Requested scenarios not found: " + ", ".join(sorted(set(selected) - scenarios.keys())))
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


def coverage(scenarios, grouped, manifest=None):
    if manifest and manifest.get("options", {}).get("simulator"):
        expected = {(entry["scenario_id"], call["call"]): call
                    for entry in manifest.get("scenarios", []) for call in entry.get("calls", [])}
        missing, unexpected = [], []
        total = 0
        for sid, scenario in scenarios.items():
            for name in scenario["calls"]:
                call = expected.get((sid, name), {})
                log = call.get("simulator", {})
                count = log.get("n_turns", 0)
                total += count
                observed = {row["turn"] for row in grouped.get((sid, name), [])}
                required = set(range(1, count + 1))
                missing.extend({"scenario_id": sid, "call": name, "turn": turn} for turn in sorted(required - observed))
                unexpected.extend({"scenario_id": sid, "call": name, "turn": turn} for turn in sorted(observed - required))
                if not count or count > 12 or not log.get("ended_by") or call.get("status") != "completed":
                    missing.append({"scenario_id": sid, "call": name, "turn": None})
        return {"complete": not missing and not unexpected, "expected_turns": total,
                "observed_turns": sum(map(len, grouped.values())), "missing_turns": missing,
                "unexpected_turns": unexpected, "unknown_script_lengths": [], "protocol": "btc_simulator"}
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
            expected = set(range(1, len(script) + 2))
            expected_total += len(script) + 1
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
        result[level]["call_brief_missing"] = sum(row.get("call_brief_latency_ms") is None for row in subset if row["turn"] == 1 and row["call"] != "call_1")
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


def apply_zero_baseline_rqr(item, base_rqr, rqr, ccr, qualified):
    """BTC v2: with a zero baseline the 40% cut cannot be measured.

    A system that also asks nothing redundant is not evaluable (judges read CCR instead);
    a system that does ask redundantly has failed.
    """
    if base_rqr is None:
        item["reason"] = "Baseline RQR is unmeasured; relative reduction is undefined"
        return
    if base_rqr:
        return
    if rqr is None:
        item["reason"] = "Baseline RQR is zero and system RQR is unmeasured"
    elif rqr == 0:
        item["reason"] = ("Baseline RQR is zero; the 40% reduction threshold does not apply. "
                          "Judges assess CCR instead (a system that asks nothing also has RQR = 0)")
        item["system_ccr_pct"] = ccr
    else:
        item.update(observed_pass=False, verdict="fail" if qualified else "provisional",
                    reason="Baseline RQR is zero but the system RQR is above zero")


def timing_version(manifest: dict | None) -> int | None:
    """Manifest lịch sử dùng v1; thiếu manifest thì chưa biết phiên bản."""
    if manifest is None:
        return None
    execution = manifest.get("backend", {}).get("execution", {})
    inferred = 2 if execution.get("answer_protocol") == "guarded_buffered_v2" else 1
    return execution.get("timing_protocol_version", inferred)


def make_report(scenarios_path, trace_path, baseline_path, selected=None):
    scenarios, hashes = load_scenarios(scenarios_path, selected)
    full_rows, full, full_ids = load_trace(trace_path, scenarios, "full")
    base_rows, baseline, base_ids = load_trace(baseline_path, scenarios, "baseline_no_memory")
    full_manifest, reasons = read_manifest(trace_path, "full", full_ids, hashes)
    base_manifest, base_reasons = read_manifest(baseline_path, "baseline_no_memory", base_ids, hashes)
    reasons.extend(base_reasons)
    versions = {"full": timing_version(full_manifest), "baseline": timing_version(base_manifest)}
    if all(value is not None for value in versions.values()) and versions["full"] != versions["baseline"]:
        reasons.append("Timing protocol versions differ; latency samples must not be pooled or compared as equivalent")
    full_coverage, base_coverage = coverage(scenarios, full, full_manifest), coverage(scenarios, baseline, base_manifest)
    if not full_coverage["complete"] or not base_coverage["complete"]:
        reasons.append("Trace coverage is incomplete; missing scenarios/turns remain in the denominator")
    pair_verified = False
    if full_manifest and base_manifest:
        left, right = full_manifest.get("backend", {}), base_manifest.get("backend", {})
        pair_verified = all(key in left and left[key] == right.get(key) for key in ("models", "execution", "application_sha256"))
        reference_hash = left.get("environment", {}).get("reference_sha256")
        pair_verified = pair_verified and bool(reference_hash) and reference_hash == right.get("environment", {}).get("reference_sha256")
        pair_verified = pair_verified and full_manifest.get("options", {}).get("stream", False) == base_manifest.get("options", {}).get("stream", False)
        for key in ("reference_runtime_sha256", "runtime_environment", "knowledge_gap_sha256"):
            if key in left or key in right:
                pair_verified = pair_verified and bool(left.get(key)) and left.get(key) == right.get(key)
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
    apply_zero_baseline_rqr(thresholds["rqr_relative_reduction_pct"], base_rqr, rqr,
                            system["context_carryover_rate"]["value"], qualified)
    for level, key, target, statistic in (("M1", "ttft_ms", 3000, "p95_ms"), ("M1", "total_ms", 8000, "p95_ms"),
                                         ("M1", "call_brief_latency_ms", 5000, "max_ms"), ("M2", "call_brief_latency_ms", 3000, "max_ms"),
                                         ("M2", "ttfa_ms", 2500, "p95_ms")):
        values = full_latency[level][key]
        enough_samples = full_latency[level]["enough_samples"] and (key != "call_brief_latency_ms" or not full_latency[level]["call_brief_missing"])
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
            "timing_protocol_versions": versions,
            "qualification": {"qualified_for_metrics": qualified, "paired_configuration_verified": pair_verified,
                              "reasons": sorted(set(reasons)), "official_evaluator_modified": False},
            "additional_data_requirements": {
                "tool_call_accuracy": "not_evaluable: requires per-turn expected tool-call annotations; success_if is not a complete call inventory",
                "cost_per_call": "not_evaluable: requires actual billed usage/cost or a dated provider price schedule; no cost is fabricated",
                "asr": "requires separate ASR ground truth and hypotheses",
                "rag": "requires separate labeled retrieval results",
                "guardrail_audit": "Official counts cover observable trace violations; masked PII cannot establish whether the original response leaked PII. Audit pre-mask guardrail evidence separately",
                "voice": "TTFA is reported only when genuinely measured in trace; text-only calls are not voice measurements"}}


def render_summary(report, args):
    full, base = report["system"], report["baseline"]
    lines = ["# Evaluation summary", "", "`report.json` is the unchanged output of the BTC evaluator. This summary adds execution qualification and separate latency statistics.", "",
             f"Scenarios: {report['n_scenarios']}; hard scenarios: {report['n_hard_scenarios']}.", "",
             "| Metric | Baseline | Full |", "|---|---:|---:|"]
    for label, key in (("RQR (%)", "repeat_question_rate"), ("CCR (%)", "context_carryover_rate"), ("TSR (%)", "task_success_rate")):
        lines.append(f"| {label} | {base[key]['value']} | {full[key]['value']} |")
    for label, key in (("HR total (%)", None), ("HR price/promotion (%)", "price_promo_only")):
        left = base["hallucination_rate"].get(key) if key else base["hallucination_rate"]
        right = full["hallucination_rate"].get(key) if key else full["hallucination_rate"]
        lines.append(f"| {label} | {left.get('value') if left else 'unavailable'} | {right.get('value') if right else 'unavailable'} |")
    lines.extend([f"| Average turns/call | {base['avg_turns_per_call']} | {full['avg_turns_per_call']} |",
                  f"| Guardrail violations | {base['guardrail_violations']['total']} | {full['guardrail_violations']['total']} |", "",
                  f"Qualified for metrics: **{report['qualification']['qualified_for_metrics']}**. Completing execution does not mean that the agent passed its tasks.", ""])
    for name, path in (("full", args.trace), ("baseline", args.baseline)):
        value = report["coverage"][name]
        lines.append(f"- {name} coverage: {value['observed_turns']}/{value['expected_turns']} turns; missing={len(value['missing_turns'])}, unexpected={len(value['unexpected_turns'])}.")
        manifest_path = path.with_suffix(".run.json")
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            lines.append(f"- {name} execution: {manifest.get('status')}; completed agent turns={manifest.get('completed_agent_turns')}; failed={manifest.get('failed_turns')}; unexecuted={manifest.get('unexecuted_turns')}.")
            for item in manifest.get("scenarios", []):
                if item.get("error"):
                    lines.append(f"- {name}/{item['scenario_id']}: {item['error']}")
    lines.extend(["", "## Qualification and limits", ""])
    lines.extend(f"- {reason}" for reason in report["qualification"]["reasons"])
    lines.extend(["", "## Threshold observations", "", "| Criterion | Value | Target | Verdict |", "|---|---:|---:|---|"])
    for key, value in report["thresholds"].items():
        lines.append(f"| {key} | {value['value']} | {value['operator']} {value['target']} | {value['verdict']} |")
    lines.extend(["", "## Separate latency protocol", "", "All dialogue rows remain in BTC grading. Only the statistics below exclude the first three turns; BTC raw latency can therefore differ. Backend token latency excludes HTTP transport and extractor postprocessing.", ""])
    for name, value in report["latency_protocol"].items():
        lines.append(f"### {name}")
        lines.append(f"\nPhiên bản mốc đo: {report.get('timing_protocol_versions', {}).get(name)}. Chỉ so sánh stage có mốc tương đương.")
        lines.append(f"\nMeasured turns: {value['n_measured_turns']}/{value['n_total_turns']}. " + ("WARNING: fewer than 100 turns; latency conclusions are provisional." if not value["enough_samples"] else ""))
        lines.extend(["", "```json", json.dumps(value, ensure_ascii=False, indent=2), "```", ""])
    lines.extend(["## Hard cases and memory checks", "", "```json", json.dumps({"hard_cases": report["hard_case_breakdown"],
                  "memory": {name: value.get("memory_checks") for name, value in (("full", full), ("baseline", base))}}, ensure_ascii=False, indent=2), "```", "",
                  "## Additional measurement requirements", ""])
    lines.extend(f"- {key}: {value}" for key, value in report["additional_data_requirements"].items())
    return mask("\n".join(lines) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scenario", action="append", help="Explicit scenario selection for a smoke test")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    try:
        summary_path = args.out.parent / "summary.md"
        if (args.out.exists() or summary_path.exists()) and not args.overwrite:
            raise FileExistsError("Report exists; use --overwrite")
        protected_inputs = {path.resolve() for trace in (args.trace, args.baseline)
                            for path in (trace, trace.with_suffix(".run.json"), trace.with_suffix(".diagnostics.jsonl"))}
        if args.out.resolve() in protected_inputs or summary_path.resolve() in protected_inputs:
            raise ValueError("Report/summary path must not replace an input artifact")
        report = make_report(args.scenarios, args.trace, args.baseline, args.scenario)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        # BTC's CLI consumes a flat scenario directory and JSONL. Stage original
        # bytes and complete traces; never remove missing/unsuccessful scenarios.
        with tempfile.TemporaryDirectory(prefix="grade-", dir=args.out.parent) as temporary:
            work = Path(temporary)
            scenario_dir = work / "scenarios"
            scenario_dir.mkdir()
            scenarios, _ = load_scenarios(args.scenarios, args.scenario)
            for path in sorted(args.scenarios.rglob("*.json")):
                if path.name.startswith("_"):
                    continue
                source = json.loads(path.read_text(encoding="utf-8"))
                if source.get("scenario_id") in scenarios:
                    (scenario_dir / f"{len(list(scenario_dir.iterdir())):05d}.json").write_bytes(path.read_bytes())
            paths = []
            for path, config in ((args.trace, "full"), (args.baseline, "baseline_no_memory")):
                rows, _, _ = load_trace(path, scenarios, config)
                staged = work / f"{config}.jsonl"
                staged.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
                paths.append(staged)
            raw_path = work / "report.json"
            command = [sys.executable, "-X", "utf8", str(BTC_EVAL / "reference_eval.py"),
                       "--scenarios", str(scenario_dir), "--trace", str(paths[0]), "--baseline", str(paths[1]), "--out", str(raw_path)]
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=120)
            if result.returncode:
                raise ValueError(f"BTC evaluator failed: {mask(result.stderr or result.stdout)}")
            # Preserve the evaluator's bytes, including all its original metrics.
            raw_path.replace(args.out)
        summary_path.write_text(render_summary(report, args), encoding="utf-8")
        if "PYTEST_CURRENT_TEST" not in os.environ:
            from dotenv import load_dotenv
            for name in (".env", "config.env"):
                load_dotenv(ROOT / name, override=False)
        from src.graph.langfuse_eval import publish_btc_scores
        run_id = args.out.parent.name
        manifest_path = args.trace.with_suffix(".run.json")
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                manifest = {}
            if isinstance(manifest.get("run_id"), str) and manifest["run_id"]:
                run_id = manifest["run_id"]
        print("Langfuse scores:", publish_btc_scores(report, run_id=run_id) or "skipped")
        for name, key in (("RQR", "repeat_question_rate"), ("CCR", "context_carryover_rate"), ("TSR", "task_success_rate")):
            print(f"{name}: full={report['system'][key]['value']}%; baseline={report['baseline'][key]['value']}%")
        print("HR price/promo:", report["system"]["hallucination_rate"]["price_promo_only"]["value"])
        print("Average turns/call:", report["system"]["avg_turns_per_call"])
        print("Qualified:", report["qualification"]["qualified_for_metrics"])
        print("Report:", args.out)
        print("Summary:", summary_path)
        return 0 if report["qualification"]["qualified_for_metrics"] else 3
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(f"Evaluation failed: {mask(str(error))}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
