"""Báo cáo latency dùng fixtures tổng hợp, không phải bằng chứng benchmark."""

import importlib.util
import json
from pathlib import Path


def reporter():
    root = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location("latency_report", root / "eval/latency_report.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_run(tmp_path, label, times, version=2):
    folder = tmp_path / label
    folder.mkdir()
    manifest = {
        "config": "full", "status": "completed", "attempted_turns": len(times),
        "backend": {"models": {"model": "fixture"}, "reference_runtime_sha256": "reference"},
        "scenarios": [{"scenario_id": "FIXTURE", "scenario_sha256": "same-scenario"}],
    }
    (folder / "full.run.json").write_text(json.dumps(manifest), encoding="utf-8")
    rows = []
    for turn, seconds in enumerate(times, 1):
        rows.append({
            "category": "execution", "scenario_id": "FIXTURE", "call": "call_1", "turn": turn,
            "http_seconds": seconds,
            "evidence": {
                "timing_protocol_version": version,
                "completion_status": "incomplete" if turn == 2 else "completed",
                "marks_ms": {"first_answer": seconds * 1000, "last_answer": seconds * 1000},
                "spans": [{"name": "tool.inventory.check", "duration_ms": 50,
                           "exclusive_ms": 20, "status": "ok"}],
            },
        })
    (folder / "full.diagnostics.jsonl").write_text(
        "\n".join(json.dumps(row) for row in rows), encoding="utf-8",
    )
    return folder / "full.run.json"


def test_latency_report_keeps_incomplete_and_slow_executions(tmp_path):
    before = write_run(tmp_path, "before", [2, 100, 4])
    after = write_run(tmp_path, "after", [1, 10, 2])
    result = reporter().build_report(before, after)
    assert result["matched_turns"] == 3
    assert result["metrics"]["http_seconds"]["before"]["p95"] == 100
    assert result["metrics"]["http_seconds"]["after"]["mean"] == 13 / 3
    assert result["after"]["completion_status"] == {"completed": 2, "incomplete": 1}
    assert result["after"]["spans"]["tool.inventory.check"]["calls"] == 3


def test_latency_report_does_not_compare_different_timing_protocols(tmp_path):
    before = write_run(tmp_path, "before", [2], version=1)
    after = write_run(tmp_path, "after", [1], version=2)
    result = reporter().build_report(before, after)
    assert result["comparability"]["timing_protocol"] is False
    assert result["metrics"]["ttft_seconds"]["before"]["n"] == 0
    assert result["metrics"]["http_seconds"]["before"]["n"] == 1


def test_fast_path_report_distinguishes_old_diagnostics_from_skips(tmp_path):
    before = write_run(tmp_path, "before", [2, 3, 4])
    after = write_run(tmp_path, "after", [1, 2, 3])
    diagnostics = after.with_name("full.diagnostics.jsonl")
    rows = [json.loads(line) for line in diagnostics.read_text().splitlines()]
    rows[0]["evidence"].update(
        fast_path_decisions={"read": 1, "reply": 1},
        output_review_method="deterministic_price_stock",
        output_review_passed=True, reply_source="planner",
    )
    rows[1]["evidence"]["fast_path_decisions"] = {"skip.pending_need": 2}
    rows[2]["evidence"]["fast_path_decisions"] = {}
    diagnostics.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    result = reporter().build_report(before, after)
    assert result["before"]["fast_path"]["diagnostic_turns"] == 0
    assert result["before"]["fast_path"]["not_attempted_turns"] == 0
    assert result["after"]["fast_path"] == {
        "diagnostic_turns": 3, "attempted_turns": 2, "not_attempted_turns": 1,
        "read_turns": 1, "reply_turns": 1, "approved_turns": 1,
        "decisions": {"read": 1, "reply": 1, "skip.pending_need": 2},
    }
    rows[0]["evidence"].update(output_review_passed=False, reply_source="fallback")
    diagnostics.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    assert reporter().build_report(before, after)["after"]["fast_path"]["approved_turns"] == 0
