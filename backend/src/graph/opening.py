"""What the first reply of a return call should recall about the previous one."""
from __future__ import annotations

from typing import Any, Dict

from langchain_core.messages import HumanMessage

_BLOCKERS = {
    "can_hoi_nguoi_nha": "cần hỏi ý người nhà",
    "can_hoi_chong": "cần hỏi ý chồng",
    "can_hoi_vo": "cần hỏi ý vợ",
    "can_suy_nghi": "muốn suy nghĩ thêm",
    "can_so_sanh": "muốn so sánh thêm",
    "so_sanh_gia": "muốn so sánh giá bên khác",
}


def returning_points(state: Dict[str, Any]) -> list[str]:
    """Vietnamese clauses for the greeting; empty unless this is the first message of a return call."""
    brief = state.get("call_brief") or {}
    if not brief.get("is_returning") or sum(isinstance(m, HumanMessage) for m in state.get("messages") or []) != 1:
        return []
    facts = dict(brief.get("profile_facts") or {})
    for key, slot in ((state.get("current_call_context") or {}).get("slots") or {}).items():
        if (slot or {}).get("status") == "active":
            facts[key] = slot.get("value")   # a correction made now wins over the saved value

    def number(key):
        value = facts.get(key)
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    points = []
    if (area := number("room_area_m2")) is not None:
        points.append(f"phòng khoảng {area:g} mét vuông")
    if (budget := number("budget_vnd")) is not None:
        points.append("ngân sách khoảng " + f"{int(budget):,}".replace(",", ".") + " đồng")
    blockers = brief.get("open_blockers") or []
    code = str(facts.get("blocker") or "")
    blocker = _BLOCKERS.get(code) or (str(blockers[0]) if blockers else "")
    price = number("competitor_price_vnd")
    # A competitor's figure already says the customer is comparing: one clause, not two.
    if blocker and not (price is not None and code in {"so_sanh_gia", "can_so_sanh"}):
        points.append(blocker)
    if price is not None:
        points.append("thấy bên kia báo " + f"{int(price):,}".replace(",", ".") + " đồng")
    return points
