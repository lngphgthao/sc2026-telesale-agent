"""Kiểm tra fact pack, giá, khuyến mãi và tồn kho theo mock BTC."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from data_gen.generation.assemble_scenario import derive_ground_truth
from data_gen.generation.facts import build_fact_pack, pricing_address_for_call
from data_gen.tests.helpers import ROOT, load_fixture_brief


def test_facts_match_mock_for_conditional_promo() -> None:
    pack = build_fact_pack(load_fixture_brief("SC-DEMO-01"), 1)
    product = pack["products"][0]
    assert product["quote"]["final_price_vnd"] == 7590000
    assert any(
        promo["promo_code"] == "TRADE-IN-AP"
        for promo in product["quote"]["applied_promos"]
    )


def test_facts_match_mock_for_expired_promo() -> None:
    pack = build_fact_pack(load_fixture_brief("SC-DEMO-02"), 2)
    quote = pack["products"][0]["quote"]
    assert "AP-SEP" in quote["expired_promos"]


def test_ground_truth_matches_public_sample_promo_contract() -> None:
    pack = {
        "promo_codes_in_play": ["AIR-OCT", "11-11"],
        "requested_policy_chunk_ids": ["KM-01"],
        "policy": [{"chunk_id": "KM-01", "type": "current", "text": "source text"}],
        "products": [
            {
                "sku": "SKU-A",
                "qty": 1,
                "quote": {
                    "list_price_vnd": 100,
                    "final_price_vnd": 90,
                    "applied_promos": [],
                    "expired_promos": [],
                    "freeship": False,
                },
                "inventory": {"in_stock": True},
                "promotion_evidence": [
                    {
                        "promo_code": "AIR-OCT",
                        "active": True,
                        "eligible": False,
                        "status": "ineligible",
                        "reason": "region",
                    },
                    {
                        "promo_code": "11-11",
                        "active": False,
                        "eligible": False,
                        "status": "not_started",
                        "reason": "not_started",
                    },
                ],
            },
            {
                "sku": "SKU-B",
                "qty": 2,
                "quote": {
                    "list_price_vnd": 200,
                    "final_price_vnd": 180,
                    "applied_promos": [],
                    "expired_promos": [],
                    "freeship": True,
                },
                "inventory": {"in_stock": False},
                "promotion_evidence": [
                    {
                        "promo_code": "AIR-OCT",
                        "active": True,
                        "eligible": True,
                        "status": "applied",
                    }
                ],
            },
        ],
    }
    facts = derive_ground_truth(pack)
    assert facts["promo_active"] is False
    assert not any(key.startswith("promo_") and key != "promo_active" for key in facts)
    assert facts["policy_chunk_ids"] == ["KM-01"]
    assert facts["policy_evidence"] == pack["policy"]
    assert facts["product_1_price_vnd"] == 90 and facts["product_2_price_vnd"] == 180
    assert facts["product_2_freeship"] is True


def test_ground_truth_promo_active_is_true_only_when_quote_applies_promo() -> None:
    pack = {
        "products": [
            {"quote": {"applied_promos": [{"promo_code": "AIR-OCT"}]}, "inventory": {}},
            {"quote": {"applied_promos": []}, "inventory": {}},
        ]
    }
    facts = derive_ground_truth(pack)
    assert facts["promo_active"] is True
    assert set(key for key in facts if key.startswith("promo_")) == {"promo_active"}


def test_pricing_address_uses_customer_region_only_when_call_has_no_address() -> None:
    assert pricing_address_for_call({}, {"region": "nam"}) == "Hồ Chí Minh"
    assert (
        pricing_address_for_call({"address": "Đà Nẵng"}, {"region": "nam"}) == "Đà Nẵng"
    )
    assert pricing_address_for_call({}, {"region": "unknown"}) is None


def test_region_conditioned_promotion_uses_crm_region_for_each_pack() -> None:
    def make(customer_id):
        return {
            "brief_id": "SC-REGION",
            "persona_id": "khach_so_gia",
            "channel": "hotline",
            "customer_id": customer_id,
            "customer_name": "Customer",
            "honorific": "anh",
            "calls": [
                {
                    "call_index": 1,
                    "call_date": "2026-10-15",
                    "customer_id": customer_id,
                    "products": [{"sku": "SKU-AP-X", "qty": 1}],
                    "promo_codes_in_play": ["NAM-SHIP0"],
                    "policy_chunk_ids": [],
                    "facts_to_establish": {},
                }
            ],
        }

    north = build_fact_pack(make("C001"), 1)
    south = build_fact_pack(make("C002"), 1)
    assert north["customer"]["crm"]["region"] == "bac"
    assert south["customer"]["crm"]["region"] == "nam"
    north_ineligible = {
        p["promo_code"]: p["reason"]
        for p in north["products"][0]["quote"]["ineligible_promos"]
    }
    assert north_ineligible["NAM-SHIP0"] == "region"
    assert any(
        p["promo_code"] == "NAM-SHIP0"
        for p in south["products"][0]["quote"]["applied_promos"]
    )
    assert north["products"][0]["promotion_evidence"][0]["eligible"] is False
    assert south["products"][0]["promotion_evidence"][0]["eligible"] is True


def test_facts_match_inventory_change_by_date() -> None:
    source = load_fixture_brief("SC-DEMO-01")
    source["calls"][0]["products"][0]["sku"] = "SKU-XM-4P"
    inventory_before = build_fact_pack(source, 1)["products"][0]["inventory"]
    source["calls"][0]["call_date"] = "2026-10-20"
    inventory_after = build_fact_pack(source, 1)["products"][0]["inventory"]
    assert inventory_before["in_stock"] is False and inventory_after["in_stock"] is True


def test_import_does_not_create_output_directories() -> None:
    script = """
