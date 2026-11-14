"""Kiểm tra mua → nhận fixture → đổi hàng bằng mock BTC biệt lập."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from data_gen.workspace import Workspace

from data_gen.generation import facts, gen_dialogue
from data_gen.generation.assemble_scenario import run as assemble
from data_gen.tests.helpers import load_brief
from data_gen.validation.scenario_contract import validate_scenario_contract
from data_gen.workflow import (
    Workspace,
    approved,
    brief_errors,
    check,
    fingerprint,
    generate_one,
    write_json,
)


BRIEF = Path(__file__).resolve().parents[2] / "dataset-workspace/briefs/SC-102.json"


@pytest.fixture
def brief() -> dict:
    """Dùng thiết kế pilot thực để ví dụ và hành vi luôn khớp nhau."""
    return load_brief("SC-102")


def test_replay_uses_created_order_and_is_isolated(brief: dict) -> None:
    first = facts.build_fact_pack(brief, 1)["order_lifecycle"]
    second = facts.build_fact_pack(brief, 2)["order_lifecycle"]
    assert second == facts.build_fact_pack(brief, 2)["order_lifecycle"]
    assert "delivery" not in first and "exchange_result" not in first
    assert first["created"]["order_id"] == second["delivery"]["order_id"]
    assert second["exchange_args"]["order_id"] == first["created"]["order_id"]
    assert second["delivery"]["source"] == "scenario_fixture"
    assert second["exchange_result"]["refund_vnd"] == 631000
    assert second["exchange_result"]["fee_vnd"] == 0
    assert second["exchange_result"]["status"] == "pickup_scheduled"
    assert not facts.load_mock_tools()._ORDERS
    assert brief_errors(BRIEF) == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("received_date", None),
        ("received_date", "2026-10-14"),
        ("received_date", "2026-10-21"),
        ("received_date", "2026-10-10"),
        ("created_in_call", 7),
        ("created_in_call", True),
        ("exchange_in_call", 1),
    ],
)
def test_invalid_timeline_rejected(
    brief: dict, tmp_path: Path, field: str, value: object
) -> None:
    brief["order_lifecycle"][field] = value
    brief["calls"][1]["facts_to_establish"]["received_date"] = value
    if value is None:
        del brief["order_lifecycle"][field]
    path = tmp_path / BRIEF.name
    write_json(path, brief)
    assert any("order_lifecycle" in error for error in brief_errors(path))


@pytest.mark.parametrize(
    "change", ["customer", "used", "oracle", "same_product", "receipt"]
)
def test_invalid_exchange_rejected(brief: dict, change: str) -> None:
    exchange = brief["calls"][1]
    if change == "customer":
        exchange["customer_id"] = "C032"
    elif change == "used":
        exchange["facts_to_establish"]["unused"] = False
    elif change == "oracle":
        exchange["success_if"]["args_match"]["order_id"] = "OD188213"
    elif change == "receipt":
        exchange["facts_to_establish"].pop("received_date")
    else:
        exchange["products"] = deepcopy(brief["calls"][0]["products"])
    with pytest.raises(ValueError, match="order_lifecycle"):
        facts.replay_order_lifecycle(brief, 2)


@pytest.mark.parametrize("failure", ["create", "stock", "refund"])
def test_tool_failure_rejected(
    brief: dict, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    tools = facts.load_mock_tools()
    if failure == "create":
        tools.order_create = lambda **kwargs: {"error": "order_failed"}
    elif failure == "stock":
        tools.order_update = lambda **kwargs: {"error": "new_variant_out_of_stock"}
    else:
        tools.order_update = lambda **kwargs: {"refund_vnd": 0}
    monkeypatch.setattr(facts, "load_mock_tools", lambda: tools)
    with pytest.raises(ValueError, match="order_lifecycle"):
        facts.replay_order_lifecycle(brief, 2)


@pytest.mark.parametrize("sku", ["SKU-SN-CAS-38-DEN", "SKU-SN-RUN2-43-DEN"])
def test_actual_stockout_or_same_product_rejected(brief: dict, sku: str) -> None:
    exchange = brief["calls"][1]
    exchange["products"][0].update(sku=sku.rsplit("-", 2)[0], variant_id=sku)
    exchange["success_if"]["args_match"]["new_variant_sku"] = sku
    with pytest.raises(ValueError, match="order_lifecycle"):
        facts.replay_order_lifecycle(brief, 2)


def test_check_is_read_only_and_review_stales(
    brief: dict, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected(*args, **kwargs):
        raise AssertionError("check không gọi LLM")

    monkeypatch.setattr(gen_dialogue, "complete", unexpected)
    workspace = Workspace(tmp_path / "briefs", tmp_path / "output")
    write_json(workspace.brief_path("SC-102"), brief)
    before = workspace.brief_path("SC-102").read_bytes()
    assert check(workspace, "SC-102")["design_errors"] == []
    assert check(workspace, "SC-102")["design_errors"] == []
    assert workspace.brief_path("SC-102").read_bytes() == before
    assert not workspace.ledger.exists()
    with pytest.raises(ValueError, match="người duyệt"):
        generate_one(workspace, "SC-102", candidate=True)
    workspace.ledger.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "id": "SC-102",
        "stage": "design",
        "decision": "accepted",
        "fingerprint": fingerprint(workspace, "SC-102", "design"),
    }
    workspace.ledger.write_text(json.dumps(record) + "\n", encoding="utf-8")
    assert approved(workspace, "SC-102", "design")
    write_json(workspace.scenarios / "SC-102.json", {})
    write_json(workspace.metadata / "SC-102.json", {})
    artifact_fingerprint = fingerprint(workspace, "SC-102", "scenario")
    brief["order_lifecycle"]["received_date"] = "2026-10-18"
    brief["calls"][1]["facts_to_establish"]["received_date"] = "2026-10-18"
    write_json(workspace.brief_path("SC-102"), brief)
    assert not approved(workspace, "SC-102", "design")
    assert fingerprint(workspace, "SC-102", "scenario") != artifact_fingerprint


def test_assembly_resolves_id_and_keeps_fixture_in_metadata(
    brief: dict, tmp_path: Path
) -> None:
    source, raw = tmp_path / "briefs", tmp_path / "raw"
    write_json(source / BRIEF.name, brief)
    for call in brief["calls"]:
        write_json(
            raw / f"SC-102_c{call['call_index']}.json",
            {"customer_turns": ["Tôi muốn hỏi sản phẩm."] * 4},
        )
    output = assemble(
        source / BRIEF.name,
        False,
        out_dir=tmp_path / "scenarios",
        raw_dir=raw,
        fact_packs_dir=tmp_path / "fact_packs",
    )
    scenario = json.loads(output.read_text(encoding="utf-8"))
    second = scenario["calls"]["call_2"]
    assert "expected_outcome" not in second
    assert second["success_if"]["args_match"]["order_id"] != "OD188213"
    assert "order_id" not in brief["calls"][1]["success_if"]["args_match"]
    assert second["ground_truth_facts"]["refund_vnd"] == 631000
    assert "refund_vnd" not in scenario["calls"]["call_1"]["ground_truth_facts"]
    assert "order_lifecycle" not in scenario
    assert "order_lifecycle" not in second
    assert "order_lifecycle" in json.loads(
        (Workspace(output=tmp_path).metadata / "SC-102.json").read_text(encoding="utf-8")
    )
    validate_scenario_contract(output.parent, source, "SC-102")
    second["success_if"]["args_match"]["order_id"] = "OD188213"
    write_json(output, scenario)
    with pytest.raises(ValueError, match="success_if"):
        validate_scenario_contract(output.parent, source, "SC-102")


def test_prompt_does_not_expose_future_results(brief: dict) -> None:
    first = json.dumps(gen_dialogue.generation_payload(brief, 1), ensure_ascii=False)
    second = json.dumps(gen_dialogue.generation_payload(brief, 2), ensure_ascii=False)
    for payload in (first, second):
        assert "631000" not in payload and "OD600001" not in payload
        assert "refund_vnd" not in payload
    assert "2026-10-17" not in first
    assert "2026-10-17" in second


def test_pilot_replaces_obsolete_blocked_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import pilot

    config = tmp_path / "pilot.json"
    write_json(config, {"scenario_ids": ["SC-102"], "runtime_ids": []})
    write_json(
        tmp_path / "reports/pilot_report.json",
        {
            "rows": [
                {"id": "SC-102", "status": "blocked_source", "design_errors": ["old"]}
            ]
        },
    )
    monkeypatch.setattr(pilot, "PILOT_CONFIG", config)
    monkeypatch.setattr(
        pilot,
        "check",
        lambda *args, **kwargs: {
            "design_errors": [],
            "artifact_errors": [],
            "card": "card.md",
        },
    )
    report = pilot.run(output=tmp_path)
    assert report["rows"][0]["status"] == "pending_design_review"
    assert report["runtime"]["attempted"] is False
