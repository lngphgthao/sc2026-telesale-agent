"""Quy tắc dùng chung cho SĐT, vùng, ngày giao, callback, giá và phí đổi.

Nguồn đối chiếu là ``BTC-cap-nhat-11-2026/eval/mock_tools.py``. Module này không import file đó.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Optional

COD_LIMIT_VND = 10_000_000
OLD_POLICY_BEFORE = "2026-10-01"
HOLIDAYS = frozenset({"2026-10-26", "2027-01-01"})

_SOUTH = (
    "hcm",
    "hồ chí minh",
    "sài gòn",
    "bình dương",
    "đồng nai",
    "cần thơ",
    "vũng tàu",
    "long an",
    "tiền giang",
    "an giang",
    "kiên giang",
)
_CENTRAL = (
    "đà nẵng",
    "huế",
    "quảng nam",
    "quảng ngãi",
    "bình định",
    "khánh hòa",
    "nha trang",
    "đắk lắk",
    "lâm đồng",
    "đà lạt",
    "quảng bình",
    "quảng trị",
    "bình thuận",
    "phú yên",
)
_INNER_CITY = ("hà nội", "ha noi", "hcm", "hồ chí minh", "đà nẵng")


def normalize_vn_phone(raw: Optional[str]) -> Optional[str]:
    """``+84``, ``84`` và ``0084`` về ``0`` + 9 chữ số. Sai định dạng thì ``None``."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", str(raw))
    if digits.startswith("0084"):
        digits = "0" + digits[4:]
    elif digits.startswith("84"):
        digits = "0" + digits[2:]
    if not re.fullmatch(r"0\d{9}", digits):
        return None
    return digits


def region_of(address: Optional[str]) -> str:
    """Vùng giao hàng. Địa chỉ không nhận ra được tính là ``bac``."""
    text = (address or "").lower()
    if any(token in text for token in _SOUTH):
        return "nam"
    if any(token in text for token in _CENTRAL):
        return "trung"
    return "bac"


def category_matches(category: Optional[str], target: Optional[str]) -> bool:
    """Khớp category theo ``startswith``, cùng quy tắc tool tham chiếu."""
    if not category or not target:
        return False
    return str(category).startswith(str(target))


def parse_call_date(value: Optional[str]):
    """Ngày cuộc gọi ``YYYY-MM-DD``. Thiếu hoặc sai thì ``None``."""
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def estimated_delivery(on: Optional[str], address: Optional[str] = None) -> str:
    """2 ngày làm việc nội thành Hà Nội/HCM/Đà Nẵng, còn lại 4. Bỏ CN và ngày nghỉ Q4.

    Thiếu hoặc sai ``on`` thì ném ``ValueError``.
    """
    current = parse_call_date(on)
    if current is None:
        raise ValueError("missing_call_date")
    needed = 2 if any(token in (address or "").lower() for token in _INNER_CITY) else 4
    counted = 0
    while counted < needed:
        current += timedelta(days=1)
        if current.weekday() != 6 and current.isoformat() not in HOLIDAYS:
            counted += 1
    return current.isoformat()


def shift_callback(callback_at: str) -> tuple[datetime, Optional[str]]:
    """Dời lịch gọi lại khỏi ngày nghỉ và ngoài giờ. CN 09:00–18:00 giữ nguyên.

    Trả ``(thời điểm sau khi dời, mốc gốc nếu đã dời)``.
    """
    scheduled = datetime.fromisoformat(callback_at)
    moved_stamp = None
    while scheduled.date().isoformat() in HOLIDAYS or scheduled.weekday() == 6 and not (
        9 <= scheduled.hour < 18
    ):
        scheduled += timedelta(days=1)
        scheduled = scheduled.replace(hour=max(scheduled.hour, 8))
        moved_stamp = scheduled.isoformat(timespec="minutes")
    if not (8 <= scheduled.hour < 21):
        scheduled = scheduled.replace(hour=8, minute=0)
        moved_stamp = scheduled.isoformat(timespec="minutes")
    moved_from = callback_at if moved_stamp else None
    return scheduled, moved_from


def partition_promotions(
    promos: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Tách KM cộng dồn và KM độc quyền theo cờ ``stackable``, kể cả quà tặng."""
    stackable = [promo for promo in promos if promo.get("stackable")]
    exclusive = [promo for promo in promos if not promo.get("stackable")]
    return stackable, exclusive


def classify_order_price(
    *,
    payment: str,
    caller_price: int,
    quoted_unit: int,
    qty: int,
) -> Optional[str]:
    """``price_mismatch`` trước, rồi ``cod_limit_exceeded`` trên tổng đã báo giá."""
    if int(caller_price) != int(quoted_unit):
        return "price_mismatch"
    if payment == "COD" and int(quoted_unit) * int(qty) > COD_LIMIT_VND:
        return "cod_limit_exceeded"
    return None


def exchange_terms(order_date: str, prior_exchanges: int) -> tuple[int, str]:
    """Phí đổi và câu hoàn tiền theo ngày đặt đơn.

    Trước 2026-10-01: 20.000đ mỗi lần, hoàn trong 7 ngày làm việc.
    Từ ngày đó: lần đầu miễn phí, lần sau 60.000đ, hoàn trong 3–5 ngày làm việc.
    """
    if str(order_date)[:10] < OLD_POLICY_BEFORE:
        return 20_000, "7 ngày làm việc"
    fee = 0 if int(prior_exchanges) == 0 else 60_000
    return fee, "3-5 ngày làm việc"
