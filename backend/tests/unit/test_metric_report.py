"""Metric/report contracts using explicitly synthetic unit-test traces."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("metric_report", ROOT / "eval/evaluate.py")
reporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reporter)


def test_reporter_uses_canonical_btc_evaluator():
    assert Path(reporter.official.__file__).resolve() == (ROOT / "BTC-cap-nhat-11-2026" / "eval" / "reference_eval.py").resolve()


def test_timing_version_distinguishes_legacy_and_missing_manifest():
    assert reporter.timing_version(None) is None
    assert reporter.timing_version({"backend": {}}) == 1
    assert reporter.timing_version({"backend": {"execution": {"timing_protocol_version": 2}}}) == 2
    assert reporter.timing_version({"backend": {"execution": {"answer_protocol": "guarded_buffered_v2"}}}) == 2


def fixture_files(tmp_path, full_question="confirm"):
    folder = tmp_path / "scenarios" / "nested"
    folder.mkdir(parents=True)
    scenario = {"scenario_id": "CONTRACT", "level": "M1", "hard_case": "fixture_hard_case",
        "customer_phone": "0900000000", "customer_name": "Fixture",
        "calls": {"call_1": {"customer_turns": ["fixture"], "success_if": {"tool_called": None}},
                  "call_2": {"customer_turns": ["fixture"], "must_not_ask": ["budget_vnd"], "must_carry_over": ["budget_vnd"],
                             "success_if": {"tool_called": "order.create", "args_match": {"sku": "SKU-X"}},
                             "ground_truth_facts": {"price_vnd": 1000000}}}}
    (folder / "contract.json").write_text(json.dumps(scenario), encoding="utf-8")
    paths = []
    for config, stem in (("full", "full"), ("baseline_no_memory", "baseline")):
        rows = []
        for index in (1, 2):
            row = {"run_id": stem, "config": config, "scenario_id": "CONTRACT", "call": f"call_{index}", "turn": 1,
                   "customer_text": "fixture", "agent_text": "fixture answer", "questions": [], "facts_used": [],
                   "claims": [], "tool_calls": [], "memory_writes": [], "latency": {"ttft_ms": 10, "total_ms": 20}}
            if index == 2:
                row.update(call_brief_latency_ms=30, questions=[{"slot": "budget_vnd", "type": full_question if config == "full" else "open", "text": "fixture?"}],
                           facts_used=["budget_vnd"] if config == "full" else [], claims=[{"field": "price_vnd", "value": 1000000, "text": "fixture"}],
                           tool_calls=[{"name": "order.create", "args": {"sku": "SKU-X"}, "result": {"status": "created"}}])
            rows.append(row)
        for index in (1, 2):
            rows.append({"run_id": stem, "config": config, "scenario_id": "CONTRACT", "call": f"call_{index}", "turn": 2,
                         "customer_text": "", "agent_text": "fixture answer", "questions": [], "facts_used": [],
                         "claims": [], "tool_calls": [], "memory_writes": [], "latency": {"ttft_ms": 10, "total_ms": 20}})
        path = tmp_path / f"{stem}.jsonl"
        path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
        paths.append(path)
    return tmp_path / "scenarios", *paths


def test_report_does_not_treat_different_timing_versions_as_equivalent(tmp_path):
    scenarios, full, baseline = fixture_files(tmp_path)
    for path, config, version in ((full, "full", 2), (baseline, "baseline_no_memory", 1)):
        path.with_suffix(".run.json").write_text(json.dumps({
            "run_id": path.stem, "config": config,
            "backend": {"execution": {"timing_protocol_version": version}},
        }), encoding="utf-8")
    report = reporter.make_report(scenarios, full, baseline)
    assert report["timing_protocol_versions"] == {"full": 2, "baseline": 1}
    assert any("Timing protocol versions differ" in reason
               for reason in report["qualification"]["reasons"])


def test_official_metrics_and_thresholds_are_preserved(tmp_path):
    scenarios, full, baseline = fixture_files(tmp_path)
    result = reporter.make_report(scenarios, full, baseline)
    expected_scenarios, _ = reporter.load_scenarios(scenarios)
    assert result["system"] == reporter.official.evaluate(expected_scenarios, reporter.official.load_trace(full))
    assert result["comparison"]["rqr_relative_reduction_pct"] == 100
    assert result["thresholds"]["rqr_relative_reduction_pct"]["observed_pass"] is True
    assert result["thresholds"]["tsr_pct"]["observed_pass"] is True
    assert result["thresholds"]["hr_price_promo_pct"]["observed_pass"] is True
    assert result["system"]["context_carryover_rate"]["value"] == 100
    assert result["baseline"]["context_carryover_rate"]["value"] == 0
    assert "fixture_hard_case" in result["hard_case_breakdown"]
    assert not result["qualification"]["qualified_for_metrics"]
    assert result["thresholds"]["tsr_pct"]["verdict"] == "provisional"


def test_missing_turns_are_reported_instead_of_removed(tmp_path):
    scenarios, full, baseline = fixture_files(tmp_path)
    rows = full.read_text(encoding="utf-8").splitlines()
    full.write_text(rows[0] + "\n", encoding="utf-8")
    result = reporter.make_report(scenarios, full, baseline)
    assert not result["coverage"]["full"]["complete"]
    assert result["coverage"]["full"]["missing_turns"] == [
        {"scenario_id": "CONTRACT", "call": "call_1", "turn": 2},
        {"scenario_id": "CONTRACT", "call": "call_2", "turn": 1},
        {"scenario_id": "CONTRACT", "call": "call_2", "turn": 2},
    ]
    assert result["system"]["task_success_rate"]["value"] == 0


def test_zero_baseline_rqr_has_no_relative_improvement(tmp_path):
    scenarios, full, baseline = fixture_files(tmp_path)
    rows = [json.loads(line) for line in baseline.read_text(encoding="utf-8").splitlines()]
    rows[1]["questions"][0]["type"] = "confirm"
    baseline.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    result = reporter.make_report(scenarios, full, baseline)
    assert result["comparison"]["rqr_relative_reduction_pct"] is None
    assert result["thresholds"]["rqr_relative_reduction_pct"]["verdict"] == "not_evaluable"


def test_latency_drops_three_warmups_uses_official_p95_and_never_invents_voice():
    rows = [{"scenario_id": "S", "call": "call_1", "turn": i + 1,
             "latency": {"ttft_ms": 999999 if i < 3 else i, "total_ms": 999999 if i < 3 else i + 100}}
            for i in range(105)]
    result = reporter.protocol_latency(rows, {"S": {"level": "M1"}})
    assert result["n_measured_turns"] == 102
    assert result["M1"]["ttft_ms"]["p95_ms"] == reporter.official.p95(list(range(3, 105)))
    assert result["enough_samples"] is True
    assert result["M2"]["ttfa_ms"] is None
    assert result["M1"]["enough_samples"] is True
    assert result["M2"]["enough_samples"] is False


def test_mixed_levels_do_not_borrow_each_others_latency_sample_size():
    rows = [{"scenario_id": "chat" if i < 100 else "voice", "call": "call_1", "turn": i + 1,
             "latency": {"ttft_ms": 10, "total_ms": 20, "ttfa_ms": 30}} for i in range(101)]
    result = reporter.protocol_latency(rows, {"chat": {"level": "M1"}, "voice": {"level": "M2"}})
    assert result["M1"]["enough_samples"] is True
    assert result["M2"]["n_total_turns"] == 1
    assert result["M2"]["enough_samples"] is False


def test_duplicate_ids_and_unknown_trace_rows_are_rejected(tmp_path):
    scenarios, full, _ = fixture_files(tmp_path)
    values, _ = reporter.load_scenarios(scenarios)
    rows = [json.loads(line) for line in full.read_text(encoding="utf-8").splitlines()]
    full.write_text("\n".join(json.dumps(row) for row in rows + rows[:1]), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate logical turn"):
        reporter.load_trace(full, values, "full")


def test_report_cli_preserves_existing_outputs_and_does_not_call_agent(tmp_path):
    scenarios, full, baseline = fixture_files(tmp_path)
    out = tmp_path / "report.json"
    argv = ["--scenarios", str(scenarios), "--trace", str(full), "--baseline", str(baseline), "--out", str(out)]
    assert reporter.main(argv) == 3
    original = out.read_bytes()
    result = json.loads(original)
    expected_scenarios, _ = reporter.load_scenarios(scenarios)
    assert set(result) == {"n_scenarios", "system", "baseline", "comparison"}
    assert result["system"] == reporter.official.evaluate(expected_scenarios, reporter.official.load_trace(full))
    assert result["baseline"] == reporter.official.evaluate(expected_scenarios, reporter.official.load_trace(baseline))
    assert "meets_tsr_70pct" in result["comparison"]
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "fewer than 100" in summary and "Coverage" not in result
    assert reporter.main(argv) == 2
    assert out.read_bytes() == original


@pytest.mark.parametrize("mismatch", [None, "model", "reference", "scenario"])
def test_qualification_requires_matching_run_provenance(tmp_path, mismatch):
    scenarios, full, baseline = fixture_files(tmp_path)
    _, hashes = reporter.load_scenarios(scenarios)
    for path, config in ((full, "full"), (baseline, "baseline_no_memory")):
        manifest = {"run_id": path.stem, "config": config, "status": "completed",
                    "failed_turns": 0, "qualified_for_metrics": True,
                    "scenarios": [{"scenario_id": sid, "scenario_sha256": value} for sid, value in hashes.items()],
                    "backend": {"models": {"planner": "fixture-model"}, "execution": {"parameter": 0},
                                "application_sha256": "fixture-code", "environment": {"reference_sha256": "fixture-reference"}},
                    "options": {"stream": True}}
        if path == baseline:
            if mismatch == "model":
                manifest["backend"]["models"]["planner"] = "different-model"
            elif mismatch == "reference":
                manifest["backend"]["environment"].pop("reference_sha256")
            elif mismatch == "scenario":
                manifest["scenarios"][0]["scenario_sha256"] = "different-content"
        path.with_suffix(".run.json").write_text(json.dumps(manifest), encoding="utf-8")
    result = reporter.make_report(scenarios, full, baseline)
    assert result["qualification"]["qualified_for_metrics"] is (mismatch is None)
    assert result["thresholds"]["tsr_pct"]["verdict"] == ("pass" if mismatch is None else "provisional")
    # A completed short run can have valid task metrics without enough latency samples.
    assert result["thresholds"]["M1_total_ms"]["enough_samples"] is False


def test_new_dataset_can_be_discovered_and_planned_recursively():
    from datetime import date
    import sys
    sys.path.insert(0, str(ROOT / "eval"))
    from run_scenarios import load_scenario
    scenarios, _ = reporter.load_scenarios(ROOT / "tests/test_set")
    assert len(scenarios) == 51
    plans = [load_scenario(path, date(2026, 10, 15)) for path in (ROOT / "tests/test_set").rglob("*.json")]
    assert len(plans) == 51
    assert sum(len(plan["calls"]) for plan in plans) == 86
    assert sum(call["input_mode"] == "chat_teencode" for plan in plans for call in plan["calls"]) == 43
