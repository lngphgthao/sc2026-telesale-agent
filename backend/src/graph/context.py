"""Current-call facts are separate from immutable prior-session context."""
from __future__ import annotations

import json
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


def default_callback_at(call_date: str) -> str:
    """Next business morning when the customer deferred without a clock time."""
    target = date.fromisoformat(call_date[:10]) + timedelta(days=1)
    holidays = {"2026-10-26", "2027-01-01"}
    while target.isoformat() in holidays or target.weekday() == 6:
        target += timedelta(days=1)
    return datetime.combine(target, time(9, 0), ZONE).isoformat()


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


def conversation_paused(text: str) -> bool:
    if re.search(r"(?:em|shop|bên em).{0,8}(?:gọi|goi|nhắn|nhan).{0,12}(?:lại|lai)", text, re.I):
        return False
    return bool(re.search(
        r"(?:gọi|goi|nhắn|nhan|liên hệ|lien he).{0,10}(?:lại|lai).{0,16}(?:em|nhé|nhe|nha|sau|khác|khac)"
        r"|(?:hỏi|hoi).{0,24}(?:ông xã|ong xa|chồng|chong|vợ|vo)"
        r"|(?:tạm dừng|tam dung|dừng ở đây|dung o day)"
        r"|(?:thôi|thoi).{0,25}(?:để|de).{0,30}(?:xem|hỏi|hoi|trao đổi|trao doi)",
        text, re.I,
    ))


def _product_record(previous: dict, sku: str | None) -> dict:
    if not sku:
        return {}
    presented = previous.get("presented_products") or []
    row = next((item for item in presented if item.get("sku") == sku), {})
    status = (previous.get("product_status") or {}).get(sku) or {}
    return {**row, **{key: value for key, value in status.items() if value is not None}}


def _replacement_sku(previous: dict, focus: str, presented: list) -> str | None:
    """Keep the focused SKU while it is still available. Switch only when it is not."""
    focused = _product_record(previous, focus)
    unavailable = focused.get("discontinued") is True or focused.get("in_stock") is False
    if not unavailable:
        return None
    alternatives = [item["sku"] for item in presented if item.get("sku") and item["sku"] != focus]
    choices = []
    successor = focused.get("successor_sku")
    if isinstance(successor, str):
        choices.append(successor)
    choices.extend(sku for sku in alternatives if sku not in choices)
    unique = list(dict.fromkeys(choices))
    return unique[0] if len(unique) == 1 else None


