"""Hồi quy tính nhất quán brief, nguồn sinh và giới hạn dữ kiện phía khách."""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pytest

from data_gen.config import WORKSPACE_DIR
from data_gen.design_corpus import apply_design, read, refine_brief
from data_gen.generation.facts import build_fact_packs, load_mock_tools
from data_gen.generation.gen_dialogue import generation_payload, visible_product_context
from data_gen.generation.policy_evidence import read_policy_chunks
from data_gen.tests.helpers import load_brief
from data_gen.validation.lint_briefs import (
    brief_review_warnings,
    consistency_errors,
)


def repaired(identifier: str) -> dict:
    """Lấy bản sao brief nguồn, không ghi vào workspace trong test."""
    brief = load_brief(identifier)
    refine_brief(brief, load_mock_tools())
    return brief


def test_design_refinement_is_idempotent_and_preserves_corpus(tmp_path: Path) -> None:
    for name in ("briefs", "config", "fixtures"):
        shutil.copytree(WORKSPACE_DIR / name, tmp_path / name)
    before_levels = {
        p.name: read(p)["level"] for p in (tmp_path / "briefs").glob("*.json")
    }
    first_summary = apply_design(tmp_path)
    first = {p.name: p.read_bytes() for p in (tmp_path / "briefs").glob("*.json")}
    assert apply_design(tmp_path) == first_summary
    assert first == {
        p.name: p.read_bytes() for p in (tmp_path / "briefs").glob("*.json")
    }
    assert before_levels == {
        p.name: read(p)["level"] for p in (tmp_path / "briefs").glob("*.json")
    }
    assert first_summary["M1"]["planned_calls"] == 145
    assert first_summary["M2"]["briefs"] == 141
    assert first_summary["M2"]["planned_calls"] == 300


def test_callback_repair_aligns_story_facts_and_mock_evidence() -> None:
    brief = repaired("SC-080")
    call = brief["calls"][1]
    assert call["facts_to_establish"]["callback_requested_at"] == "2026-11-10T11:00"
    assert "10/11/2026 lúc 11:00" in call["story_hint"]
    assert "21/10/2026" not in call["story_hint"]
    action = build_fact_packs(brief)[2]["reference_actions"][0]
    assert action["name"] == "schedule.callback"


def test_holiday_callback_preserves_requested_time_and_adjusted_result() -> None:
    brief = repaired("SC-048")
    packs = build_fact_packs(brief)
    for call in brief["calls"]:
        requested = call["facts_to_establish"]["callback_requested_at"]
        assert requested.startswith("2026-10-26")
        assert call["success_if"]["args_match"]["callback_at"] == requested
        resolved = packs[call["call_index"]]["callback"]["callback_at"]
        assert resolved.startswith("2026-10-27")
    assert not consistency_errors(brief)


@pytest.mark.parametrize("identifier", ["SC-059", "SC-071", "SC-083", "SC-095"])
def test_ttl_history_is_a_real_scenario_purchase(identifier: str) -> None:
    brief = repaired(identifier)
    first, second = brief["calls"][:2]
    elapsed = (
        date.fromisoformat(second["call_date"])
        - date.fromisoformat(first["call_date"])
    ).days
    assert elapsed >= 240
    assert not any(c.get("seed_history") for c in brief["calls"])
    pack = build_fact_packs(brief)[1]
    assert pack["reference_actions"][0]["name"] == "order.create"
    assert not pack["reference_actions"][0]["result"].get("error")
    assert first["success_if"]["args_match"]["on"] == "2026-02-15"
    assert "LN-02" not in first["policy_chunk_ids"]
    assert brief_review_warnings(brief)


@pytest.mark.parametrize("identifier", ["SC-055", "SC-067", "SC-079", "SC-091"])
def test_medical_persona_hands_off_without_creating_order(identifier: str) -> None:
    brief = repaired(identifier)
    call = brief["calls"][-1]
    assert call["expected_outcome"] == "chuyen_may"
    assert call["success_if"]["tool_called"] == "handoff.transfer"
    assert "PB-06" in call["policy_chunk_ids"]
    assert "B04" not in brief["case_ids"]
    assert not {"payment", "address"} & call.keys()
    assert not consistency_errors(brief)


