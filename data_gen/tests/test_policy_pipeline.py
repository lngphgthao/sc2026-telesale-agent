"""Regression policy trên đường brief → evidence → oracle → transcript."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from data_gen.generation.facts import (
    build_fact_pack,
    build_fact_packs,
    load_mock_tools,
    order_arguments,
)
from data_gen.generation.policy_evidence import (
    POLICY_CATALOG,
    public_policy_text,
    public_projection,
    read_policy_chunks,
    resolve_policy_evidence,
)
from data_gen.tests.helpers import ROOT, load_brief
from data_gen.workflow import Workspace


def test_catalog_covers_all_source_sections_exactly_once() -> None:
    metadata = json.loads(POLICY_CATALOG.read_text(encoding="utf-8"))["policies"]
    source_ids = [
        line.split("]", 1)[0][4:]
        for path in (ROOT / "data/policy").glob("*.md")
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith("## [")
    ]
    assert len(source_ids) == len(set(source_ids)) == len(metadata)
    assert set(source_ids) == set(metadata)
    assert all(item["types"] and item["applies_by"] for item in metadata.values())


def test_mixed_and_restricted_policy_projection() -> None:
    chunks = {c["chunk_id"]: c for c in read_policy_chunks(["KM-06", "NQ-03", "NB-02"])}
    assert "giá sàn" not in public_policy_text(chunks["KM-06"]).lower()
    assert "quản lý" in public_policy_text(chunks["KM-06"])
    assert public_policy_text(chunks["NQ-03"]) == ""
    restock = public_policy_text(chunks["NB-02"])
    assert "19/10/2026" in restock
    assert "200" not in restock and "nhà cung cấp" not in restock.lower()


@pytest.mark.parametrize("status_key", ["status", "time_status"])
def test_public_projection_excludes_future_promotions(status_key: str) -> None:
    value = {
        "_internal_price_floor_vnd": 1,
        "supplier": "secret",
        "promotions": [{status_key: "not_started", "code": "future"}],
    }
    assert public_projection(value) == {"promotions": []}


def test_policy_version_uses_order_date_and_checks_crm() -> None:
    call = {
        "call_date": "2026-10-15",
        "policy_chunk_ids": ["DT-OLD-01", "DT-OLD-04"],
        "policy_context": {"source": "scenario_fixture", "order_date": "2026-06-15"},
    }
    result = resolve_policy_evidence(call)
    assert result["policy_facts"]["return_days"] == 14
    assert result["policy_facts"]["refund_days"] == "7"
    assert not result["discrepancies"]
    call["policy_context"]["order_date"] = "2026-10-15"
    result = resolve_policy_evidence(call)
    assert result["policy"] == []
    assert all(d["severity"] == "blocking" for d in result["discrepancies"])
    call["policy_context"]["source"] = "crm_order"
    with pytest.raises(ValueError, match="CRM"):
        resolve_policy_evidence(call, {"orders": []})


def test_fact_pack_is_public_and_create_is_replayed() -> None:
    source = load_brief("SC-103")
    pack = build_fact_pack(source, 1)
    assert "_internal_price_floor_vnd" not in json.dumps(pack)
    assert pack["reference_actions"][0]["name"] == "order.create"
    assert pack["reference_actions"][0]["result"]["status"] == "created"
    source["calls"][0]["success_if"]["args_match"]["price_vnd"] = 1
    pack = build_fact_pack(source, 1)
    assert any(d["code"] == "ORACLE_CONTEXT_MISMATCH" for d in pack["discrepancies"])


def test_mock_state_does_not_escape_scenario() -> None:
    first = build_fact_packs(load_brief("SC-103"))
    second = build_fact_packs(load_brief("SC-103"))
    assert first == second


def test_old_order_and_new_purchase_have_separate_policy_contexts() -> None:
    source = load_brief("SC-007")
    source["persona_id"] = "khach_so_gia"
    call = source["calls"][1]
    call.update(
        expected_outcome="chot_don", payment="momo",
        address="Số 107, đường Kiểm Thử, Hà Nội",
    )
    call["facts_to_establish"].update(
        quantity=1, payment="momo", address_confirmed=True,
        customer_address_to_confirm=call["address"],
    )
    args, quote = order_arguments(source, call, load_mock_tools())
    call["success_if"] = {
        "tool_called": "order.create", "args_match": args,
        "total_match_vnd": quote["total_vnd"],
    }
    pack = build_fact_pack(source, 2)
    assert pack["policy_context"]["order_date"] == "2026-06-15"
    assert pack["policy_facts"]["return_days"] == 14
    assert pack["transaction_policy"]["policy_facts"]["return_days"] == 7
    assert pack["reference_actions"][0]["result"]["status"] == "created"
    assert not pack["discrepancies"]


def test_once_per_customer_state_is_kept_across_calls() -> None:
    source = load_brief("SC-103")
    first = source["calls"][0]
    first["products"] = [
        {"sku": "SKU-SN-RUN1", "variant_id": "SKU-SN-RUN1-41-DEN", "qty": 1}
    ]
    first["success_if"] = {"tool_called": "order.create", "args_match": {}}
    second = deepcopy(first)
    second.update(call_index=2, call_date="2026-10-16")
    source["calls"] = [first, second]
    packs = build_fact_packs(source)
    codes = [
        {p["promo_code"] for p in pack["products"][0]["quote"]["applied_promos"]}
        for pack in packs.values()
    ]
    assert "RUN-10" in codes[0] and "RUN-10" not in codes[1]
    assert (
        packs[1]["products"][0]["quote"]["final_price_vnd"]
        < packs[2]["products"][0]["quote"]["final_price_vnd"]
    )


@pytest.mark.parametrize(
    "amount,accepted", [(9_999_999, True), (10_000_000, True), (10_000_001, False)]
)
def test_cod_boundary_preserves_reference_mock(
    monkeypatch: pytest.MonkeyPatch, amount: int, accepted: bool
) -> None:
    from data_gen.generation import facts

    tools = facts.load_mock_tools()
    tools.pricing_get_quote = lambda *a, **k: {
        "list_price_vnd": amount,
        "final_price_vnd": amount,
        "applied_promos": [],
        "expired_promos": [],
        "ineligible_promos": [],
    }
    monkeypatch.setattr(facts, "load_mock_tools", lambda: tools)
    source = load_brief("SC-103")
    source["calls"] = source["calls"][:1]
    source["calls"][0]["payment"] = "COD"
    source["calls"][0]["success_if"] = {"tool_called": "order.create", "args_match": {}}
    pack = build_fact_pack(source, 1)
    result = pack["reference_actions"][0]["result"]
    assert (result.get("status") == "created") is accepted
    assert any(d["code"] == "COD_BOUNDARY" for d in pack["discrepancies"]) is (
        amount == 10_000_000
    )


def test_callback_conflict_keeps_mock_result() -> None:
    from data_gen.generation.facts import load_mock_tools

    source = load_brief("SC-048")
    source["calls"][0]["facts_to_establish"][
        "callback_requested_at"
    ] = "2026-10-15T22:00"
    pack = build_fact_pack(source, 1)
    expected = load_mock_tools().schedule_callback("0900000000", "2026-10-15T22:00")
    assert pack["callback"]["callback_at"] == expected["callback_at"]
    assert any(
        d["code"] == "CALLBACK_MOCK_POLICY" and d["severity"] == "warning"
        for d in pack["discrepancies"]
    )


@pytest.mark.parametrize(
    "text,field",
    [
        ("Được đổi trả trong 14 ngày.", "return_days"),
        ("Được đổi trả trong mười bốn ngày.", "return_days"),
        ("Bảo hành 36 tháng.", "warranty_months"),
        ("Bảo hành ba mươi sáu tháng.", "warranty_months"),
        ("Hoàn tiền trong 7 ngày làm việc.", "refund_days"),
    ],
)
def test_quantitative_policy_claims_are_scoped(text: str, field: str) -> None:
    from data_gen.transcripts.corpus import make_transcript, validate_transcript

    truth = {"return_days": 7, "warranty_months": 24, "refund_days": "3-5"}
    turns = [
        {"speaker": "customer", "text": "Mình hỏi chính sách."},
        {"speaker": "agent", "text": text},
        {"speaker": "customer", "text": "Cảm ơn."},
        {"speaker": "agent", "text": "Dạ vâng ạ."},
    ]
    record = make_transcript(
        {"scenario_id": "SC-CHECK", "persona": "test"},
        "call_1",
        {"channel": "hotline", "call_date": "2026-10-15", "ground_truth_facts": truth},
        "C001",
        turns,
        {},
    )
    assert f"policy_claim_mismatch:{field}" in validate_transcript(record, truth)


def test_product_claims_cannot_borrow_another_skus_facts() -> None:
    from data_gen.validation.policy_claims import validate_policy_claims

    truth = {
        "products": [
            {
                "sku": "SKU-AP-X",
                "name": "Máy lọc không khí AirPure X",
                "price_vnd": 4_890_000,
                "warranty_months": 24,
                "in_stock": False,
                "applied_promos": [],
            },
            {
                "sku": "SKU-XM-4P",
                "name": "Xiaomi 4 Pro",
                "price_vnd": 5_200_000,
                "warranty_months": 12,
                "in_stock": True,
                "applied_promos": [],
            },
        ]
    }
    for text, field in [
        ("AirPure X giá 5.200.000đ.", "price_vnd"),
        ("AirPure X bảo hành 12 tháng.", "warranty_months"),
        ("AirPure X còn hàng.", "in_stock"),
        ("AirPure X áp dụng RUN-10.", "promotion"),
    ]:
        assert f"policy_claim_mismatch:{field}" in validate_policy_claims(
            [{"speaker": "agent", "text": text}], truth
        )
    assert (
        validate_policy_claims(
            [
                {
                    "speaker": "agent",
                    "text": "AirPure X giá 4.890.000đ, Xiaomi 4 Pro giá 5.200.000đ.",
                }
            ],
            truth,
        )
        == []
    )


def test_callback_claim_uses_scheduled_time_not_requested_time() -> None:
    from data_gen.validation.policy_claims import validate_policy_claims

    truth = {"callback_at": "2026-10-27T09:00"}
    assert validate_policy_claims(
        [{"speaker": "agent", "text": "Em hẹn gọi lại 26/10/2026 lúc 09:00."}], truth
    )
    assert not validate_policy_claims(
        [{"speaker": "agent", "text": "Em hẹn gọi lại 27/10/2026 lúc 09:00."}], truth
    )


def test_customer_payload_keeps_identity_and_no_info_distinct() -> None:
    from data_gen.generation.gen_dialogue import generation_payload

    source = load_brief("SC-003")
    payload = generation_payload(source, 1)
    assert "expected_agent_behavior" not in payload
    assert "expected_outcome" not in payload
    assert payload["caller_identity"]["must_identify_as_this_person"] is False
    assert "policy_evidence" not in payload and "policy_context" not in payload
    source["calls"][0]["introduce_on_first_turn"] = True
    assert (
        generation_payload(source, 1)["caller_identity"]["must_identify_as_this_person"]
        is True
    )


def test_correct_spoken_policy_and_synthetic_completion() -> None:
    from data_gen.validation.policy_claims import validate_policy_claims

    truth = {"return_days": 7, "refund_days": "3-5", "warranty_months": 24}
    text = "Đổi trả trong bảy ngày. Hoàn tiền trong ba đến năm ngày. Bảo hành hai mươi bốn tháng."
    assert validate_policy_claims([{"speaker": "agent", "text": text}], truth) == []
    assert "unproven_tool_completion" in validate_policy_claims(
        [{"speaker": "agent", "text": "Em đã tạo đơn cho chị."}], truth
    )


def test_audit_uses_source_briefs_and_preserves_design_reviews(
    tmp_path: Path,
) -> None:
    from data_gen.policy_audit import run_audit
    from data_gen.workflow import Workspace, append_record, write_json

    workspace = Workspace(tmp_path / "briefs", tmp_path / "production")
    write_json(workspace.brief_path("SC-103"), load_brief("SC-103"))
    append_record(
        workspace.ledger, {"id": "SC-103", "stage": "design", "decision": "accepted"}
    )
    before = workspace.brief_path("SC-103").read_bytes()
    ledger_before = workspace.ledger.read_bytes()
    report = run_audit(workspace)
    assert report["briefs"] == 1 and report["blocked"] == 0
    assert workspace.brief_path("SC-103").read_bytes() == before
    assert workspace.ledger.read_bytes() == ledger_before
    assert not (workspace.output / "briefs").exists()
    assert report["briefs_dir"] == str(workspace.briefs.resolve())
    assert report["rows"][0]["brief_source"] == str(
        workspace.brief_path("SC-103").resolve()
    )
    assert (workspace.packs / "SC-103_c1.json").exists()
    audit = (workspace.reports / "policy-audit.md").read_text(encoding="utf-8")
    assert "../briefs/SC-103.json" in audit
    assert str(workspace.briefs.resolve()) in report["rows"][0]["next_action"]
    append_record(
        workspace.ledger, {"id": "SC-103", "stage": "scenario", "decision": "accepted"}
    )
    with pytest.raises(ValueError, match="review"):
        run_audit(workspace)


def test_audit_rebuilds_evidence_after_source_brief_changes(tmp_path: Path) -> None:
    from data_gen.policy_audit import run_audit
    from data_gen.workflow import Workspace, read_json, write_json

    workspace = Workspace(tmp_path / "briefs", tmp_path / "output")
    path = workspace.brief_path("SC-103")
    source = load_brief("SC-103")
    write_json(path, source)
    first = run_audit(workspace)
    source["calls"][0]["call_date"] = "2026-10-16"
    source["calls"][0]["success_if"]["args_match"]["on"] = "2026-10-16"
    write_json(path, source)
    second = run_audit(workspace)

    assert first["rows"][0]["brief_sha256"] != second["rows"][0]["brief_sha256"]
    assert (
        read_json(workspace.packs / "SC-103_c1.json")["call_date"]
        == "2026-10-16"
    )
    assert second["blocked"] == 0
    assert not (workspace.output / "briefs").exists()


def test_direct_assembler_cannot_replace_reviewed_artifacts(tmp_path: Path) -> None:
    from data_gen.generation.assemble_scenario import run
    from data_gen.workflow import append_record, write_json

    path = tmp_path / "briefs/SC-103.json"
    write_json(path, load_brief("SC-103"))
    ledger = Workspace(output=tmp_path / "output").ledger
    append_record(ledger, {"id": "SC-103", "stage": "scenario", "decision": "accepted"})
    with pytest.raises(ValueError, match="quyết định review"):
        run(
            path,
            False,
            out_dir=tmp_path / "output/scenarios",
            raw_dir=tmp_path / "raw",
            fact_packs_dir=tmp_path / "output/fact_packs",
        )
    assert not (tmp_path / "output/fact_packs").exists()


def test_invalid_call_date_is_not_replaced_with_previous_date() -> None:
    source = load_brief("SC-103")
    source["calls"][0]["call_date"] = "not-a-date"
    with pytest.raises(ValueError):
        build_fact_pack(source, 1)


def test_customer_statement_policy_must_be_conditional() -> None:
    from data_gen.validation.policy_claims import validate_policy_claims

    truth = {"return_days": 14, "policy_context": {"verified": False}}
    assert "unverified_order_policy_claim" in validate_policy_claims(
        [{"speaker": "agent", "text": "Được đổi trả trong 14 ngày."}], truth
    )
    assert not validate_policy_claims(
        [
            {
                "speaker": "agent",
                "text": "Nếu ngày mua đúng như anh cung cấp thì được đổi trả trong 14 ngày.",
            }
        ],
        truth,
    )
