"""Đối chiếu quy tắc dùng chung với tool tham chiếu của BTC. Không gọi LLM."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from src.tools.shared_rules import (
    category_matches,
    classify_order_price,
    estimated_delivery,
    exchange_terms,
    normalize_vn_phone,
    partition_promotions,
    region_of,
    shift_callback,
)

_MOCK_PATH = Path(__file__).resolve().parents[3] / "BTC-cap-nhat-11-2026" / "eval" / "mock_tools.py"


def _reference_tools():
    spec = importlib.util.spec_from_file_location("btc_mock_tools", _MOCK_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_phone_accepts_country_code_and_rejects_short_numbers():
    assert normalize_vn_phone("+84 912 345 678") == "0912345678"
    assert normalize_vn_phone("84912345678") == "0912345678"
    assert normalize_vn_phone("0084912345678") == "0912345678"
    assert normalize_vn_phone("0912345678") == "0912345678"
    assert normalize_vn_phone("084912345678") is None
    assert normalize_vn_phone("123") is None


def test_region_and_delivery_match_reference_tool():
    reference = _reference_tools()
    addresses = ["Bình Dương", "hcm", "Hà Nội", "Đà Nẵng", "Huế", "không rõ", ""]
    for address in addresses:
        assert region_of(address) == reference._region_of(address)
    for on, address in (
        ("2026-10-15", "Hà Nội"),
        ("2026-10-15", "Cần Thơ"),
        ("2026-10-23", "Đà Nẵng"),
        ("2026-10-16", None),
    ):
        assert estimated_delivery(on, address) == reference._eta(on, address)


def test_missing_call_date_is_rejected():
    with pytest.raises(ValueError):
        estimated_delivery(None, "Hà Nội")
    with pytest.raises(ValueError):
        estimated_delivery("15/10/2026", "Hà Nội")


def test_callback_shift_matches_reference_and_keeps_sunday_hours():
    reference = _reference_tools()
    samples = (
        "2026-10-18T10:00:00",
        "2026-10-18T08:00:00",
        "2026-10-26T10:00:00",
    )
    for callback_at in samples:
        scheduled, moved_from = shift_callback(callback_at)
        recorded = reference.schedule_callback("0900000000", callback_at)
        assert scheduled.isoformat(timespec="minutes") == recorded["callback_at"]
        assert moved_from == recorded["moved_from"]


def test_non_stackable_gift_stays_exclusive():
    stackable, exclusive = partition_promotions(
        [
            {"promo_code": "GIFT", "type": "gift", "stackable": False},
            {"promo_code": "SHIP", "type": "freeship", "stackable": True},
        ]
    )
    assert [item["promo_code"] for item in stackable] == ["SHIP"]
    assert [item["promo_code"] for item in exclusive] == ["GIFT"]


def test_category_match_uses_prefix_like_the_reference_tool():
    assert category_matches("gia-dung/may-loc-khong-khi", "gia-dung")
    assert category_matches("gia-dung-x", "gia-dung")
    assert not category_matches("me-be", "gia-dung")


def test_cod_limit_uses_the_quoted_total_after_the_price_matches():
    assert classify_order_price(
        payment="COD", caller_price=9_000_000, quoted_unit=11_000_000, qty=1
    ) == "price_mismatch"
    assert classify_order_price(
        payment="COD", caller_price=11_000_000, quoted_unit=11_000_000, qty=1
    ) == "cod_limit_exceeded"
    assert classify_order_price(
        payment="bank", caller_price=11_000_000, quoted_unit=11_000_000, qty=1
    ) is None


def test_exchange_terms_follow_the_order_date():
    assert exchange_terms("2026-09-30", 0) == (20_000, "7 ngày làm việc")
    assert exchange_terms("2026-09-30", 2) == (20_000, "7 ngày làm việc")
    assert exchange_terms("2026-10-15", 0) == (0, "3-5 ngày làm việc")
    assert exchange_terms("2026-10-15", 1) == (60_000, "3-5 ngày làm việc")