@pytest.mark.parametrize("identifier", [
    "SC-007", "SC-008", "SC-009", "SC-019", "SC-020", "SC-021",
])
def test_no_buy_persona_never_orders(identifier: str) -> None:
    brief = repaired(identifier)
    call = brief["calls"][-1]
    assert call["expected_outcome"] == "tu_choi"
    assert "order.create" in call["success_if"]["must_not_call_tools"]
    assert "B04" not in brief["case_ids"]
    assert not build_fact_packs(brief)[call["call_index"]]["reference_actions"]


def test_changed_variant_supersedes_changed_slots_not_identical_parent() -> None:
    brief = repaired("SC-133")
    expectation = brief["calls"][1]["memory_expectation"]
    assert "product_advised" not in expectation
    assert (expectation["preferred_color"]
            != expectation["superseded"]["preferred_color"])
    assert not consistency_errors(brief)
    brief["calls"][1]["memory_expectation"] = {
        "preferred_color": "den", "superseded": {"preferred_color": "den"},
    }
    assert any("superseded" in e for e in consistency_errors(brief))


def test_future_inventory_is_not_customer_knowledge() -> None:
    brief = repaired("SC-052")
    payload = generation_payload(brief, 1)
    assert "inventory_changes_between_calls" not in payload["facts_established"]
    assert "lần kiểm tra tiếp theo" not in payload["story_hint"]
    assert brief["calls"][0]["expected_outcome"] == "tu_choi"


def test_conflicting_material_is_excluded_from_both_prompt_and_policy() -> None:
    brief = repaired("SC-069")
    for call in brief["calls"]:
        assert "SP-SN-02" not in call["policy_chunk_ids"]
    context = visible_product_context({"products": [{"sku": "SKU-SN-CAS"}]})
    assert "material" not in context[0].get("public_details", {})


def test_no_info_questions_have_specific_attributes_without_source() -> None:
    shoe_text = read_policy_chunks(["SP-SN-02"])[0]["text"]
    jacket_text = read_policy_chunks(["SP-JK-01"])[0]["text"]
    assert "SRC" not in shoe_text and "chứng nhận" not in shoe_text
    assert "mm" not in jacket_text and "nhiệt độ" not in jacket_text
    for identifier, question in (
        ("SC-010", "chứng nhận chống trượt SRC"),
        ("SC-011", "chống nước bao nhiêu mm"),
        ("SC-012", "mức nhiệt độ"),
    ):
        assert all(question in c["story_hint"] for c in repaired(identifier)["calls"])


def test_validator_rejects_missing_callback_and_order_label() -> None:
    brief = load_brief("SC-005")
    brief["calls"][0]["facts_to_establish"].pop("callback_requested_at")
    brief["case_ids"].append("B04")
    errors = consistency_errors(brief)
    assert any("callback_requested_at" in e for e in errors)
    assert any("B04" in e for e in errors)


@pytest.mark.parametrize("problem", ["past", "different_call_field"])
def test_validator_rejects_inconsistent_callback_values(problem: str) -> None:
    brief = load_brief("SC-005")
    call = brief["calls"][0]
    if problem == "past":
        requested = "2026-10-14T09:00"
        call["facts_to_establish"]["callback_requested_at"] = requested
        call["success_if"]["args_match"]["callback_at"] = requested
        call["callback_at"] = requested
        expected = "callback trước ngày gọi"
    else:
        call["callback_at"] = "2026-12-01T09:00"
        expected = "callback_at cấp call"
    assert any(expected in e for e in consistency_errors(brief))


def test_validator_rejects_order_fields_and_wrong_product_policy() -> None:
    brief = repaired("SC-076")
    call = brief["calls"][-1]
    call["payment"] = "momo"
    call["policy_chunk_ids"].append("SP-SN-02")
    errors = consistency_errors(brief)
    assert any("đặt hàng còn sót" in e for e in errors)
    assert any("SP-SN-02" in e for e in errors)


def test_validator_rejects_unrealized_persona_profiles() -> None:
    medical = repaired("SC-055")
    medical["calls"][-1]["expected_outcome"] = "tu_choi"
    assert any("handoff" in e for e in consistency_errors(medical))
    ttl = repaired("SC-059")
    ttl["calls"][0]["call_date"] = "2026-10-15"
    assert any("240 ngày" in e for e in consistency_errors(ttl))
