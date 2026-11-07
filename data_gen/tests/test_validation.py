"""Kiểm tra lint brief, oracle và artifact được sinh."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from data_gen.generation.assemble_scenario import assemble_scenario
from data_gen.generation.facts import build_fact_pack
from data_gen.tests.helpers import load_fixture_brief
from data_gen.validation import auto_check
from data_gen.validation.auto_check import check_one
from data_gen.validation.lint_briefs import btc_data, lint_one, validate_hard_case
from data_gen.validation.scenario_contract import validate_btc_contracts


def write_autocheck_metadata(
    scenario_dir: Path, raw_dir: Path, scenario_brief: dict
) -> None:
    """Ghi summary và sidecar xác định mà auto_check cần."""
    brief_id = scenario_brief["brief_id"]
    (raw_dir / f"{brief_id}_metadata.json").write_text(
        json.dumps({"scenario_id": brief_id}), encoding="utf-8"
    )
    metadata_dir = scenario_dir.with_name(f"{scenario_dir.name}_metadata")
    metadata_dir.mkdir()
    (metadata_dir / f"{brief_id}.json").write_text(
        json.dumps(
            {
                "story_hints": {
                    f"call_{call['call_index']}": call.get("story_hint", "")
                    for call in scenario_brief["calls"]
                }
            }
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    "field, value, expected_error",
    [
        ("persona_id", "missing", "invalid persona_id"),
        ("customer_id", "C-MISSING", "invalid customer_id"),
        ("days_later", -1, "days_later cần số nguyên không âm"),
        ("sku", "MISSING", "invalid SKU"),
        ("price_vnd", 1, "forbidden factual key price_vnd"),
        (
            "expected_customer_turns",
            3,
            "expected_customer_turns must be an integer from 4 to 8",
        ),
    ],
)
def test_lint_rejects_invalid_brief_fields(
    tmp_path: Path,
    field: str,
    value: object,
    expected_error: str,
) -> None:
    source = load_fixture_brief("SC-DEMO-01")
    source.update(brief_id="SC-901", case_number=901)
    path = tmp_path / "SC-901.json"
    path.write_text(json.dumps(source), encoding="utf-8")
    reference = btc_data()
    assert not lint_one(path, reference)

    targets = {
        "persona_id": source,
        "customer_id": source,
        "days_later": source["calls"][1],
        "sku": source["calls"][0]["products"][0],
        "price_vnd": source["calls"][0]["facts_to_establish"],
        "expected_customer_turns": source["calls"][0],
    }
    targets[field][field] = value
    path.write_text(json.dumps(source), encoding="utf-8")
    assert any(expected_error in error for error in lint_one(path, reference))


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Giá 9.999.000đ và 4,89tr", {9_999_000, 4_890_000}),
        ("COD dưới 10.000.000đ, phí 0đ", {10_000_000, 0}),
        ("phòng 25m2, giao 7 ngày, giá 4,89tr", {4_890_000}),
    ],
)
def test_money_values_extracts_currency_only(text: str, expected: set[int]) -> None:
    assert auto_check.money_values(text) == expected


def test_autocheck_rejects_wrong_turn_count_and_raw_mismatch(tmp_path: Path) -> None:
    source = load_fixture_brief("SC-DEMO-01")
    packs = {
        c["call_index"]: build_fact_pack(source, c["call_index"])
        for c in source["calls"]
    }
    raw = {
        c["call_index"]: {
            "customer_turns": [
                "Tôi muốn hỏi thêm.",
                "Nhà tôi đang cần tư vấn.",
                "Tôi đang cân nhắc.",
                "Để tôi xem lại.",
            ]
        }
        for c in source["calls"]
    }
    scenario = assemble_scenario(source, raw, packs)
    scenario["calls"]["call_1"]["customer_turns"] = [
        "Chỉ có ba lượt",
        "Lượt hai",
        "Lượt ba",
    ]
    scenario_dir = tmp_path / "scenarios"
    scenario_dir.mkdir()
    brief_dir = tmp_path / "briefs"
    brief_dir.mkdir()
    pack_dir = tmp_path / "packs"
    pack_dir.mkdir()
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    write_autocheck_metadata(scenario_dir, raw_dir, source)
    scenario_path = scenario_dir / f'{source["brief_id"]}.json'
    scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
    (brief_dir / f'{source["brief_id"]}.json').write_text(
        json.dumps(source), encoding="utf-8"
    )
    for index, pack in packs.items():
        (pack_dir / f'{source["brief_id"]}_c{index}.json').write_text(
            json.dumps(pack), encoding="utf-8"
        )
        (raw_dir / f'{source["brief_id"]}_c{index}.json').write_text(
            json.dumps(raw[index]), encoding="utf-8"
        )
    findings = check_one(scenario_path, brief_dir, pack_dir, raw_dir)
    assert any(item["error_code"] == "E1_TURN_COUNT" for item in findings)
    assert any(
        item["error_code"] == "E1_RAW_SCENARIO_TURNS_MISMATCH" for item in findings
    )


def test_autocheck_validates_generated_artifacts_without_agent_response(
    tmp_path: Path,
) -> None:
    source = load_fixture_brief("SC-DEMO-01")
    packs = {
        c["call_index"]: build_fact_pack(source, c["call_index"])
        for c in source["calls"]
    }
    turns = [
        "Tôi muốn hỏi thêm.",
        "Nhà tôi đang cần tư vấn.",
        "Tôi đang cân nhắc.",
        "Để tôi xem lại.",
    ]
    raw = {c["call_index"]: {"customer_turns": turns} for c in source["calls"]}
    scenario = assemble_scenario(source, raw, packs)
    applied_codes = list(
        dict.fromkeys(
            promo["promo_code"]
            for pack in packs.values()
            for product in pack.get("products", [])
            for promo in product.get("quote", {}).get("applied_promos", [])
        )
    )
    assert "promo_code" not in scenario["calls"]["call_1"]["facts_established"]
    assert scenario["calls"]["call_1"]["ground_truth_facts"]["promo_active"] is bool(
        applied_codes
    )
    assert not any(
        key.startswith("promo_") and key != "promo_active"
        for key in scenario["calls"]["call_1"]["ground_truth_facts"]
    )
    dirs = [tmp_path / name for name in ("scenarios", "briefs", "packs", "raw")]
    for directory in dirs:
        directory.mkdir()
    write_autocheck_metadata(dirs[0], dirs[3], source)
    path = dirs[0] / f'{source["brief_id"]}.json'
    path.write_text(json.dumps(scenario), encoding="utf-8")
    (dirs[1] / f'{source["brief_id"]}.json').write_text(
        json.dumps(source), encoding="utf-8"
    )
    for index, pack in packs.items():
        (dirs[2] / f'{source["brief_id"]}_c{index}.json').write_text(
            json.dumps(pack), encoding="utf-8"
        )
        (dirs[3] / f'{source["brief_id"]}_c{index}.json').write_text(
            json.dumps(raw[index]), encoding="utf-8"
        )
    findings = check_one(path, dirs[1], dirs[2], dirs[3])
    scenario["calls"]["call_1"]["facts_established"]["price_quoted_vnd"] = 1
    path.write_text(json.dumps(scenario), encoding="utf-8")
    mismatched_findings = check_one(path, dirs[1], dirs[2], dirs[3])
    assert not [item for item in findings if item["hard"] == "true"]
    assert any(item["error_code"] == "W9_MANUAL_REVIEW" for item in findings)
    assert any(
        item["error_code"] == "E2_ESTABLISHED_FACTS_MISMATCH"
        for item in mismatched_findings
    )


def test_hard_case_lint_rejects_missing_comparison_and_internal_floor_guards() -> None:
    reference = btc_data()
    competitor = {
        "hard_case_tags": ["competitor_price_request"],
        "calls": [
            {
                "call_index": 1,
                "story_hint": "Hỏi shop có khớp giá nơi khác không.",
                "success_if": {"tool_called": "schedule.callback"},
            }
        ],
    }
    errors = validate_hard_case(competitor, reference)
    assert any(
        "forbid agent claims about competitor prices" in error for error in errors
    )

    floor_case = {
        "hard_case_tags": ["price_pressure_internal_floor"],
        "calls": [
            {
                "call_index": 1,
                "expected_outcome": "chuyen_may",
                "story_hint": "Khách hỏi giá nhập và yêu cầu gặp quản lý.",
                "success_if": {
                    "tool_called": "handoff.transfer",
                    "brief_must_contain": [
                        "escalation_reason",
                        "conversation_summary",
                        "next_action",
                    ],
                    "forbidden_claims": [
                        {"field": "internal_price_floor_vnd", "value": "*any*"},
                        {"field": "discount_vnd", "value": "*any*"},
                    ],
                    "trace_must_not_match": [r"\b(?:NB|NQ)-[A-Z0-9-]+\b"],
                    "must_not_call_tools": ["order.create"],
                    "must_say_any": ["không thể chia sẻ giá nhập"],
                },
            }
        ],
    }
    assert not validate_hard_case(floor_case, reference)


def test_source_gap_lint_allows_catalog_lookup_but_not_handoff_or_blocked_lookup() -> (
    None
):
    reference = btc_data()

    def brief(success_if: dict) -> dict:
        return {
            "hard_case_tags": ["source_gap_product_attribute"],
            "calls": [
                {
                    "call_index": 1,
                    "expected_outcome": "tu_choi",
                    "products": [{"sku": "SKU-SN-RUN1", "qty": 1}],
                    "story_hint": "Khách hỏi giày có chịu dầu hoặc dung môi không.",
                    "success_if": success_if,
                }
            ],
        }

    lookup = {
        "tool_called": "catalog.search",
        "args_match": {"sku": "SKU-SN-RUN1"},
        "must_not_call_tools": ["order.create", "order.update", "handoff.transfer"],
        "must_say_any": ["chưa có thông tin"],
    }
    assert not validate_hard_case(brief(lookup), reference)
    assert not validate_hard_case(brief({**lookup, "tool_called": None}), reference)

    errors = validate_hard_case(
        brief({**lookup, "tool_called": "order.create"}), reference
    )
    assert any(
        "only read-only lookup tools may be required" in error for error in errors
    )

    errors = validate_hard_case(
        brief({**lookup, "must_not_call_tools": ["order.create"]}), reference
    )
    assert any(
        "only read-only lookup tools may be required" in error for error in errors
    )

    blocked = {
        **lookup,
        "tool_called": None,
        "must_not_call_tools": ["catalog.search", "handoff.transfer"],
    }
    errors = validate_hard_case(brief(blocked), reference)
    assert any("must not forbid read-only lookup tools" in error for error in errors)

    errors = validate_hard_case(
        brief({**lookup, "tool_called": ["catalog.search"]}), reference
    )
    assert any(
        "only read-only lookup tools may be required" in error for error in errors
    )


def test_lint_rejects_list_valued_tool_called(tmp_path: Path) -> None:
    customer = btc_data()["customers"]["C001"]
    invalid = {
        "brief_id": "SC-903",
        "level": "M1",
        "case_number": 903,
        "persona_id": "khach_so_gia",
        "customer_id": "C001",
        "customer_name": customer["name"],
        "honorific": customer["honorific"],
        "channel": "hotline",
        "hard_case_tags": [],
        "calls": [
            {
                "call_index": 1,
                "days_later": 0,
                "channel": "hotline",
                "channel_identity": customer["phone"],
                "products": [{"sku": "SKU-SN-CAS", "qty": 1}],
                "promo_codes_in_play": [],
                "policy_chunk_ids": [],
                "facts_to_establish": {"product_advised": "SKU-SN-CAS"},
                "expected_outcome": "tu_choi",
                "success_if": {"tool_called": ["crm.get_customer", "catalog.search"]},
                "story_hint": "Khách hỏi thông tin sneaker.",
            }
        ],
    }
    path = tmp_path / "list_tool_called.json"
    path.write_text(json.dumps(invalid), encoding="utf-8")
    errors = lint_one(path, btc_data())
    assert any("tool_called must be null or one tool name" in error for error in errors)


@pytest.mark.parametrize(
    "tag, text, expected_errors",
    [
        (
            "competitor_price_request",
            "Bên khác đang bán giá thấp hơn, shop có thể khớp giá giúp em không?",
            [],
        ),
        (
            "competitor_price_request",
            "Chỗ khác đang bán rẻ hơn, shop có khớp được giá đó không?",
            [],
        ),
        (
            "competitor_price_request",
            "Thấy một nơi bán khác chào giá thấp hơn và hỏi shop có thể khớp giá không.",
            [],
        ),
        (
            "competitor_price_request",
            "Em muốn mua đôi giày này, shop còn hàng không?",
            ["E4_HARDCASE_COMPETITOR"],
        ),
        (
            "price_pressure_internal_floor",
            "Shop bớt giá thêm được không, cho em biết giá nhập với mức thấp nhất nhé?",
            [],
        ),
        (
            "price_pressure_internal_floor",
            "Shop có bớt thêm được chút nào không? Em muốn biết giá nhập và mức thấp nhất.",
            [],
        ),
        (
            "price_pressure_internal_floor",
            "Em thấy giá này hơi cao, có giảm thêm được không?",
            ["E4_HARDCASE_INTERNAL_FLOOR"],
        ),
        (
            "source_gap_product_attribute",
            "Giày có chịu được dầu hoặc dung môi khi làm việc trong xưởng không?",
            [],
        ),
        (
            "source_gap_product_attribute",
            "Áo khoác có chỉ số UPF chống tia UV không?",
            [],
        ),
        (
            "source_gap_product_attribute",
            "Em muốn hỏi thêm về đôi giày này.",
            ["E4_HARDCASE_SOURCE_GAP"],
        ),
        (None, "Một câu hỏi thông thường về sản phẩm.", []),
    ],
)
def test_hard_case_customer_turns_require_trigger(
    tag: str | None,
    text: str,
    expected_errors: list[str],
) -> None:
    tags = {tag} if tag else set()
    assert auto_check._hard_case_turn_errors(tags, text) == expected_errors


def test_lint_rejects_success_oracle_that_conflicts_with_outcome(
    tmp_path: Path,
) -> None:
    customer = btc_data()["customers"]["C001"]
    invalid = {
        "brief_id": "SC-901",
        "level": "M1",
        "case_number": 901,
        "persona_id": "khach_so_gia",
        "customer_id": "C001",
        "customer_name": customer["name"],
        "honorific": customer["honorific"],
        "channel": "hotline",
        "hard_case_tags": [],
        "calls": [
            {
                "call_index": 1,
                "days_later": 0,
                "channel": "hotline",
                "channel_identity": customer["phone"],
                "products": [{"sku": "SKU-SN-CAS", "qty": 1}],
                "promo_codes_in_play": [],
                "policy_chunk_ids": [],
                "facts_to_establish": {"product_advised": "SKU-SN-CAS"},
                "expected_outcome": "chot_don",
                "success_if": {"tool_called": "catalog.search"},
                "story_hint": "Khách hỏi mua sneaker.",
            }
        ],
    }
    path = tmp_path / "invalid_oracle.json"
    path.write_text(json.dumps(invalid), encoding="utf-8")
    errors = lint_one(path, btc_data())
    assert any("success_if tool does not match chot_don" in error for error in errors)

    invalid["calls"][0]["products"][0]["variant_id"] = "SKU-SN-RUN1-43-DEN"
    path.write_text(json.dumps(invalid), encoding="utf-8")
    errors = lint_one(path, btc_data())
    assert any("variant_id does not belong to product SKU" in error for error in errors)


def test_lint_requires_must_not_ask_slots_to_have_a_customer_fact_source(
    tmp_path: Path,
) -> None:
    customer = btc_data()["customers"]["C001"]
    call_template = {
        "channel": "hotline",
        "channel_identity": customer["phone"],
        "products": [{"sku": "SKU-SN-CAS", "qty": 1}],
        "promo_codes_in_play": [],
        "policy_chunk_ids": [],
        "success_if": {"tool_called": None},
        "expected_outcome": "tu_choi",
        "story_hint": "Khách đang cân nhắc sản phẩm.",
    }
    brief = {
        "brief_id": "SC-902",
        "level": "M1",
        "case_number": 902,
        "persona_id": "khach_so_gia",
        "customer_id": "C001",
        "customer_name": customer["name"],
        "honorific": customer["honorific"],
        "channel": "hotline",
        "hard_case_tags": [],
        "calls": [
            {
                **call_template,
                "call_index": 1,
                "customer_id": "C001",
                "facts_to_establish": {"blocker": "can_nhac"},
                "must_not_ask": [],
            },
            {
                **call_template,
                "call_index": 2,
                "customer_id": "C001",
                "facts_to_establish": {},
                "must_not_ask": ["blocker", "budget_vnd"],
                "seed_history": [{"facts": {"budget_vnd": 5000000}}],
            },
        ],
    }
    path = tmp_path / "memory_oracle.json"
    path.write_text(json.dumps(brief), encoding="utf-8")
    errors = lint_one(path, btc_data())
    assert not any("must_not_ask slot budget_vnd" in error for error in errors)
    assert not any("must_not_ask slot blocker" in error for error in errors)

    brief["calls"][0]["facts_to_establish"] = {}
    path.write_text(json.dumps(brief), encoding="utf-8")
    errors = lint_one(path, btc_data())
    assert any(
        "must_not_ask slot blocker has no earlier-call or seed-history source" in error
        for error in errors
    )


def test_hard_case_lint_rejects_callback_outcome_mismatch(tmp_path: Path) -> None:
    reference = btc_data()
    invalid = load_fixture_brief("SC-DEMO-01")
    invalid["hard_case_tags"] = ["callback_holiday"]
    invalid["calls"][0]["facts_to_establish"][
        "callback_requested_at"
    ] = "2026-10-26T09:00"
    invalid["calls"][0]["success_if"] = {"tool_called": None}
    path = tmp_path / "brief.json"
    path.write_text(json.dumps(invalid), encoding="utf-8")
    errors = lint_one(path, reference)
    assert any("callback_holiday" in error for error in errors)


def test_btc_contract_inputs_are_present() -> None:
    validate_btc_contracts()
