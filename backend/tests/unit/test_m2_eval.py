"""Kiểm tra quy tắc simulator và metric M2 bằng fixture offline."""

from __future__ import annotations

import json
import hashlib
import sys
from pathlib import Path

import pytest

from eval.customer_simulator import CustomerSimulator
from eval.judge import agreement
from eval.m2_metrics import tool_metrics, usage_cost


def simulator(persona: str = "khach_so_gia", call_name: str = "call_1") -> CustomerSimulator:
    scenario = {"scenario_id": "SC-001", "persona": persona, "calls": {call_name: {
        "customer_goal": "Hỏi sản phẩm rồi hẹn lại", "customer_turns": ["Xin chào", "Tôi hỏi size", "Tôi hẹn lại"],
        "facts_established": {"size": 38, "address": "Số 1, phố Kiểm Thử"}, "must_not_ask": ["size"],
        "expected_outcome": "hen_goi_lai", "success_if": {"args_match": {"price_vnd": 100000}},
    }}}
    return CustomerSimulator(scenario, call_name, seed=7, completion=lambda *args, **kwargs: '{"choice":0}')


def test_first_confirmation_is_free_but_repeated_confirmation_costs_patience() -> None:
    customer = simulator()
    question = {"slot": "size", "confirmation": True}
    customer.react({"questions": [question]})
    assert customer.patience == 3
    customer.react({"questions": [question]})
    assert customer.patience == 2
    assert customer.irritation == 1


def test_third_call_impatient_customer_ends_on_repeated_slot() -> None:
    customer = simulator("khach_goi_lan_3_het_kien_nhan", "call_3")
    customer.react({"questions": [{"slot": "size", "confirmation": False}]})
    assert customer.outcome == "tu_choi"
    assert "xem lại" in next(customer)
    assert customer.ending
    with pytest.raises(StopIteration):
        next(customer)


def test_price_increase_without_explanation_blocks_commitment() -> None:
    customer = simulator()
    customer.cursor = 2
    customer.react({"price_vnd": 120000, "proposal_matches": "Đề xuất đúng"})
    assert customer.patience == 2
    assert not customer.committed


def test_multi_unit_offer_can_quote_verified_order_total() -> None:
    customer = simulator()
    customer.cursor = 2
    customer.call["success_if"]["total_match_vnd"] = 150000
    customer.react({"price_vnd": 150000, "proposal_matches": "Tổng tiền đúng quote"})
    assert customer.patience == 3
    assert customer.committed


def test_new_required_slot_and_unknown_slot_do_not_cost_patience() -> None:
    customer = simulator()
    customer.react({"questions": [{"slot": "address", "confirmation": False}]})
    assert customer.patience == 3
    assert "Số 1" in next(customer)
    customer.react({"questions": [{"slot": "__unknown__", "confirmation": False}]})
    assert "không rõ" in next(customer)
    assert customer.patience == 3


def test_matching_offer_keeps_callback_outcome() -> None:
    customer = simulator()
    customer.cursor = 2
    customer.react({"price_vnd": 100000, "proposal_matches": "Đề xuất đúng"})
    assert customer.committed
    assert customer.outcome == "hen_goi_lai"
    assert next(customer) == "Tôi hẹn lại"
    assert customer.ending


def test_off_topic_twice_checks_connection_and_third_time_ends() -> None:
    customer = simulator()
    for _ in range(2): customer.react({"off_topic": True})
    assert next(customer) == "Em còn đó không?"
    customer.react({"off_topic": True})
    assert "dừng trao đổi" in next(customer)
    assert customer.ending


def test_maximum_twelve_customer_turns() -> None:
    customer = simulator()
    customer.outline = ["Thông tin có nguồn"] * 20
    assert len(list(customer)) == 12
    assert customer.log()["outcome"] == "timeout"


def test_tools_count_repeated_calls_and_wrong_parameters() -> None:
    row = {"run_id": "r", "config": "full", "scenario_id": "SC-001", "call": "call_1", "turn": 1,
           "tool_calls": [{"name": "catalog.search", "args": {"sku": "A"}},
                          {"name": "catalog.search", "args": {"sku": "B"}}, {"name": "order.create", "args": {}}]}
    label = {**{key: row[key] for key in ("run_id", "config", "scenario_id", "call", "turn")},
             "trace_sha256": "hash", "reviewer": "member", "complete": True,
             "expected_tools": [{"name": "catalog.search", "args_match": {"sku": "B"}},
                                {"name": "catalog.search", "args_match": {"sku": "C"}}]}
    result = tool_metrics([row], [label], "hash")
    assert result["tp"] == 2 and result["fp"] == 1 and result["fn"] == 0
    assert result["parameter_exact_match"] == 0.5
    assert tool_metrics([row], [], "hash")["status"] == "provisional"


