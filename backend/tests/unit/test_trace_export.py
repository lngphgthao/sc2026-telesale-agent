import json
from pathlib import Path
from uuid import uuid4

import pytest

from src.eval.trace_export import append_trace, mask, prepare_trace


def sample():
    return {
        "run_id": "test-run", "config": "full", "scenario_id": "fixture-01",
        "call": "call_1", "turn": 1, "customer_text": "Cho tôi gọi 0901234567",
        "agent_text": "Dạ em hỗ trợ ạ.", "questions": [], "claims": [],
        "tool_calls": [{"name": "crm.get_customer", "args": {"phone": "0901234567"}, "result": {"email": "a@b.com"}}],
        "latency": {"ttft_ms": 2, "total_ms": 2},
    }


def test_export_drops_fields_the_schema_does_not_declare(tmp_path):
    row = sample()
    row["debug"] = {"internal": True}
    row["latency"]["extractor_ms"] = 9
    row["tool_calls"][0].update(duration_ms=12, status="success", error="ignored")
    path = tmp_path / "trace.jsonl"
    append_trace(row, path=str(path))
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert "debug" not in saved and set(saved["latency"]) == {"ttft_ms", "total_ms"}
    assert set(saved["tool_calls"][0]) == {"name", "args", "result"}
    assert saved["tool_calls"][0]["result"]["email"] == "[REDACTED]"


def test_schema_validation_and_nested_pii_mask(tmp_path):
    path = tmp_path / "trace.jsonl"
    append_trace(sample(), path=str(path))
    row = json.loads(path.read_text(encoding="utf-8"))
    assert row["tool_calls"][0]["args"]["phone"] == "0901234567"  # BTC: executed args keep real values
    assert row["tool_calls"][0]["result"]["email"] == "[REDACTED]"
    assert "[PHONE]" in row["customer_text"]
    readable = path.with_suffix(".json").read_text(encoding="utf-8")
    assert json.loads(readable) == [row]
    assert "\n  {\n" in readable
    assert "a@b.com" not in readable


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


def test_missing_call_brief_is_nullable_under_official_schema(tmp_path):
    row = sample()
    row.update(call="call_2", turn=1, call_brief_latency_ms=None)
    path = tmp_path / "trace.jsonl"
    append_trace(row, path=str(path))
    assert json.loads(path.read_text(encoding="utf-8"))["call_brief_latency_ms"] is None


def test_mask_nested_structures():
    assert mask({"memory_writes": [{"customer_id": "C123", "value": "phone 0901234567"}]}) == {
        "memory_writes": [{"customer_id": "[REDACTED]", "value": "phone [PHONE]"}]
    }


def test_run_id_dates_are_not_masked_as_phone_numbers():
    run_id = "sample02-20261101-001707"
    assert mask({"run_id": run_id, "customer_text": "Gọi 0901234567 nhé"})["run_id"] == run_id


def test_evidence_hashes_are_not_mistaken_for_phone_numbers():
    fingerprint = "a" * 20 + "0901234567" + "b" * 34
    assert len(fingerprint) == 64
    result = mask({"customer_input_sha256": fingerprint, "customer_fingerprint": fingerprint,
                   "customer_phone": "0901234567", "message": "call 0901234567"})
    assert result["customer_input_sha256"] == fingerprint and result["customer_fingerprint"] == fingerprint
    assert result["customer_phone"] == "[REDACTED]" and "0901234567" not in result["message"]


def test_vault_and_export_share_detectors():
    from src.graph.privacy import PrivacyVault, abbreviate_phone

    phone = "0901234567"
    payload = {
        "phone": phone,
        "channel_identity": "zalo-user-42",
        "customer_fingerprint": "ab" * 32,
        "note": "giao toi 12 Nguyen Trai, Quan 1. Call 0901234567.",
    }
    vault = PrivacyVault()
    vault.learn(payload)
    encoded = vault.encode(payload)
    blob = json.dumps(encoded, ensure_ascii=False)
    phone_token = vault.forward[phone]
    assert phone_token.startswith("[PRIVATE_")
    assert blob.count(phone_token) >= 2
    assert "zalo-user-42" not in blob
    assert "12 Nguyen Trai" not in blob
    assert phone not in blob

    exported = mask(payload)
    assert exported["phone"] == "[REDACTED]"
    assert exported["channel_identity"] == "[REDACTED]"
    assert exported["customer_fingerprint"] == "ab" * 32
    assert exported["note"].count("[PHONE]") == 1
    assert "[ADDRESS]" in exported["note"]
    assert phone not in exported["note"]
    assert "12 Nguyen Trai" not in exported["note"]
    assert abbreviate_phone(phone) == "090***4567"
    assert abbreviate_phone("+84901234567") == "none"


def test_grading_trace_keeps_address_and_phone_but_never_cccd_or_account_numbers():
    address = "12 Nguyen Trai, Thanh Xuan, Ha Noi"
    row = sample()
    row["customer_text"] = f"Giao tới {address}. CCCD 079203001234, số 19036612345678 nhé"
    row["agent_text"] = "Dạ em ghi nhận 19036612345678 ạ."
    row["tool_calls"] = [{"name": "order.create", "args": {
        "phone": "0901234567", "address": address, "note": "stk 19036612345678"}}]
    row["memory_writes"] = [
        {"key": "address", "value": address, "op": "set", "source": "call_1#turn1", "customer_id": "C001"},
        {"key": "note", "value": "cccd 079203001234", "op": "set", "source": "call_1#turn1", "customer_id": "C001"},
        {"key": "account_number", "value": 778899, "op": "set", "source": "call_1#turn1", "customer_id": "C001"},
    ]
    cleaned = prepare_trace(row, pii_values=(address, "0901234567"))
    args = cleaned["tool_calls"][0]["args"]
    assert args["phone"] == "0901234567" and args["address"] == address
    assert cleaned["memory_writes"][0]["value"] == address
    assert cleaned["memory_writes"][0]["customer_id"] == "[REDACTED]"
    assert address not in cleaned["customer_text"]
    blob = json.dumps(cleaned, ensure_ascii=False)
    for secret in ("079203001234", "19036612345678", "778899"):
        assert secret not in blob
    assert prepare_trace(cleaned) == cleaned  # evaluate.py and validate_trace.py rely on this


def test_order_line_models_are_exported_as_objects_not_their_repr():
    from src.tools.tool_repository import OrderLineInput

    row = sample()
    row["tool_calls"] = [{"name": "order.create", "args": {"lines": [OrderLineInput(sku="SKU-AP-X", qty=1, price_vnd=100)]}}]
    lines = prepare_trace(row)["tool_calls"][0]["args"]["lines"]
    assert lines == [{"sku": "SKU-AP-X", "qty": 1, "price_vnd": 100}]
