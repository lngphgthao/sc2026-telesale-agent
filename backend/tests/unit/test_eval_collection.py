"""Contracts for collection failures; these fixtures do not benchmark the agent."""
import argparse
import importlib.util
import json
from pathlib import Path

from langchain_core.messages import AIMessage, HumanMessage
import pytest

from fastapi import HTTPException

from src.eval.service import replay_or_reject
from src.eval.trace_capture import capture_turn, memory_writes_from_calls, tool_failures
from src.eval.trace_export import append_trace, mask_known, prepare_trace
from src.eval.trace_extractors import extract_claims, extract_questions, extract_facts_used

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("collection_runner", ROOT / "eval/run_scenarios.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
from check_dataset import inspect_dataset
from validate_trace import inspect_trace


def test_questions_and_claims_do_not_conflate_unrelated_slots():
    assert [q["slot"] for q in extract_questions("Mình cho em xin địa chỉ nhận hàng nhé?")] == ["address"]
    assert [q["slot"] for q in extract_questions("Giá mẫu này bao nhiêu tiền ạ?")] == ["price_quoted_vnd"]
    assert [q["slot"] for q in extract_questions("Bảo hành bao lâu ạ?")] == ["warranty_months"]
    values = {(c["field"], c["value"]) for c in extract_claims("Được đổi trả 7 ngày kể từ ngày nhận hàng, phí đổi size 30 nghìn đồng.", [])}
    assert ("return_days", 7) in values and ("delivery_days", 7) not in values
    assert ("exchange_fee_vnd", 30000) in values and ("exchange_fee_vnd", 7) not in values
    assert extract_facts_used("Giá hiện tại 5 triệu đồng.", [], {"facts_available_for_trace": {"budget_vnd": 5000000}}) == []


def test_missing_brief_and_extractor_failure_preserve_actual_execution(monkeypatch):
    import src.eval.trace_capture as capture
    state = {"messages": [HumanMessage(content="actual input"), AIMessage(content="actual answer")], "session_id": "S000001", "session_ended": False}
    metadata = {"run_id": "contract", "config": "full", "scenario_id": "S", "call": "call_2", "turn": 1}
    row, evidence = capture_turn(state, metadata, 1000000, 2000000)
    assert row["call_brief_latency_ms"] is None and evidence["call_brief_missing_reason"]
    def broken(_):
        raise ValueError("extractor unavailable")
    monkeypatch.setattr(capture, "extract_questions", broken)
    row, evidence = capture_turn(state, metadata, 1000000, 2000000)
    assert row is None and evidence["graph_completed"] is True
    assert evidence["execution_record"]["agent_text"] == "actual answer"
    assert evidence["execution_record"]["questions"] is None
    assert evidence["export_errors"][0]["field"] == "questions"


def test_memory_writes_come_from_this_turn():
    calls = [
        {"name": "memory.write", "args": {"key": "budget_vnd", "value": 5000000, "op": "set"},
         "result": {"status": "queued_for_session_commit", "customer_id": "C1"}},
        {"name": "memory.write", "args": {"key": "competitor_price_vnd", "value": 1, "op": "set"},
         "result": {"status": "accepted", "customer_id": "C1"}},
        {"name": "memory.write", "args": {"key": "address", "value": "x"}, "result": {"status": "rejected"}},
        {"name": "inventory.check", "args": {"sku": "SKU"}, "result": {"in_stock": True}},
    ]
    assert memory_writes_from_calls(calls, "call_1#turn2") == [
        {"key": "budget_vnd", "value": 5000000, "op": "set", "customer_id": "C1", "source": "call_1#turn2"},
        {"key": "competitor_price_vnd", "value": 1, "op": "set", "customer_id": "C1", "source": "call_1#turn2"},
    ]


def test_business_errors_do_not_become_infrastructure_failures():
    calls = [{"name": "order.create", "result": {"status": "rejected", "error": "out_of_stock"}},
             {"name": "inventory.check", "result": {"status": "error", "error": "connection_timeout"}}]
    assert [f["category"] for f in tool_failures(calls)] == ["business", "infrastructure"]


def test_export_gap_remains_visible_in_coverage(tmp_path):
    path = tmp_path / "full.jsonl"
    row = {"run_id": "unit", "config": "full", "scenario_id": "S", "call": "call_1", "turn": 2,
           "customer_text": "second", "agent_text": "actual", "questions": [], "claims": [], "tool_calls": [],
           "memory_writes": [], "latency": {"ttft_ms": 1, "total_ms": 1}}
    append_trace(row, path=str(path), pretty=False)
    append_trace(row, path=str(path), pretty=False)
    result = inspect_trace(path, {"S": {"calls": {"call_1": {"customer_turns": ["first", "second"]}}}}, "full")
    assert len(result["rows"]) == 1
    assert result["schema_valid"] and not result["complete"]
    assert result["coverage"]["missing_turns"] == [
        {"scenario_id": "S", "call": "call_1", "turn": 1},
        {"scenario_id": "S", "call": "call_1", "turn": 3},
    ]


def test_seed_history_has_no_invented_format_and_duplicate_ids_fail(tmp_path):
    scenario = {"scenario_id": "S", "customer_phone": "0900000000", "customer_name": "Fixture",
                "calls": {"call_1": {"customer_turns": ["actual"], "seed_history": [{"unknown_btc_format": True}]}}}
    (tmp_path / "one.json").write_text(json.dumps(scenario), encoding="utf-8")
    entries = inspect_dataset(tmp_path)
    assert entries[0]["status"] == "unsupported" and "unsupported seed_history" in entries[0]["errors"][0]
    assert entries[0]["planned_turns"] == 1 and "plan" not in entries[0]
    del scenario["calls"]["call_1"]["seed_history"]
    for name in ("one", "two"):
        (tmp_path / f"{name}.json").write_text(json.dumps(scenario), encoding="utf-8")
    assert [e["status"] for e in inspect_dataset(tmp_path)] == ["ready", "invalid"]


@pytest.mark.parametrize("failure", ["export", "interrupt"])
def test_runner_preserves_execution_and_accounts_for_unstarted_scenarios(tmp_path, monkeypatch, failure):
    from src.eval.environment import reference_digest
    folder = tmp_path / "scenarios"
    folder.mkdir()
    for sid in ("A", "B"):
        (folder / f"{sid}.json").write_text(json.dumps({"scenario_id": sid, "customer_phone": "0900000000", "customer_name": "Fixture",
            "calls": {"call_1": {"customer_turns": ["first", "second"], "success_if": {"must_say": ["SECRET-GRADING"]}}}}), encoding="utf-8")
    calls = []
    class Backend:
        def __init__(self, *args): pass
        def close(self): pass
        def request(self, method, path, payload=None):
            if path.endswith("status"):
                return {"protocol": 1, "isolated_storage": True, "environment": {"reference_sha256": reference_digest()},
                        "capabilities": dict.fromkeys(("full_graph", "baseline_memory_gate", "at_most_once_turns", "trace_from_same_execution"), True)}
            assert "SECRET-GRADING" not in json.dumps(payload) and "memory_expectation" not in json.dumps(payload)
            if path.endswith("scenarios"): return {"context_id": "unit"}
            if path.endswith("calls"): return {"session_id": "S000001"}
            calls.append(payload)
            if failure == "interrupt": raise KeyboardInterrupt()
            meta = payload["eval_metadata"]
            return {"reply": "actual business error answer", "eval_trace": None,
                    "eval_evidence": {"graph_completed": True, "finalized": payload["session_ended"], "export_status": "failed",
                                      "export_errors": [{"field": "claims"}], "execution_record": {"agent_text": "actual business error answer"}}}
    monkeypatch.setattr(runner, "Backend", Backend)
    monkeypatch.setenv("SC2026_EVAL_TOKEN", "unit-token")
    args = argparse.Namespace(out=tmp_path / "full.jsonl", run_id="unit", config="full", timeout=1, transport_retries=0,
          scenario=None, scenarios=folder, overwrite=False, backend="http://localhost:8000", env_file=tmp_path / "absent", compare_to=None)
    result = runner.run(args)
    report = json.loads((tmp_path / "full.run.json").read_text(encoding="utf-8"))
    assert report["expected_turns"] == 6
    if failure == "interrupt":
        assert result == 130 and len(calls) == 1
        assert report["unexecuted_turns"] == 5 and report["failed_turns"] == 1
        assert report["scenarios"][1]["status"] == "interrupted"
    else:
        assert result == 3 and len(calls) == 6
        assert report["runner_completed"] and report["completed_agent_turns"] == 6
        assert report["traced_turns"] == 0 and report["failed_turns"] == 6
        assert not report["qualified_for_metrics"]


def test_shared_phone_change_and_baseline_isolation():
    previous = "a" * 64
    other = "b" * 64
    loaded_other = {
        "prior_episode_session_ids": ["S000001"],
        "profile_source_session_ids": [],
        "profile_fact_keys": [],
        "customer_fingerprint": other,
        "identity_resolution": {"status": "resolved"},
    }
    assert "Loaded another caller's memory on a shared phone" in runner.continuity_errors(
        loaded_other, "S000001", previous, "full"
    )
    same_caller = {**loaded_other, "customer_fingerprint": previous}
    assert runner.continuity_errors(same_caller, "S000001", previous, "full") == []
    missing = {**same_caller, "prior_episode_session_ids": []}
    assert "Previous call memory was not loaded" in runner.continuity_errors(
        missing, "S000001", previous, "full"
    )
    unresolved = {**missing, "customer_fingerprint": None, "identity_resolution": {"status": "ambiguous"}}
    assert runner.continuity_errors(unresolved, "S000001", previous, "full") == []
    assert "Baseline loaded cross-session memory" in runner.continuity_errors(
        loaded_other, "S000001", previous, "baseline_no_memory"
    )
    isolated = {**loaded_other, "prior_episode_session_ids": [], "customer_fingerprint": other}
    assert runner.continuity_errors(isolated, "S000001", previous, "baseline_no_memory") == []


def test_succeeded_retry_returns_the_stored_response():
    stored = {"request_hash": "abc", "state": "succeeded", "response_json": {"reply": "already ran"}, "error": None}
    assert replay_or_reject(stored, "abc") == {"reply": "already ran"}
    with pytest.raises(HTTPException) as different:
        replay_or_reject(stored, "other")
    assert different.value.status_code == 409
    with pytest.raises(HTTPException) as running:
        replay_or_reject({**stored, "state": "running"}, "abc")
    assert running.value.status_code == 409


def test_nested_pii_is_masked_and_valid_jsonl_rejects_raw_phone(tmp_path):
    masked = mask_known(
        {"customer": {"phone": "0901234567", "name": "Lan"}, "note": "api_key=super-secret"},
        ["Lan"],
    )
    encoded = json.dumps(masked, ensure_ascii=False)
    assert "0901234567" not in encoded and "Lan" not in encoded and "super-secret" not in encoded
    row = {
        "run_id": "unit", "config": "full", "scenario_id": "S", "call": "call_1", "turn": 1,
        "customer_text": "Số của mình là 0901234567", "agent_text": "Em đã ghi nhận.",
        "questions": [], "claims": [], "tool_calls": [], "memory_writes": [],
        "latency": {"ttft_ms": 1, "total_ms": 1}, "customer_input_mode": "clean",
    }
    path = tmp_path / "full.jsonl"
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    inspected = inspect_trace(path, {"S": {"calls": {"call_1": {"customer_turns": ["Số của mình là 0901234567"]}}}}, "full")
    assert not inspected["schema_valid"]
    cleaned = prepare_trace(row)
    assert "0901234567" not in json.dumps(cleaned, ensure_ascii=False)
    clean_path = tmp_path / "clean.jsonl"
    closing = {**cleaned, "turn": 2, "customer_text": ""}
    clean_path.write_text("\n".join(json.dumps(item, ensure_ascii=False) for item in (cleaned, closing)) + "\n", encoding="utf-8")
    accepted = inspect_trace(clean_path, {"S": {"calls": {"call_1": {"customer_turns": [cleaned["customer_text"]]}}}}, "full")
    assert accepted["schema_valid"] and accepted["complete"]


def test_wrong_agent_answer_is_still_written(tmp_path, monkeypatch):
    from src.eval.environment import reference_digest
    folder = tmp_path / "scenarios"
    folder.mkdir()
    message = "Giá mẫu này bao nhiêu?"
    reply = "Giá là 1 đồng."
    (folder / "A.json").write_text(json.dumps({
        "scenario_id": "A", "customer_phone": "0900000000", "customer_name": "Fixture",
        "calls": {"call_1": {"customer_turns": [message], "success_if": {"must_say": ["SECRET-GRADING"]}}},
    }), encoding="utf-8")
    row = {
        "run_id": "unit", "config": "full", "scenario_id": "A", "call": "call_1", "turn": 1,
        "customer_text": message, "agent_text": reply, "questions": [],
        "claims": [{"field": "price_quoted_vnd", "value": 1, "text": reply}],
        "tool_calls": [], "memory_writes": [], "latency": {"ttft_ms": 4, "total_ms": 4},
        "customer_input_mode": "clean",
    }
    evidence = {
        "graph_completed": True, "finalized": True, "tools_match_database": True,
        "executed_tool_count": 0, "customer_input_sha256": runner.digest(message),
        "response_text_sha256": runner.digest(reply), "tool_calls_sha256": runner.digest([]),
        "customer_fingerprint": "c" * 64, "identity_resolution": {"status": "resolved"},
        "prior_episode_session_ids": [], "profile_fact_keys": [], "functional_issues": [],
        "export_errors": [], "extractor": {"metric_ready": False},
    }

    class Backend:
        def __init__(self, *args):
            pass
        def close(self):
            pass
        def request(self, method, path, payload=None):
            if path.endswith("status"):
                return {"protocol": 1, "isolated_storage": True, "environment": {"reference_sha256": reference_digest()},
                        "capabilities": dict.fromkeys(("full_graph", "baseline_memory_gate", "at_most_once_turns", "trace_from_same_execution"), True)}
            assert "SECRET-GRADING" not in json.dumps(payload)
            if path.endswith("scenarios"):
                return {"context_id": "unit"}
            if path.endswith("calls"):
                return {"session_id": "S000001"}
            return {"reply": reply, "eval_trace": {**row, "turn": payload["eval_metadata"]["turn"]}, "eval_evidence": evidence,
                    "execution_status": {"status": "completed"}}

    monkeypatch.setattr(runner, "Backend", Backend)
    monkeypatch.setenv("SC2026_EVAL_TOKEN", "unit-token")
    args = argparse.Namespace(out=tmp_path / "full.jsonl", run_id="unit", config="full", timeout=1, transport_retries=0,
          scenario=None, scenarios=folder, overwrite=False, backend="http://localhost:8000", env_file=tmp_path / "absent",
          compare_to=None, stream=False)
    assert runner.run(args) == 3
    stored = json.loads((tmp_path / "full.jsonl").read_text(encoding="utf-8"))
    assert stored["agent_text"] == reply
    assert stored["claims"][0]["value"] == 1