from pathlib import Path
calls=[]
def observe(self,*args,**kwargs):
    calls.append(str(self))
Path.mkdir=observe
import data_gen.config
assert not calls, calls
"""
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_reference_tools_loader_does_not_write_bytecode_into_btc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen.generation import facts

    directory = tmp_path / "eval"
    directory.mkdir()
    (directory / "mock_tools.py").write_text("marker = True\n", encoding="utf-8")
    monkeypatch.setattr(facts, "EVAL_DIR", directory)
    assert facts.load_mock_tools().marker is True
    assert not (directory / "__pycache__").exists()


def test_fact_pack_uses_each_calls_channel() -> None:
    brief = load_fixture_brief("SC-002")
    brief["calls"][1]["channel"] = "zalo_oa"
    assert build_fact_pack(brief, 2)["channel"] == "zalo_oa"


@pytest.mark.parametrize("scenario_id", ["SC-001", "SC-002"])
def test_shared_phone_fact_pack_preserves_unresolved_crm(scenario_id: str) -> None:
    """Ground truth người gọi không được ghi đè kết quả CRM dùng chung SĐT."""
    path = ROOT / "dataset-workspace/briefs" / f"{scenario_id}.json"
    brief = json.loads(path.read_text(encoding="utf-8"))
    for call in brief["calls"]:
        customer = build_fact_pack(brief, call["call_index"])["customer"]
        crm = customer["crm"]
        assert customer["customer_id"] == call["customer_id"]
        assert crm["found"] is True
        assert crm["ambiguous"] is True
        assert not crm.get("customer_id")
        assert {candidate["customer_id"] for candidate in crm["candidates"]} == {
            "C034",
            "C035",
        }
        assert not ({"orders", "sessions", "region", "name"} & crm.keys())
        assert all(
            set(candidate) == {"customer_id", "name", "honorific"}
            for candidate in crm["candidates"]
        )


@pytest.mark.parametrize(
    "channel,identity_key",
    [("zalo_oa", "zalo_id"), ("chat_fanpage", "fb_id")],
)
def test_fact_pack_resolves_channel_identity(channel: str, identity_key: str) -> None:
    """Tra bằng định danh kênh thực tế của cuộc gọi."""
    from data_gen.generation.facts import load

    brief = load_fixture_brief("SC-002")
    call = brief["calls"][0]
    customer = next(
        customer
        for customer in load("catalog/crm_seed.json")["customers"]
        if customer.get(identity_key)
    )
    call["customer_id"] = customer["customer_id"]
    call["channel"] = channel
    call["channel_identity"] = customer[identity_key]
    crm = build_fact_pack(brief, call["call_index"])["customer"]["crm"]
    assert crm["ambiguous"] is False
    assert crm["customer_id"] == call["customer_id"]


def test_callback_args_and_returned_time_remain_distinct() -> None:
    brief = load_fixture_brief("SC-002")
    brief["calls"][0]["facts_to_establish"][
        "callback_requested_at"
    ] = "2026-10-26T09:00"
    brief["calls"][0]["success_if"]["args_match"]["callback_at"] = "2026-10-26T09:00"
    pack = build_fact_pack(brief, 1)
    assert pack["callback"]["moved_from"] == "2026-10-26T09:00"
    assert pack["callback"]["callback_at"] != "2026-10-26T09:00"
    assert (
        brief["calls"][0]["success_if"]["args_match"]["callback_at"]
        == "2026-10-26T09:00"
    )
