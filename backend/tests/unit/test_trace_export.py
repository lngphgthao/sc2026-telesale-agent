import json
from pathlib import Path
from uuid import uuid4

import pytest

from src.eval.trace_export import append_trace, mask


def sample():
    return {
        "run_id": "test-run", "config": "full", "scenario_id": "fixture-01",
        "call": "call_1", "turn": 1, "customer_text": "Cho tôi gọi 0901234567",
        "agent_text": "Dạ em hỗ trợ ạ.", "questions": [], "claims": [],
        "tool_calls": [{"name": "crm.get_customer", "args": {"phone": "0901234567"}, "result": {"email": "a@b.com"}}],
        "latency": {"ttft_ms": 2, "total_ms": 2},
    }


def test_schema_validation_and_nested_pii_mask(tmp_path):
    path = tmp_path / "trace.jsonl"
    append_trace(sample(), path=str(path))
    row = json.loads(path.read_text(encoding="utf-8"))
    assert row["tool_calls"][0]["args"]["phone"] == "[REDACTED]"
    assert row["tool_calls"][0]["result"]["email"] == "[REDACTED]"
    assert "[PHONE]" in row["customer_text"]
    readable = path.with_suffix(".json").read_text(encoding="utf-8")
    assert json.loads(readable) == [row]
    assert "\n  {\n" in readable
    assert "0901234567" not in readable and "a@b.com" not in readable


def test_json_output_is_readable_idempotent_and_has_evaluator_companion(tmp_path):
    path = tmp_path / "trace.json"
    append_trace(sample(), path=str(path))
    append_trace(sample(), path=str(path))
    rows = json.loads(path.read_text(encoding="utf-8"))
    assert len(rows) == 1
    second = {**sample(), "turn": 2}
    append_trace(second, path=str(path))
    rows = json.loads(path.read_text(encoding="utf-8"))
    raw_rows = [json.loads(line) for line in path.with_suffix(".jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows == raw_rows and [row["turn"] for row in rows] == [1, 2]
    assert "Dạ em hỗ trợ ạ." in path.read_text(encoding="utf-8")


def test_invalid_schema_rejected_before_append():
    row = sample()
    row["config"] = "production"
    path = Path(__file__).with_name(f"trace-{uuid4().hex}.jsonl")
    with pytest.raises(ValueError, match="trace schema"):
        append_trace(row, path=str(path))
    assert not path.exists()


def test_call_brief_condition_is_enforced():
    row = sample()
    row.update(call="call_2", turn=1)
    with pytest.raises(ValueError, match="call_brief_latency_ms"):
        append_trace(row, path=str(Path(__file__).with_name(f"trace-{uuid4().hex}.jsonl")))


def test_mask_nested_structures():
    assert mask({"memory_writes": [{"customer_id": "C123", "value": "phone 0901234567"}]}) == {
        "memory_writes": [{"customer_id": "[REDACTED]", "value": "phone [PHONE]"}]
    }


def test_evidence_hashes_are_not_mistaken_for_phone_numbers():
    fingerprint = "a" * 20 + "0901234567" + "b" * 34
    assert len(fingerprint) == 64
    result = mask({"customer_input_sha256": fingerprint, "customer_fingerprint": fingerprint,
                   "customer_phone": "0901234567", "message": "call 0901234567"})
    assert result["customer_input_sha256"] == fingerprint and result["customer_fingerprint"] == fingerprint
    assert result["customer_phone"] == "[REDACTED]" and "0901234567" not in result["message"]
