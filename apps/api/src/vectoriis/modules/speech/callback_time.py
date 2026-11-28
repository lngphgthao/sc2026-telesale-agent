"""Extract callback dates from ASR text without guessing missing information."""
import re
from datetime import date, timedelta

from .build_turns import _parse_vi_number


def extract_callback(text: str, call_date: str | None = None, contextual: bool = False) -> dict | None:
    if not re.search(r"\b(?:gọi lại|hẹn gọi|hẹn liên hệ)\b", text, re.I) and not (contextual and re.search(r"\bgọi\b", text, re.I)):
        return None
    if re.search(r"\bgọi lại đây\b", text, re.I):
        return None
    if re.search(r"\b(?:chị|anh|cô|chú|bác|em) mai gọi lại\b", text, re.I):
        return None

    # shortcut: only explicit dates, today, tomorrow and the day after tomorrow; extend for other expressions.
    number = r"(?:\d{1,2}|(?:không|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mười|mươi)(?:\s+(?!năm\s+(?:\d{4}\b|(?:một|hai)\s+nghìn\b))(?:một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mươi)){0,3})"
    year_pattern = r"(?:\d{4}|(?:một|hai)\s+nghìn(?:\s+(?:không|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mười|mươi|trăm)){0,5})"
    dates = list(re.finditer(
        rf"\b(?:hôm nay|ngày mai|mai|ngày kia|ngày\s+{number}\s+tháng\s+{number}(?:\s+năm\s+{year_pattern})?|\d{{1,2}}[/-]\d{{1,2}}[/-]\d{{4}})\b",
        text, re.I,
    ))
    result = {"raw_text": text, "status": "unresolved", "confirmation_status": "unconfirmed", "date": None, "time": None, "period": None}
    moved = re.search(r"\b(?:chuyển|dời|đổi)\s+lịch\s+gọi\s+lại\b.*?\bsang\b", text, re.I)
    result["intent"] = "historical" if re.search(r"\b(?:hôm trước|lần trước|đợt trước)\b", text, re.I) and not moved else "proposed"
    if not dates:
        if not re.search(r"\b(?:ghi nhận lịch|hẹn gọi|hẹn liên hệ|chuyển lịch|dời lịch|đổi lịch)\b", text, re.I):
            return None
    elif len(dates) > 1:
        following = [match for match in dates if moved and match.start() >= moved.end()]
        if len(following) != 1:
            return result
        dates = following

    if contextual and len(dates) == 1:
        result["confirmation_status"] = "confirmed"

    if dates:
        phrase = dates[0].group().lower()
        try:
            base = date.fromisoformat(call_date) if call_date else None
            if phrase in {"hôm nay", "ngày mai", "mai", "ngày kia"}:
                if base:
                    offset = 0 if phrase == "hôm nay" else 2 if phrase == "ngày kia" else 1
                    result["date"] = (base + timedelta(days=offset)).isoformat()
            else:
                if phrase.startswith("ngày "):
                    explicit = re.fullmatch(rf"ngày\s+({number})\s+tháng\s+({number})(?:\s+năm\s+({year_pattern}))?", phrase)
                    day_text, month_text, year_text = explicit.groups()
                    day = int(day_text) if day_text.isdigit() else _parse_vi_number(day_text)
                    month = int(month_text) if month_text.isdigit() else _parse_vi_number(month_text)
                    year = (int(year_text) if year_text.isdigit() else _parse_vi_number(year_text.replace("không trăm", ""))) if year_text else None
                else:
                    day, month, year = map(int, re.findall(r"\d+", phrase))
                if year:
                    result["date"] = date(year, month, day).isoformat()
        except (ValueError, TypeError):
            return result

    time_text = text[moved.end():] if moved else text
    periods = re.findall(r"\b(sáng|trưa|chiều|tối)\b", time_text, re.I)
    times = list(re.finditer(r"\b(\d{1,2}|một|hai|ba|bốn|năm|sáu|bảy|tám|chín|mười|mười một|mười hai)\s+giờ(?:\s+(\d{1,2}|rưỡi))?\b", time_text, re.I))
    if len(periods) > 1 or len(times) > 1:
        return result
    if periods:
        result["period"] = periods[0].lower()
    if times:
        match = times[0]
        hour = int(match[1]) if match[1].isdigit() else _parse_vi_number(match[1])
        minute = 30 if match[2] == "rưỡi" else int(match[2] or 0)
        if hour is None or hour > 23 or minute > 59:
            return result
        if result["period"] in {"chiều", "tối"} and 1 <= hour <= 11:
            hour += 12
        elif result["period"] == "sáng" and hour == 12:
            hour = 0
        if (result["period"] and not (hour == 12 and result["period"] == "tối")) or hour == 0 or hour > 12:
            result["time"] = f"{hour:02d}:{minute:02d}"
    if result["date"] and (not times or result["time"]):
        result["status"] = "resolved"
    return result


def attach_callbacks(dialogue: dict, call_date: str | None = None) -> None:
    """Rebuild callback candidates from every ASR turn."""
    dialogue.pop("callback", None)
    candidates = []
    for position, turn in enumerate(dialogue["turns"]):
        turn.pop("callback", None)
        previous = dialogue["turns"][position - 1] if position else None
        contextual = bool(previous and previous.get("speaker") == "A" and turn.get("speaker") == "C" and candidates and candidates[-1]["turn_idx"] == previous["idx"])
        callback = extract_callback(turn["raw_text"], call_date, contextual)
        if callback:
            if contextual and any(item.get("role_source") in {"lexical_inference", "semantic_inference", "silence_alternation", "voice_cluster_anchored"} for item in (previous, turn)):
                callback["confirmation_status"] = "unconfirmed"
            callback["turn_idx"] = turn["idx"]
            turn["callback"] = callback
            if callback["intent"] == "proposed":
                candidates.append(callback)
    confirmed = [candidate for candidate in candidates if candidate["confirmation_status"] == "confirmed"]
    resolved = [candidate for candidate in candidates if candidate["status"] == "resolved"]
    if len(confirmed) == 1:
        dialogue["callback"] = confirmed[0]
    elif len(resolved) == 1:
        dialogue["callback"] = resolved[0]
    elif len(candidates) == 1:
        dialogue["callback"] = candidates[0]
    elif candidates:
        dialogue["callback"] = {"status": "unresolved", "confirmation_status": "unconfirmed", "candidates": candidates}