def update_context(state: dict, constraints: dict, original: str, normalized: str, call_date: str) -> dict:
    previous = dict(state.get("current_call_context") or {})
    slots = {key: dict(value) for key, value in previous.get("slots", {}).items()}
    changes = []
    values = {}
    address = re.search(r"(?:địa chỉ|dia chi)(?:\s+(?:cũ|cu|mới|moi|nhận hàng|nhan hang|giao hàng|giao hang))?(?:\s+(?:của\s+(?:chị|anh|c|cô|tôi|mình)))?\s*(?:là|la|:)?\s*(\d[^?!\n]+)", original, re.I)
    if not address:
        address = re.search(r"(?:giao|gửi|gui)\s+(?:về|ve|đến|den|tới|toi)\s*(\d[^?!\n]+)", original, re.I)
    historical_address = bool(re.search(r"địa chỉ cũ|dia chi cu", original, re.I))
    address_inquiry = bool(re.search(r"địa chỉ|dia chi", original, re.I) and re.search(r"(?:còn|con|có|co)\s+lưu|(?:còn|con)\s+không|(?:có|co)\s+lưu|(?:cũ|cu)\b", original, re.I))
    if address:
        value = re.sub(r"\s+(?:không|ko|k|em|nhé|nha|ạ)\s*.*$", "", address[1], flags=re.I).strip(" ,.;")
        if len(value) >= 8:
            values["address"] = value
    if re.search(r"(?:giao|gửi|gui).{0,30}(?:địa chỉ đó|dia chi do|địa chỉ cũ|dia chi cu|như cũ|nhu cu)", original, re.I) and slots.get("address"):
        values["address"] = slots["address"]["value"]
        historical_address = False
    if re.search(r"\bCOD\b|thanh toán khi nhận|thanh toan khi nhan", original, re.I):
        values["payment"] = "COD"
    size_match = re.search(r"\bsize\s*(3[5-9]|4[0-6]|xs|s|m|l|xl|xxl)\b", original, re.I)
    if size_match and not re.search(r"\bsize\s*(?:nào|nao|gì|gi)\b", original, re.I):
        values["size"] = size_match[1].upper() if size_match[1].isalpha() else size_match[1]
    color_match = re.search(r"\bmàu\s+(?!nào\b|nao\b|gì\b|gi\b)([^\s,.;?]+)", original, re.I)
    if color_match:
        values["color"] = color_match[1]
    if "room_area_m2" in constraints:
        values["room_area_m2"] = constraints["room_area_m2"]
    if "budget_hint_vnd" in constraints:
        values["budget_vnd"] = constraints["budget_hint_vnd"]
    if re.search(r"(?:có|co).{0,12}(?:bé nhỏ|be nho|trẻ nhỏ|tre nho|con nhỏ|con nho)", original, re.I):
        values["has_children"] = not bool(re.search(r"không có|khong co|chưa có|chua co", original, re.I))
    if re.search(r"hỏi (?:lại\s+)?(?:con|cháu|ông xã|chồng|vợ)|hoi (?:lai\s+)?(?:con|chau|chong|vo)|trao đổi với (?:con|cháu)|trao doi voi (?:con|chau)", original, re.I):
        lowered = original.casefold()
        if re.search(r"ông xã|ong xa|chồng|chong", lowered):
            values["blocker"] = "cần hỏi chồng"
        elif re.search(r"vợ|vo", lowered):
            values["blocker"] = "cần hỏi vợ"
        elif re.search(r"con|cháu|chau", lowered):
            values["blocker"] = "cần hỏi người nhà"
        else:
            values["blocker"] = original
    elif re.search(r"(?:ông xã|chồng|vợ).{0,20}(?:đồng ý|dong y)", original, re.I):
        values["blocker"] = None
    for key, value in values.items():
        old = slots.get(key)
        if old and old.get("value") != value:
            changes.append({"key": key, "previous_value": old.get("value"), "op": "delete" if value is None else "supersede", "source_turn_id": state.get("turn_id")})
        slots[key] = {"value": value, "status": "deleted" if value is None else "active", "source_turn_id": state.get("turn_id"),
                      "source_text": original, "effective_on": call_date}
        if key == "address":
            slots[key]["requires_delivery_confirmation"] = historical_address
    confirmations = dict(previous.get("confirmations") or {})
    if slots.get("address", {}).get("status") == "active" and re.search(r"(?:giao|gửi|gui).{0,40}(?:địa chỉ đó|dia chi do|địa chỉ này|dia chi nay)", original, re.I):
        confirmations["address:" + json.dumps(slots["address"]["value"], ensure_ascii=False, sort_keys=True)] = state.get("turn_id")
    candidates = [*(previous.get("presented_products") or []), *((state.get("historical_call_brief") or {}).get("products_advised") or [])]
    from src.graph.tool_execution import named_catalog_product, norm
    mentioned = {item["sku"]: item for item in candidates if item.get("sku") and item.get("name") and norm(item["name"]) in norm(original)}
    named = named_catalog_product(original)
    focus = previous.get("interested_sku")
    if named:
        focus = named["sku"]
    elif len(mentioned) == 1:
        focus = next(iter(mentioned))
    selection = previous.get("selected_sku")
    rejected_sku = previous.get("rejected_sku")
    from src.graph.tool_execution import purchase_confirmed, rejects_current_product
    need_changed = rejects_current_product(original)
    asks_replacement = bool(re.search(r"mẫu thay thế|mau thay the|mẫu mới|mau moi", original, re.I))
    if need_changed:
        rejected_sku = (named or {}).get("sku") or focus
        selection = None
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
            from src.graph.tool_execution import norm
            matching = [item["sku"] for item in presented if item.get("name") and (norm(item["name"]) in norm(original) or norm(" ".join(item["name"].split()[-2:])) in norm(original))]
            if need_changed:
                selection = None
            elif len(set(matching)) == 1:
                selection = matching[0]
            elif focus and purchase_confirmed(original) and asks_replacement:
                selection = _replacement_sku(previous, focus, presented)
            elif len(presented) == 1 and purchase_confirmed(original):
                only = presented[0]["sku"]
                focused = _product_record(previous, focus) if focus else {}
                unavailable = focused.get("discontinued") is True or focused.get("in_stock") is False
                selection = focus if focus and only != focus and not unavailable else only
    if named and purchase_confirmed(original) and not asks_replacement and not need_changed:
        selection = named["sku"]
    elif purchase_confirmed(original) and not asks_replacement and not need_changed and not selection:
        if focus:
            selection = focus
        else:
            advised = [item.get("sku") for item in ((state.get("historical_call_brief") or state.get("call_brief") or {}).get("products_advised") or []) if isinstance(item, dict) and item.get("sku")]
            unique = list(dict.fromkeys(advised))
            if len(unique) == 1:
                selection = unique[0]
    replacement_unresolved = bool(asks_replacement and purchase_confirmed(original) and not selection)
    need_known = previous.get("need_known", False) or bool(re.search(r"\b(?:áo|giày|máy|nồi|quạt|xe đẩy|sản phẩm|SKU-)\b", original, re.I))
    carried = {key: value for key, value in previous.items() if key != "trace_labels"}
    return {**carried, "need_known": need_known, "need_changed": need_changed, "rejected_sku": rejected_sku,
            "address_inquiry": address_inquiry, "replacement_unresolved": replacement_unresolved,
            "paused": conversation_paused(original), "interested_sku": focus, "selected_sku": selection, "original_text": original, "normalized_text": normalized, "call_date": call_date,
            "timezone": "Asia/Ho_Chi_Minh", "slots": slots, "slot_changes": changes,
            "confirmations": confirmations, "relative_time": relative_datetime(original, call_date), "safety_intents": safety_intents(original)}