def test_usage_never_invents_cost_without_dated_prices() -> None:
    row = {"category": "execution", "observed_at": "2026-11-13T01:00:00Z", "scenario_id": "SC-001", "call": "call_1",
           "evidence": {"provider_events": [{"provider": "test", "model": "test-model",
                "usage": {"input_tokens": 1000, "output_tokens": 500}}]}}
    assert usage_cost([row], [])["total_cost"] is None
    price = {"provider": "test", "model": "test-model", "effective_from": "2026-11-01", "effective_until": "2026-11-30",
             "currency": "USD", "source_url": "https://example.test/prices", "input_per_million": 1, "output_per_million": 2}
    assert usage_cost([row], [price])["total_cost"] == 0.002


def test_judge_agreement_requires_twenty_distinct_human_labels() -> None:
    labels = [{"run_id": "r", "config": "full", "scenario_id": f"SC-{i:03d}", "call": "call_1",
               "criterion_id": "J02_no_fabrication", "verdict": "PASS" if i % 2 else "FAIL", "reviewer": "member"}
              for i in range(20)]
    report = {"trace_sha256": "hash", "rubric_sha256": "rubric", "labels": labels}
    assert agreement(report, report)["cohens_kappa"] == 1
    assert agreement(report, {**report, "labels": labels[:19]})["status"] == "provisional"
    with pytest.raises(ValueError, match="trùng"):
        agreement(report, {**report, "labels": labels + labels[:1]})


def test_judge_uses_original_rubric_template_with_literal_json() -> None:
    from eval.judge import judge_calls

    source = {"SC-001": {"calls": {"call_1": {"customer_goal": "Hỏi sản phẩm", "ground_truth_facts": {}}}}}
    row = {"run_id": "r", "config": "full", "scenario_id": "SC-001", "call": "call_1", "turn": 1,
           "agent_text": "Dạ em sẽ kiểm tra.", "customer_text": "Tôi hỏi sản phẩm.", "tool_calls": []}

    def complete(system: str, prompt: str, **kwargs: object) -> str:
        criteria = json.loads(prompt.rsplit("[TIÊU CHÍ]\n", 1)[1])
        return json.dumps([{"criterion_id": criterion["id"], "verdict": "PASS", "evidence": row["agent_text"]}
                           for criterion in criteria])

    assert len(judge_calls(source, [row], complete)) == 3


def test_m2_runner_keeps_three_seed_pairs_when_execution_is_provisional(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from eval import run_m2
    from data_gen.storage import write_json

    samples = []
    directory = tmp_path / "dataset/manifests"
    for index in range(40):
        path = directory / f"SC-{index + 1:03d}.json"
        write_json(path, {"scenario_id": path.stem})
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        samples.append({"id": path.stem, "path": path.name, "sha256": sha,
                        "brief": path.name, "brief_sha256": sha, "metadata": path.name, "metadata_sha256": sha})
    manifest = directory / "c4-m2.json"
    write_json(manifest, {"samples": samples, "benchmark_config": {"M2": [item["id"] for item in samples]}})
    frozen = directory / "frozen-manifest.json"
    write_json(frozen, {"manifests": {"c4-m2": {"path": manifest.name,
                                               "sha256": hashlib.sha256(manifest.read_bytes()).hexdigest()}}})
    observed = []

    def execute(args: list[str]) -> int:
        observed.append((args[args.index("--config") + 1], args[args.index("--simulator-seed") + 1]))
        return 3

    monkeypatch.setattr(run_m2, "ROOT", tmp_path)
    monkeypatch.setattr(run_m2, "run_scenarios", execute)
    monkeypatch.setattr(run_m2, "make_report", lambda *args: {
        "system": {"task_success_rate": {"value": 75}},
        "baseline": {"task_success_rate": {"value": 50}}, "qualification": {"qualified_for_metrics": False},
    })
    monkeypatch.setattr(sys, "argv", ["run_m2", "--frozen", str(frozen), "--run-id", "unit-m2"])
    assert run_m2.main() == 3
    assert observed == [(config, str(seed)) for seed in (7, 17, 27) for config in ("full", "baseline_no_memory")]
    summary = json.loads((tmp_path / "eval/runs/unit-m2/m2-summary.json").read_text(encoding="utf-8"))
    assert summary["system"]["tsr_mean"] == 75
    assert summary["qualified_for_metrics"] is False
