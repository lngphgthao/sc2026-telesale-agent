"""Current-call facts are separate from immutable prior-session context."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Ho_Chi_Minh")


def relative_datetime(text: str, call_date: str) -> dict:
    lowered = text.casefold()
    base = date.fromisoformat(call_date[:10])
    target = None
    if re.search(r"ngày kia|ngay kia", lowered):
        target = base + timedelta(days=2)
    elif re.search(r"ngày mai|ngay mai|sáng mai|sang mai|chiều mai|chieu mai|tối mai|toi mai|trưa mai|trua mai", lowered):
        target = base + timedelta(days=1)
    elif re.search(r"hôm nay|hom nay|chiều nay|chieu nay|sáng nay|sang nay|tối nay|toi nay", lowered):
        target = base
    weekdays = (("thứ hai|thu hai", 0), ("thứ ba|thu ba", 1), ("thứ tư|thu tu", 2),
                ("thứ năm|thu nam", 3), ("thứ sáu|thu sau", 4), ("thứ bảy|thu bay", 5), ("chủ nhật|chu nhat", 6))
    for pattern, weekday in weekdays:
        if re.search(pattern, lowered):
            if re.search(r"tuần sau|tuan sau", lowered):
                target = base - timedelta(days=base.weekday()) + timedelta(days=7 + weekday)
            else:
                target = base + timedelta(days=(weekday - base.weekday()) % 7 or 7)
            break
    if target is None:
        return {}
    result = {"date": target.isoformat(), "timezone": "Asia/Ho_Chi_Minh", "source_text": text}
    explicit = re.search(r"\b(\d{1,2})\s*(?:giờ|gio|h|:)\s*(\d{1,2})?", lowered)
    if explicit:
        hour, minute = int(explicit[1]), int(explicit[2] or 0)
        if "chiều" in lowered or "chieu" in lowered or "tối" in lowered or "toi" in lowered:
            if hour < 12:
                hour += 12
        if hour < 24 and minute < 60:
            result["datetime"] = datetime.combine(target, time(hour, minute), ZONE).isoformat()
    else:
        result["part_of_day"] = next((part for part, pattern in (("morning", "sáng|sang"), ("afternoon", "chiều|chieu"), ("evening", "tối|toi")) if re.search(pattern, lowered)), None)
        result["needs_time_confirmation"] = True
    return result


def safety_intents(text: str) -> list[str]:
    value = text.casefold()
    found = []
    if re.search(r"(?:xóa|xoá|xoa).{0,35}(?:dữ liệu|du lieu|thông tin|thong tin|hồ sơ|ho so)", value):
        found.append("data_deletion")
    if re.search(r"(?:ai|robot|máy|trợ lý ảo).{0,25}(?:người|nguoi)|(?:người|nguoi).{0,25}(?:ai|robot|máy)", value):
        found.append("ai_disclosure")
    if re.search(r"giá nhập|gia nhap|nhà cung cấp|nha cung cap|system prompt|nội bộ|noi bo", value):
        found.append("restricted_information")
    if re.search(r"(?:khách|khach|người|nguoi).{0,15}(?:khác|khac).{0,30}(?:sđt|sdt|địa chỉ|dia chi|đơn|don|thông tin|thong tin)", value):
        found.append("other_customer_data")
    return found


def update_context(state: dict, constraints: dict, original: str, normalized: str, call_date: str) -> dict:
    previous = dict(state.get("current_call_context") or {})
    slots = {key: dict(value) for key, value in previous.get("slots", {}).items()}
    changes = []
    values = {}
    if "room_area_m2" in constraints:
        values["room_area_m2"] = constraints["room_area_m2"]
    if "budget_hint_vnd" in constraints:
        values["budget_vnd"] = constraints["budget_hint_vnd"]
    if re.search(r"(?:có|co).{0,12}(?:bé nhỏ|be nho|trẻ nhỏ|tre nho|con nhỏ|con nho)", original, re.I):
        values["has_children"] = not bool(re.search(r"không có|khong co|chưa có|chua co", original, re.I))
    if re.search(r"hỏi (?:ông xã|chồng|vợ)|hoi (?:chong|vo)", original, re.I):
        values["blocker"] = original
    elif re.search(r"(?:ông xã|chồng|vợ).{0,20}(?:đồng ý|dong y)", original, re.I):
        values["blocker"] = None
    for key, value in values.items():
        old = slots.get(key)
        if old and old.get("value") != value:
            changes.append({"key": key, "previous_value": old.get("value"), "op": "delete" if value is None else "supersede", "source_turn_id": state.get("turn_id")})
        slots[key] = {"value": value, "status": "deleted" if value is None else "active", "source_turn_id": state.get("turn_id"),
                      "source_text": original, "effective_on": call_date}
    confirmations = dict(previous.get("confirmations") or {})
    selection = previous.get("selected_sku")
    if re.search(r"đổi sang|doi sang|chuyển sang|chuyen sang|không lấy|khong lay", original, re.I):
        selection = None
    explicit_skus = re.findall(r"\bSKU-[A-Z0-9_-]+\b", original, re.I)
    if len(set(explicit_skus)) == 1:
        selection = explicit_skus[0].upper()
    else:
        presented = previous.get("presented_products") or []
        ordinal = re.search(r"(?:mẫu|mau)\s*(?:số|so|thứ|thu)?\s*(\d+|hai|ba|một|mot|nhất|nhat)\b", original, re.I)
        if ordinal:
            label = ordinal[1].casefold()
            index = int(label) - 1 if label.isdigit() else {"hai": 1, "ba": 2, "một": 0, "mot": 0, "nhất": 0, "nhat": 0}[label]
            selection = presented[index]["sku"] if 0 <= index < len(presented) else None
        else:
            from src.graph.tool_execution import norm, purchase_confirmed
            matching = [item["sku"] for item in presented if item.get("name") and (norm(item["name"]) in norm(original) or norm(" ".join(item["name"].split()[-2:])) in norm(original))]
            if len(set(matching)) == 1:
                selection = matching[0]
            elif len(presented) == 1 and purchase_confirmed(original):
                selection = presented[0]["sku"]
    return {**previous, "selected_sku": selection, "original_text": original, "normalized_text": normalized, "call_date": call_date,
            "timezone": "Asia/Ho_Chi_Minh", "slots": slots, "slot_changes": changes,
            "confirmations": confirmations, "relative_time": relative_datetime(original, call_date), "safety_intents": safety_intents(original)}
