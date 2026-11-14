"""Kiểm tra prompt, payload và sinh lượt khách."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from data_gen.config import PROMPT_VERSION
from data_gen.generation import gen_dialogue
from data_gen.generation.gen_dialogue import (
    generate_turn_array,
    generation_payload,
    generation_prompt,
    parse_customer_turns,
)
from data_gen.tests.helpers import ROOT, load_brief, load_fixture_brief


def test_dry_run_order_turns_satisfy_the_same_required_customer_order_slots() -> None:
    from data_gen.generation.llm_client import complete
    from data_gen.validation.order_readiness import missing_customer_order_details

    payload = {
        "expected_outcome": "chot_don",
        "expected_customer_turns": 4,
        "story_hint": "Khách đã chọn sản phẩm và muốn đặt hàng.",
        "visible_products": [{"name": "Áo khoác Urban Wind"}],
        "facts_established": {
            "quantity": 2,
            "payment": "COD",
            "requested_variant_size": 43,
            "requested_variant_color": "đen",
            "address_confirmed": True,
            "customer_address_to_confirm": "12 Phố Huế, Hà Nội",
        },
    }
    turns = parse_customer_turns(
        complete(
            "",
            json.dumps(payload, ensure_ascii=False),
            seed=7,
            temperature=0,
            dry_run=True,
        )
    )

    assert not missing_customer_order_details(
        payload, turns, payload["visible_products"]
    )


def test_customer_turn_output_contract() -> None:
    assert parse_customer_turns(
        '["Lượt khách một", "Lượt khách hai", "Lượt khách ba", "Lượt khách bốn"]'
    ) == ["Lượt khách một", "Lượt khách hai", "Lượt khách ba", "Lượt khách bốn"]
    assert len(parse_customer_turns('["1", "2", "3", "4", "5", "6", "7", "8"]')) == 8
    for invalid in (
        '[{"role":"customer","text":"x"}]',
        '["chỉ có một lượt"]',
        '["một", "hai", "ba"]',
    ):
        with pytest.raises(ValueError):
            parse_customer_turns(invalid)
    with pytest.raises(ValueError, match="expected_customer_turns must be an integer"):
        generate_turn_array("", {}, seed=7, dry_run=True, expected_count=3)


def test_persona_system_prompt_is_used_and_fingerprinted() -> None:
    call = {
        "call_index": 2,
        "customer_id": "C001",
        "customer_goal": "goal sentinel",
        "facts_to_establish": {"budget_vnd": 8_000_000},
        "story_hint": "outline sentinel",
    }
    system, digest = generation_prompt("khach_so_gia", call, scenario_num_calls=3)
    assert "outline sentinel" in system
    assert "4–8" in system
    assert "Style: thực dụng, nhắc giá đối thủ, đòi giảm" in system
    assert "Vị trí cuộc gọi" not in system
    assert "call_index" not in system
    assert "scenario_num_calls" not in system
    assert "Patience ban đầu của cuộc gọi: 3" in system
    assert "khách tự xưng ‘chị’, gọi nhân viên là ‘em’" in system
    changed_system, changed_digest = generation_prompt(
        "khach_so_gia",
        {**call, "story_hint": "different outline"},
        scenario_num_calls=3,
    )
    assert changed_system != system and changed_digest != digest
    _, count_changed_digest = generation_prompt(
        "khach_so_gia", call, scenario_num_calls=2
    )
    assert count_changed_digest == digest


def test_generation_payload_hides_call_position_and_preserves_patience() -> None:
    scenario = {
        "persona_id": "khach_so_gia",
        "channel": "hotline",
        "calls": [
            {"call_index": 1, "customer_id": "C001", "customer_goal": "goal 1"},
            {
                "call_index": 2,
                "customer_id": "C001",
                "customer_goal": "goal 2",
                "channel": "zalo_oa",
            },
            {"call_index": 3, "customer_goal": "goal 3"},
        ],
    }
    payload = generation_payload(scenario, 2)
    assert "scenario_num_calls" not in json.dumps(payload)
    assert "call_index" not in json.dumps(payload)
    assert payload["persona"]["style"] == "thực dụng, nhắc giá đối thủ, đòi giảm"
    assert payload["persona"]["patience_initial"] == 3
    assert payload["channel"] == "zalo_oa"
    assert payload["caller_identity"]["honorific"] == "chị"


def test_customer_turn_prompt_hides_internal_skus_inside_story_and_prior_calls() -> (
    None
):
    brief_value = {
        "brief_id": "SC-PROMPT-SKU",
        "persona_id": "khach_so_gia",
        "customer_id": "C039",
        "channel": "hotline",
        "calls": [
            {
                "call_index": 1,
                "customer_id": "C039",
                "channel": "hotline",
                "story_hint": "Hỏi SKU-SN-RUN1-43-DEN, không đọc mã nội bộ.",
                "products": [
                    {
                        "sku": "SKU-SN-RUN1",
                        "variant_id": "SKU-SN-RUN1-43-DEN",
                        "qty": 1,
                    }
                ],
                "facts_to_establish": {
                    "product_advised": "SKU-SN-RUN1",
                    "requested_variant_size": 43,
                },
                "expected_outcome": "hen_goi_lai",
            },
            {
                "call_index": 2,
                "customer_id": "C039",
                "channel": "hotline",
                "story_hint": "Tiếp tục hỏi về SKU-SN-RUN1-43-DEN.",
                "products": [
                    {
                        "sku": "SKU-SN-RUN1",
                        "variant_id": "SKU-SN-RUN1-43-DEN",
                        "qty": 1,
                    }
                ],
                "facts_to_establish": {"product_advised": "SKU-SN-RUN1"},
                "expected_outcome": "chot_don",
            },
        ],
    }
    payload = generation_payload(brief_value, 2)
    system, _ = generation_prompt("khach_so_gia", brief_value["calls"][1], 2)

    assert "SKU-" not in json.dumps(payload, ensure_ascii=False)
    assert "SKU-" not in system


def test_customer_prompt_forbids_inventing_pii() -> None:
    prompt = (ROOT / f"data_gen/prompts/{PROMPT_VERSION}.txt").read_text(
        encoding="utf-8"
    )
    assert "Không tự tạo CCCD, số tài khoản, số điện thoại hoặc địa chỉ" in prompt
    assert "Tạo CCCD, số tài khoản" not in prompt


def test_hard_case_context_covers_supported_cases_without_grading_text() -> None:
    from data_gen.generation.scenario_metadata import HARD_CASE_PRESENTATION

    assert set(HARD_CASE_PRESENTATION) <= set(
        gen_dialogue.CUSTOMER_HARD_CASE_CONTEXT
    )
    for description in gen_dialogue.CUSTOMER_HARD_CASE_CONTEXT.values():
        assert description.strip()
        assert "Agent cần" not in description
        assert "success_if" not in description
        assert "ground_truth_facts" not in description


def test_shared_phone_context_preserves_current_caller_and_private_history() -> None:
    brief = load_brief("SC-001")
    brief["hard_case_tags"] = ["shared_phone", "shared_phone"]
    payload = generation_payload(brief, 2)
    assert payload["hard_case_context"] == [
        gen_dialogue.CUSTOMER_HARD_CASE_CONTEXT["shared_phone"]
    ]
    assert payload["caller_identity"]["name"] == "Loan"
    assert payload["previous_customer_facts"] == {"calls": []}
    assert "Dung" not in json.dumps(payload, ensure_ascii=False)
    assert "memory_expectation" not in payload
    assert "success_if" not in payload
    assert "ground_truth_facts" not in payload
    system, _ = generation_prompt(brief["persona_id"], brief["calls"][1])
    assert "`hard_case_context`" in system
    assert "Chỉ áp dụng phần phù hợp" in system


def test_generation_payload_without_hard_cases_has_empty_context() -> None:
    brief = load_brief("SC-001")
    brief["hard_case_tags"] = []
    assert generation_payload(brief, 1)["hard_case_context"] == []


def test_gemini_retry_policy_retries_transient_errors_only() -> None:
    from data_gen.generation.llm_client import _is_retryable

    class ApiError(RuntimeError):
        def __init__(self, code: int, message: str = "") -> None:
            super().__init__(message)
            self.code = code

    assert _is_retryable(ApiError(429))
    assert not _is_retryable(
        ApiError(429, "GenerateRequestsPerDayPerProject-FreeTier quota exceeded")
    )
    assert _is_retryable(ApiError(503))
    assert not _is_retryable(ApiError(404))
    assert _is_retryable(TimeoutError("request timed out"))
    assert not _is_retryable(ValueError("invalid request"))


def test_generation_retries_invalid_turn_count_with_format_feedback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outputs = iter(
        (
            json.dumps(["one", "two", "three"]),
            json.dumps(["one", "two", "three", "four"]),
        )
    )
    seen = []

    def fake_complete(
        system: str,
        user: str,
        *,
        seed: int,
        temperature: float,
        dry_run: bool,
    ) -> str:
        seen.append((json.loads(user), seed))
        return next(outputs)

    monkeypatch.setattr(gen_dialogue, "complete", fake_complete)
    turns = generate_turn_array(
        "system", {"goal": "test"}, seed=11, dry_run=False, expected_count=4
    )
    assert turns == ["one", "two", "three", "four"]
    assert len(seen) == 2 and "format_correction" in seen[1][0]
    assert "đúng 4 lượt khách" in seen[1][0]["format_correction"]
    assert [seed for _, seed in seen] == [11, 12]


def test_generation_emits_clean_and_asr_turns_with_separate_payloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = load_brief("SC-002")
    raw_dir = tmp_path
    monkeypatch.setattr(
        gen_dialogue,
        "persona_record",
        lambda _: {"persona_id": "test", "system_prompt": "test persona"},
    )
    source["calls"][0]["input_mode"] = "asr_transcript"
    calls = []

    def fake_complete(
        system: str,
        user: str,
        *,
        seed: int,
        temperature: float,
        dry_run: bool,
    ) -> str:
        calls.append((system, json.loads(user), seed))
        if "Kiểm tra tương đương" in system:
            return json.dumps({"equivalent": [True] * 4})
        if len(calls) == 1:
            return json.dumps(
                [
                    "Mình muốn hỏi về sản phẩm.",
                    "Nhà mình cần dùng hằng ngày.",
                    "Cho mình hỏi giá.",
                    "Mình sẽ cân nhắc.",
                ]
            )
        return json.dumps(
            [
                "mình muốn hỏi về sản phẩm",
                "nhà mình cần dùng hằng ngày",
                "cho mình hỏi giá",
                "mình sẽ cân nhắc",
            ]
        )

    monkeypatch.setattr(gen_dialogue, "complete", fake_complete)
    path = gen_dialogue.run(source, 1, 7, False, raw_dir=raw_dir)
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert len(calls) == 3 and calls[0][1]["input_mode"] == "clean"
    assert calls[0][1]["hard_case_context"] == [
        gen_dialogue.CUSTOMER_HARD_CASE_CONTEXT[tag]
        for tag in dict.fromkeys(source["hard_case_tags"])
    ]
    assert "call_index" not in calls[0][1]
    assert "scenario_num_calls" not in calls[0][1]
    assert calls[1][1]["clean_customer_turns"] == raw["customer_turns"]
    assert len(raw["customer_turns_asr"]) == len(raw["customer_turns"])
    assert (
        raw["generation_meta"]["payload_digest"]
        and raw["generation_meta"]["asr_prompt_digest"]
    )


def test_clean_generation_does_not_request_noisy_variant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    brief = load_fixture_brief("SC-002")
    monkeypatch.setattr(
        gen_dialogue, "generate_turn_array", lambda *a, **k: ["Hỏi áo khoác."] * 4
    )

    def unexpected(*args, **kwargs):
        raise AssertionError("clean không cần gọi sinh ASR")

    monkeypatch.setattr(gen_dialogue, "make_asr_turns", unexpected)
    output = gen_dialogue.run(brief, 1, 7, False, tmp_path)
    assert "customer_turns_asr" not in json.loads(output.read_text(encoding="utf-8"))
