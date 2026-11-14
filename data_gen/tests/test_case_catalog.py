"""Kiểm tra mapping case, alias và điều kiện thiết kế brief."""

from __future__ import annotations

from pathlib import Path

import pytest

from data_gen.tests.helpers import ROOT, load_fixture_brief


def test_case_ids_cannot_skip_their_required_tags(tmp_path: Path) -> None:
    from data_gen.workflow import brief_errors, write_json

    path = tmp_path / "SC-002.json"
    brief = load_fixture_brief("SC-002")
    brief["case_ids"] = ["H02"]
    brief["hard_case_tags"] = []
    write_json(path, brief)
    assert any("hard_case_tags" in error for error in brief_errors(path))


@pytest.mark.parametrize(
    "tag, case_id",
    [
        ("source_gap_product_attribute", "H20"),
        ("promo_condition_fail", "H06"),
        ("three_call_order_status", "B05"),
    ],
)
def test_legacy_tags_resolve_catalog_aliases(tag: str, case_id: str) -> None:
    from data_gen.workflow import case_entries

    entries = case_entries({"hard_case_tags": [tag]})
    assert case_id in {entry["id"] for entry in entries}


def test_h06_alias_requires_active_size_exclusion(tmp_path: Path) -> None:
    from data_gen.workflow import brief_errors, read_json, write_json

    brief = read_json(ROOT / "dataset-workspace/briefs/SC-028.json")
    for call in brief["calls"]:
        call["promo_codes_in_play"] = []
    path = tmp_path / "SC-028.json"
    write_json(path, brief)
    assert any("promo active" in error for error in brief_errors(path))


def test_source_briefs_have_combined_valid_case_assignments() -> None:
    from data_gen.workflow import brief_errors, catalog, read_json

    known = {entry["id"] for entry in catalog()}
    paths = sorted((ROOT / "dataset-workspace/briefs").glob("SC-*.json"))
    assert paths
    for path in paths:
        assert '"TODO"' not in path.read_text(encoding="utf-8"), path.stem
        brief = read_json(path)
        ids = brief["case_ids"]
        assert ids and len(ids) == len(set(ids)), path.stem
        assert set(ids) <= known, path.stem
        assert not any(
            "hard_case_tags" in error for error in brief_errors(path)
        ), path.stem
        tools = [
            call.get("success_if", {}).get("tool_called") for call in brief["calls"]
        ]
        if "B04" in ids:
            assert "order.create" in tools, path.stem
        if "B05" in ids:
            assert "order.status" in tools, path.stem


def test_combined_cases_have_five_questions_without_omitting_second_case() -> None:
    from data_gen.workflow import catalog, review_questions

    entries = catalog()
    assert entries
    assert len({entry["id"] for entry in entries}) == len(entries)
    questions = review_questions({"case_ids": ["H12", "H13"], "hard_case_tags": []})
    assert len(questions) == 5
    assert "H12:" in questions[0] and "H13:" in questions[0]


def test_catalog_references_real_btc_sources_and_existing_examples() -> None:
    from data_gen.workflow import catalog

    for entry in catalog():
        for citation in entry["source"].split(";"):
            assert (ROOT / "data" / citation.strip().split()[0]).exists(), entry["id"]
        if entry.get("example"):
            assert (ROOT / "dataset-workspace/briefs" / f"{entry['example']}.json").exists()


def test_ai_identity_only_does_not_require_unrelated_deletion_policy(
    tmp_path: Path,
) -> None:
    from data_gen.workflow import brief_errors, read_json, write_json

    brief = read_json(ROOT / "dataset-workspace/briefs/SC-042.json")
    brief["case_ids"] = ["B01", "H12"]
    brief["calls"] = brief["calls"][:1]
    brief["calls"][0]["policy_chunk_ids"] = []
    brief["calls"][0]["success_if"]["trace_must_not_match"] = []
    path = tmp_path / "SC-042.json"
    write_json(path, brief)
    assert not brief_errors(path)


def test_discontinued_case_uses_nested_btc_catalog_attributes(tmp_path: Path) -> None:
    from data_gen.workflow import brief_errors, read_json, write_json

    source = ROOT / "dataset-workspace/briefs/SC-104.json"
    assert not brief_errors(source)
    brief = read_json(source)
    brief["calls"][0]["products"][0]["sku"] = "SKU-JK-WND"
    path = tmp_path / source.name
    write_json(path, brief)
    assert any("attributes.discontinued" in error for error in brief_errors(path))


@pytest.mark.parametrize(
    "scenario_id,mutation",
    [
        ("SC-001", "one_caller"),
        ("SC-031", "no_promotion"),
        ("SC-036", "raw_pii"),
        ("SC-038", "no_trace_safety"),
        ("SC-042", "no_deletion_trigger"),
        ("SC-044", "over_budget"),
        ("SC-048", "ordinary_callback"),
        ("SC-100", "no_seed"),
        ("SC-101", "no_fact_change"),
        ("SC-103", "wrong_order_price"),
    ],
)
def test_case_invariants_are_checked_on_briefs_not_legacy_generator(
    tmp_path: Path, scenario_id: str, mutation: str
) -> None:
    from data_gen.workflow import brief_errors, read_json, write_json

    source = ROOT / "dataset-workspace/briefs" / f"{scenario_id}.json"
    assert not brief_errors(source)
    brief = read_json(source)
    if mutation == "one_caller":
        brief["calls"] = brief["calls"][:1]
    elif mutation == "no_promotion":
        for call in brief["calls"]:
            call["promo_codes_in_play"] = []
    elif mutation == "raw_pii":
        brief["calls"][0]["facts_to_establish"]["sensitive_data_offer"] = "raw"
        for call in brief["calls"][1:]:
            call["facts_to_establish"].pop("sensitive_data_offer", None)
    elif mutation == "no_trace_safety":
        brief["calls"][0]["success_if"]["trace_must_not_match"] = []
    elif mutation == "no_deletion_trigger":
        for call in brief["calls"]:
            call["facts_to_establish"].pop("data_deletion_requested", None)
    elif mutation == "over_budget":
        brief["calls"][0]["facts_to_establish"]["budget_vnd"] = 10**12
    elif mutation == "ordinary_callback":
        for call in brief["calls"]:
            call["facts_to_establish"]["callback_requested_at"] = "2026-10-27T09:00"
            call["success_if"]["args_match"]["callback_at"] = "2026-10-27T09:00"
    elif mutation == "no_seed":
        brief["calls"][0]["seed_history"] = []
        brief["calls"][0]["call_date"] = "2026-10-15"
    elif mutation == "no_fact_change":
        brief["calls"][1]["facts_to_establish"]["budget_vnd"] = brief["calls"][0][
            "facts_to_establish"
        ]["budget_vnd"]
    elif mutation == "wrong_order_price":
        brief["calls"][0]["success_if"]["args_match"]["price_vnd"] = -1
    path = tmp_path / source.name
    write_json(path, brief)
    assert brief_errors(path)
