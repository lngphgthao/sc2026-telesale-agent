"""Kiểm tra lắp ghép scenario công khai và metadata nội bộ."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from data_gen.workspace import Workspace

import data_gen.generation.assemble_scenario as assemble_module
from data_gen.config import BRIEFS_DIR
from data_gen.generation.assemble_scenario import assemble_scenario
from data_gen.generation.facts import build_fact_pack
from data_gen.generation.gen_dialogue import make_asr_turns
from data_gen.generation.scenario_metadata import customer_goal_for_call
from data_gen.tests.helpers import load_brief, load_fixture_brief
from data_gen.validation.auto_check import check_one
from data_gen.validation.scenario_contract import validate_scenario_contract


def test_assembled_facts_are_call_local_and_do_not_repeat_carried_slots() -> None:
    scenario_brief = {
        "brief_id": "SC-DEMO-01",
        "level": "M1",
        "persona_id": "khach_do_du_hoi_nguoi_nha",
        "customer_id": "C034",
        "channel": "hotline",
        "calls": [
            {
                "call_index": 1,
                "customer_id": "C034",
                "channel": "hotline",
                "facts_to_establish": {
                    "budget_vnd": 5_000_000,
                    "product_advised": "SKU-SN-CAS",
                },
                "expected_outcome": "hen_goi_lai",
                "success_if": {"tool_called": "schedule.callback"},
                "story_hint": "Hỏi giá và ngân sách.",
            },
            {
                "call_index": 2,
                "customer_id": "C034",
                "channel": "hotline",
                "facts_to_establish": {"blocker": "can hoi vo"},
                "must_carry_over": ["budget_vnd", "product_advised"],
                "must_not_ask": ["budget_vnd"],
                "expected_outcome": "chot_don",
                "success_if": {"tool_called": "order.create"},
                "story_hint": "Quay lại xác nhận mua.",
            },
        ],
    }
    pack = {
        "call_date": "2026-10-15",
        "products": [
            {
                "sku": "SKU-SN-CAS",
                "qty": 1,
                "quote": {
                    "final_price_vnd": 1_000_000,
                    "list_price_vnd": 1_000_000,
                    "applied_promos": [{"promo_code": "PROMO-TEST"}],
                },
                "inventory": {"in_stock": True},
            }
        ],
        "policy": [],
    }
    raw = {index: {"customer_turns": ["a", "b", "c"]} for index in (1, 2)}
    assembled = assemble_scenario(scenario_brief, raw, {1: pack, 2: pack})

    first_facts = assembled["calls"]["call_1"]["facts_established"]
    second_facts = assembled["calls"]["call_2"]["facts_established"]
    assert first_facts["budget_vnd"] == 5_000_000
    assert first_facts["product_advised"] == "SKU-SN-CAS"
    assert "price_quoted_vnd" not in first_facts
    assert "promo_code" not in first_facts
    assert assembled["calls"]["call_1"]["ground_truth_facts"]["price_vnd"] == 1_000_000
    assert assembled["calls"]["call_1"]["ground_truth_facts"]["promo_active"] is True
    assert second_facts == {"blocker": "can hoi vo"}


def test_assembly_uses_call_story_instead_of_scenario_summary_for_shared_phone() -> (
    None
):
    source = load_brief("SC-002")
    packs = {
        call["call_index"]: build_fact_pack(source, call["call_index"])
        for call in source["calls"]
    }
    raw = {
        call["call_index"]: {"customer_turns": ["a", "b", "c", "d"]}
        for call in source["calls"]
    }
    scenario = assemble_scenario(
        source,
        raw,
        packs,
        summary={
            "customer_goal": "Wrong goal from primary customer",
            "notes": "summary must not override brief",
        },
    )
    expected = customer_goal_for_call(source, source["calls"][0])
    assert scenario["calls"]["call_1"]["customer_goal"] == expected
    assert (
        scenario["calls"]["call_1"]["customer_goal"]
        != "Wrong goal from primary customer"
    )


def test_assembly_writes_public_shape_and_per_call_identity_sidecar(
    tmp_path: Path,
) -> None:
    source = load_brief("SC-002")
    # Cô lập kiểm tra public payload và identity sidecar khỏi điều kiện chốt đơn.
    for call in source["calls"]:
        if call.get("expected_outcome") == "chot_don":
            call["expected_outcome"] = "tu_choi"
            call["facts_to_establish"].pop("address_confirmed", None)
            call["facts_to_establish"].pop("customer_address_to_confirm", None)
            call["success_if"] = {
                "tool_called": None,
                "must_not_call_tools": ["order.create"],
            }
    brief_dir = tmp_path / "briefs"
    brief_dir.mkdir()
    pack_dir = tmp_path / "packs"
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    scenario_dir = tmp_path / "scenarios"
    brief_path = brief_dir / f'{source["brief_id"]}.json'
    brief_path.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
    for call in source["calls"]:
        index = call["call_index"]
        turns = [
            "Mình đang tìm hiểu.",
            "Nhà mình có nhu cầu này.",
            "Cho mình hỏi thêm.",
            "Mình sẽ cân nhắc.",
        ]
        raw_data = {
            "customer_turns": turns,
            "customer_turns_asr": make_asr_turns(turns, seed=7, dry_run=True),
        }
        (raw_dir / f'{source["brief_id"]}_c{index}.json').write_text(
            json.dumps(raw_data), encoding="utf-8"
        )
    output = assemble_module.run(
        brief_path,
        False,
        out_dir=scenario_dir,
        raw_dir=raw_dir,
        fact_packs_dir=pack_dir,
    )
    scenario = json.loads(output.read_text(encoding="utf-8"))
    sidecar = json.loads(
        (Workspace(output=tmp_path).metadata / output.name).read_text(encoding="utf-8")
    )
    assert set(scenario) == {
        "scenario_id",
        "level",
        "persona",
        "hard_case",
        "customer_phone",
        "customer_name",
        "honorific",
        "notes",
        "calls",
    }
    assert all(
        ("customer_turns_asr" in call) == (call.get("input_mode", "clean") != "clean")
        for call in scenario["calls"].values()
    )
    assert "customer_id" not in scenario and all(
        "customer_id" not in call for call in scenario["calls"].values()
    )
    assert sidecar["customer_id"] == source["customer_id"]
    findings = check_one(output, brief_dir, pack_dir, raw_dir, Workspace(output=tmp_path).metadata)
    assert not [finding for finding in findings if finding["hard"] == "true"]


def test_generated_scenarios_match_public_sample_contract(tmp_path: Path) -> None:
    source = load_brief("SC-002")
    packs = {
        call["call_index"]: build_fact_pack(source, call["call_index"])
        for call in source["calls"]
    }
    raw = {
        call["call_index"]: {"customer_turns": ["một", "hai", "ba", "bốn"]}
        for call in source["calls"]
    }
    scenario = assemble_scenario(source, raw, packs)
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir(exist_ok=True)
    path = scenarios / "SC-002.json"
    path.write_text(json.dumps(scenario), encoding="utf-8")
    validate_scenario_contract(scenarios, BRIEFS_DIR)


def test_expected_customer_turn_count_is_internal_and_enforced(tmp_path: Path) -> None:
    source = load_brief("SC-002")
    source["calls"][0]["expected_customer_turns"] = 8
    packs = {
        call["call_index"]: build_fact_pack(source, call["call_index"])
        for call in source["calls"]
    }
    raw = {
        call["call_index"]: {"customer_turns": ["một", "hai", "ba", "bốn"]}
        for call in source["calls"]
    }
    scenario = assemble_scenario(source, raw, packs)
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir(exist_ok=True)
    briefs = scenarios / "briefs"
    briefs.mkdir(exist_ok=True)
    (briefs / "SC-002.json").write_text(json.dumps(source), encoding="utf-8")
    path = scenarios / "SC-002.json"
    path.write_text(json.dumps(scenario), encoding="utf-8")
    with pytest.raises(ValueError, match="customer_turns must match the brief count"):
        validate_scenario_contract(scenarios, briefs)
    raw[1]["customer_turns"] = [str(index) for index in range(8)]
    scenario = assemble_scenario(source, raw, packs)
    path.write_text(json.dumps(scenario), encoding="utf-8")
    validate_scenario_contract(scenarios, briefs)
    assert "expected_customer_turns" not in scenario["calls"]["call_1"]


def test_assembly_does_not_require_llm_metadata(tmp_path: Path) -> None:
    brief = load_fixture_brief("SC-002")
    brief_path = tmp_path / "SC-002.json"
    brief_path.write_text(json.dumps(brief), encoding="utf-8")
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    for call in brief["calls"]:
        (raw_dir / f"SC-002_c{call['call_index']}.json").write_text(
            json.dumps({"customer_turns": ["Tôi muốn hỏi sản phẩm."] * 4}),
            encoding="utf-8",
        )
    output = assemble_module.run(
        brief_path,
        False,
        out_dir=tmp_path / "scenarios",
        raw_dir=raw_dir,
        fact_packs_dir=tmp_path / "packs",
    )
    assert output.exists()
    assert not list(raw_dir.glob("*metadata*"))


def test_legacy_dialogue_is_not_silently_extracted() -> None:
    from data_gen.generation.assemble_scenario import assemble_scenario

    brief = load_fixture_brief("SC-002")
    packs = {
        c["call_index"]: build_fact_pack(brief, c["call_index"]) for c in brief["calls"]
    }
    raw = {i: {"dialogue": [{"role": "customer", "text": "xin chào"}]} for i in packs}
    with pytest.raises(ValueError, match="customer_turns"):
        assemble_scenario(brief, raw, packs)
