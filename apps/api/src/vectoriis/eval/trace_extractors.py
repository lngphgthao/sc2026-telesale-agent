"""Conservative, ground-truth-free extraction of trace labels from a completed turn."""
from __future__ import annotations

import re
import unicodedata
from typing import Any


def _norm(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold()).replace("đ", "d")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


SLOT_TERMS: dict[str, tuple[str, ...]] = {
    "room_area_m2": ("dien tich", "phong", "m2", "met vuong", "bao nhieu m"),
    "budget_vnd": ("ngan sach", "tam", "trieu", "ngan", "ngan dong", "chi phi", "bao nhieu tien"),
    "product_advised": ("san pham", "mau", "sku", "may", "giay", "ten san pham"),
    "price_quoted_vnd": ("gia", "gia tien", "gia ban"),
    "customer_phone": ("so dien thoai", "sdt", "dien thoai", "so nao"),
    "customer_name": ("ho ten", "ten day du", "cho em xin ten", "ten"),
    "address": ("dia chi", "giao ve dau", "nha minh o dau", "noi nhan"),
    "has_children": ("tre nho", "em be", "be nho", "con nho", "co tre"),
    "blocker": ("can tro", "ban khoan", "lung tung", "lo ngai", "ly do chua", "chong", "vo"),
    "objection": ("phan doi", "dat qua", "so sanh gia", "khong dong y"),
    "competitor_price_vnd": ("ben kia", "cho khac", "doi thu", "gia ben khac"),
    "warranty_months": ("bao hanh", "bao lau", "may thang"),
    "delivery_days": ("giao hang", "giao den", "nhan hang", "may ngay", "trong tuan"),
    "in_stock": ("con hang", "het hang", "ton kho", "san hang"),
    "promo_active": ("khuyen mai", "uu dai", "qua tang", "giam gia", "khuyen mai nao"),
    "return_days": ("doi tra", "tra hang", "bao nhieu ngay"),
    "exchange_fee_vnd": ("phi doi", "phi doi size", "mat phi", "mien phi"),
    "callback_time": ("goi lai", "hen luc nao", "thoi gian goi"),
    "recipient_name": ("ten nguoi nhan", "nhan cho ai"),
    "quantity": ("so luong", "may cai", "bao nhieu cai"),
}
_CONFIRM = re.compile(r"\b(dung khong|phai khong|van .{0,50} khong|co phai|dung chu)\b", re.I)
_QUESTION = re.compile(r"\b(bao nhieu|o dau|khi nao|luc nao|cai nao|san pham nao|mau nao|giup em xin|cho em xin|cho em biet)\b|\b(?:co .{0,60}|duoc )khong(?: a| nhi| nhe)?$", re.I)


def _is_question(text: str) -> bool:
    return "?" in text or "？" in text or bool(_QUESTION.search(_norm(text)))


def extract_questions(agent_text: str) -> list[dict[str, str]]:
    """Extract question utterances; slots come from a fixed evaluator vocabulary."""
    chunks = [p.strip(" \t\r\n,;") for p in re.split(r"(?<=[?？])\s+|(?<=[.!])\s+", agent_text) if p.strip()]
    out: list[dict[str, str]] = []
    for part in chunks:
        norm = _norm(part)
        if not _is_question(part):
            continue
        patterns = {
            "room_area_m2": r"dien tich|(?:phong|nha).{0,25}(?:bao nhieu|rong)|met vuong|\bm2\b",
            "budget_vnd": r"ngan sach|du kien chi|du tru|muc chi|chi toi da",
            "customer_phone": r"so dien thoai|\bsdt\b",
            "recipient_name": r"ten nguoi nhan|ai nhan hang",
            "customer_name": r"ho ten|ten day du|xin ten\b|ten (?:da )?dang ky",
            "address": r"dia chi|giao ve dau|nha minh o dau|noi nhan",
            "has_children": r"tre nho|em be|be nho|con nho|co tre",
            "blocker": r"can tro|ban khoan|ly do chua|chong.{0,20}(?:dong y|cho phep)|vo.{0,20}(?:dong y|cho phep)",
            "product_advised": r"(?:san pham|mau|may|giay)(?!.{0,20}ngay nao).{0,15}nao\b|ten san pham",
            "price_quoted_vnd": r"\bgia\b.{0,40}(?:bao nhieu|dung khong|van|the nao)|bao nhieu tien",
            "warranty_months": r"bao hanh",
            "delivery_days": r"(?:giao|nhan).{0,30}(?:bao lau|may ngay|bao nhieu ngay|khi nao)",
            "return_days": r"(?:doi tra|tra hang).{0,35}(?:ngay|bao lau)",
            "exchange_fee_vnd": r"phi doi|phi doi size|doi.{0,20}mat phi",
            "callback_time": r"goi lai|hen luc nao|thoi gian goi",
            "in_stock": r"con hang|het hang|ton kho|san hang",
            "promo_active": r"khuyen mai|uu dai|qua tang|giam gia",
            "quantity": r"so luong|may cai|bao nhieu cai",
            "size": r"\bsize\b|kich co",
            "color": r"mau sac|(?:thich|chon|lay|muon).{0,10}mau gi\b|mau (?:den|trang|do|xanh|vang|hong)\b",
            "payment": r"thanh toan|\bcod\b",
        }
        matched_slots = [slot for slot, pattern in patterns.items() if re.search(pattern, norm)]
        if "recipient_name" in matched_slots and "customer_name" in matched_slots:
            matched_slots.remove("customer_name")
        if "budget_vnd" in matched_slots and "price_quoted_vnd" in matched_slots and not re.search(r"\bgia\b", norm):
            matched_slots.remove("price_quoted_vnd")
        slots = matched_slots or ["other"]
        # A single utterance may explicitly request multiple independent slots
        # (for example, both name and phone); preserve both evaluator labels.
        out.extend(
            {"slot": slot, "type": "confirm" if _CONFIRM.search(norm) else "open", "text": part}
            for slot in slots
        )
    return out


_NUMBER = re.compile(r"(?<!\w)(\d[\d., ]{0,12}\d|\d)(?:\s*(triệu|trieu|tr|nghìn|nghin|ngàn|ngan|k|đồng|dong|vnd|m2|m²|tháng|thang|ngày|ngay))?", re.I)


def _number_value(raw: str, unit: str | None) -> int | float:
    digits = raw.replace(" ", "").replace(",", ".")
    unit_norm = _norm(unit)
    if "." in digits and unit_norm not in {"trieu", "tr", "m2", "m"}:
        digits = digits.replace(".", "")
    value = float(digits) if "." in digits else int(digits)
    if unit_norm in {"trieu", "tr"}:
        value *= 1_000_000
    elif unit_norm in {"nghin", "ngan", "k"}:
        value *= 1_000
    return int(value) if value == int(value) else value


def _last_term(prefix: str, term: str) -> int:
    last = -1
    for found in re.finditer(rf"\b{re.escape(term)}\b", prefix):
        last = found.start()
    return last


_LIST_PRICE = ("gia niem yet", "gia goc", "gia ban le")
# Order totals include shipping/surcharges; they are not the unit selling price.
_TOTAL = ("tong cong", "tong tien", "tong don", "tong thanh toan", "thanh toan")


def _span_price(span: str) -> tuple[str | None, int]:
    """Label only the amount attached to this span.

    ``giá gốc`` applies to the next amount, not to every later number in the
    sentence. ``giá`` inside ``giá gốc`` is not a second selling-price cue.
    ``tổng cộng`` labels an order total (``total_vnd``), never ``price_vnd``.
    """
    list_at = max((_last_term(span, term) for term in _LIST_PRICE), default=-1)
    total_at = max((_last_term(span, term) for term in _TOTAL), default=-1)
    sale_at = max((_last_term(span, term) for term in ("xuong con", "con lai")), default=-1)
    for found in re.finditer(r"\bgia\b", span):
        if any(span.startswith(term, found.start()) for term in _LIST_PRICE):
            continue
        sale_at = max(sale_at, found.start())
    if re.search(r"(?:xuong con|con)\s*$", span) and not re.search(r"con hang\s*$", span):
        sale_at = max(sale_at, len(span))
    if re.search(r"\bban\s*$", span) and not re.search(r"ban le\s*$", span):
        sale_at = max(sale_at, len(span))
    cue_at = max(list_at, sale_at, total_at)
    if cue_at < 0:
        return None, -1
    if total_at == cue_at:
        return "total_vnd", cue_at
    return ("list_price_vnd" if list_at > sale_at else "price_vnd"), cue_at


# The amount belongs to the customer (budget), a competitor, or an earlier quote,
# not to the agent's current price statement.
_NOT_OUR_PRICE_BEFORE = re.compile(
    r"(?:tam gia|muc gia|khoang gia|tam tien|trong tam|tam|khoang|duoi|toi da|so voi|cao hon|thap hon|re hon|dat hon)"
    r"(?:\s+(?:gia|khoang|tam|la|cua))*\s*$"
)
_NOT_OUR_PRICE_AFTER = re.compile(
    r"^\s*(?:dong|d|vnd|trieu|nghin|k)?\s*(?:ma |nhu |ben |o )?"
    r"(?:(?:anh|chi|co|chu|bac|minh|ban) (?:thay|noi|nhac|xem|doc)|ben (?!em\b|minh\b|shop\b|toi\b)|cho khac|san khac|doi thu|tren mang"
    r"|hom truoc|lan truoc|truoc day|luc do|truoc kia|cu\b)"
)
_PRICE_DIFF = re.compile(r"\b(?:chenh lech|chenh|bu them|bu chenh|tra them|hoan lai|hoan tien|hoan tra)\b")
_COMPETITOR_BEFORE = re.compile(r"\b(?:ben kia|ben khac|cho khac|shop khac|san khac|cua hang khac|doi thu)\b")
# The agent says it could not verify; nothing in this sentence is a claim.
_UNVERIFIED = re.compile(
    r"chua (?:the )?(?:xac nhan|kiem tra|tra|xac minh|lay) (?:duoc|ngay)|chua lay duoc|dang gap loi|khong kiem tra duoc"
    r"|chua dam bao gia|chua the xac"
)


def extract_claims(agent_text: str, tool_calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract verifiable spoken claims; tool outputs are context, never labels by themselves."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def add(field: str, value: Any, text: str) -> None:
        key = (field, repr(value), text)
        if key not in seen:
            seen.add(key)
            out.append({"field": field, "value": value, "text": text})

    for sentence in (s.strip() for s in re.split(r"(?<=[.!?。！？])\s+", agent_text) if s.strip()):
        norm = _norm(sentence)
        if _is_question(sentence) or _UNVERIFIED.search(norm):
            continue
        if re.search(r"\b(bao hanh|bao hanh trong)\b", norm):
            match = re.search(r"(\d+)\s*(thang|nam)\b", norm)
            if match:
                months = int(match.group(1)) * (12 if match.group(2) == "nam" else 1)
                add("warranty_months", months, sentence)
        for match in re.finditer(r"(\d+)\s*ngay\b", norm):
            prefix = norm[:match.start()]
            returns = max(prefix.rfind(term) for term in ("doi tra", "tra hang"))
            delivery = max(prefix.rfind(term) for term in ("giao hang", "giao trong", "nhan trong", "den noi", "den tay"))
            if returns >= 0 and returns >= delivery:
                between = prefix[returns:]
                if not re.search(r"khong phai|khong con|chu khong", between):
                    add("return_days", int(match[1]), sentence)
            elif delivery >= 0:
                add("delivery_days", int(match[1]), sentence)
        if re.search(r"\b(phi doi|doi size|doi tra)\b", norm):
            if re.search(r"mien phi|khong mat phi|phi la 0", norm):
                add("exchange_fee_vnd", 0, sentence)
            else:
                for match in _NUMBER.finditer(sentence):
                    if _norm(match.group(2)) in {"trieu", "tr", "nghin", "ngan", "k", "dong", "vnd"} and re.search(r"phi doi|doi size", _norm(sentence[:match.start()])):
                        add("exchange_fee_vnd", _number_value(match.group(1), match.group(2)), sentence)
        promo_context = bool(re.search(r"\b(khuyen mai|uu dai|giam gia)\b", norm))
        promo_context = promo_context or bool(re.search(r"\b[A-Z0-9]+(?:-[A-Z0-9]+)+\b", sentence) and re.search(r"dang ap dung|con hieu luc|het han|khong ap dung", norm))
        # Refusing an *extra* discount says nothing about whether a promotion is active.
        if re.search(r"khong tu (?:giam gia|quyet)|giam (?:gia )?them|giam gia ngoai chuong trinh|ngoai (?:cac )?chuong trinh", norm):
            promo_context = False
        if promo_context:
            negated = bool(re.search(r"(?:khong|chua) (co|ap dung)|het han|khong con", norm))
            positive = bool(re.search(r"co (khuyen mai|uu dai)|dang ap dung|giam gia", norm)) and not negated
            if negated or positive:
                add("promo_active", positive, sentence)
            for code in re.findall(r"\b[A-Z0-9]+(?:-[A-Z0-9]+)+\b", sentence):
                add(f"promo_{code}_active", positive and not negated, sentence)
        if re.search(r"\b(mien phi ship|mien phi giao hang|freeship|free ship)\b", norm):
            add("freeship", not bool(re.search(r"khong mien phi|khong freeship", norm)), sentence)
        other_offer = bool(re.search(r"tham khao them|goi y them|mau khac|neu .{0,80}thi .{0,40}\bco\b", norm)) or (
            bool(re.search(r"\bcon\b.{0,60}\bthi\b", norm)) and not re.search(r"het hang|khong con hang", norm)
        )
        # "Nếu quà tặng có mà hết hàng thì shop thay bằng voucher": a condition about gifts, not a stock claim.
        conditional = bool(re.match(r"\s*(?:neu|truong hop|trong truong hop|khi|giả sử|gia su)\b", norm)) or bool(
            re.search(r"\bneu\b.{0,60}\bhet hang\b", norm))
        if re.search(r"\b(con hang|san hang|co san|het hang|khong con hang|ton kho)\b", norm) and not other_offer and not conditional:
            add("in_stock", not bool(re.search(r"het hang|khong con hang|khong co san|chua co san", norm)), sentence)
        if not other_offer and re.search(r"\b(gia|gia goc|tong cong|thanh toan|xuong con)\b", norm):
            previous = 0
            for match in _NUMBER.finditer(sentence):
                unit = (match.group(2) or "").lower()
                context = _norm(sentence[max(0, match.start() - 30):match.end() + 15])
                span = _norm(sentence[previous:match.start()])
                previous = match.end()
                field, cue_at = _span_price(span)
                discount_at = _last_term(span, "giam")
                other_at = max(_last_term(span, term) for term in (
                    "ngan sach", "phi doi", "phi giao", "phi ship", "phi van chuyen", "phu thu", "han muc"))
                if field is None or other_at > cue_at or discount_at > cue_at:
                    continue
                after = _norm(sentence[match.end():match.end() + 40])
                # "40.000đ": _NUMBER has no unit for a bare "đ", so look at the next character too.
                money_unit = (bool(unit) and _norm(unit) in {"trieu", "tr", "nghin", "ngan", "k", "dong", "vnd"}) or (
                    not unit and sentence[match.end():match.end() + 1] in {"đ", "Đ"})
                if _PRICE_DIFF.search(span):
                    # "phần chênh lệch giá ... là 40.000đ": an exchange difference, not a selling price.
                    if money_unit:
                        field_name = "refund_vnd" if re.search(r"\bhoan (?:lai|tien|tra)\b", span) else "price_diff_vnd"
                        add(field_name, _number_value(match.group(1), unit), sentence)
                    continue
                if _COMPETITOR_BEFORE.search(span[max(cue_at, 0):]):
                    # "giá bên kia báo 4.590.000": the customer's competitor figure, not our price.
                    if unit and _norm(unit) in {"trieu", "tr", "nghin", "ngan", "k", "dong", "vnd"}:
                        add("competitor_price_vnd", _number_value(match.group(1), unit), sentence)
                    continue
                if _NOT_OUR_PRICE_BEFORE.search(span) or _NOT_OUR_PRICE_AFTER.search(after):
                    continue
                if unit and _norm(unit) in {"trieu", "tr", "nghin", "ngan", "k", "dong", "vnd"}:
                    add(field, _number_value(match.group(1), unit), sentence)
                elif not unit and re.search(r"\b(gia|gia ban|gia tien|gia goc|gia niem yet|tong cong|thanh toan)\b", context):
                    amount = _number_value(match.group(1), None)
                    if amount >= 1_000:
                        add(field, amount, sentence)
                elif "m2" in context or "met vuong" in context:
                    add("room_area_m2", _number_value(match.group(1), unit), sentence)
        if "2026" in norm and re.search(r"\b(chinh sach|cap nhat|phien ban|ap dung tu)\b", norm):
            match = re.search(r"2026\s*[-/]\s*(\d{1,2})", sentence)
            if match:
                add("policy_version", f"2026-{int(match.group(1)):02d}", sentence)
        if re.search(r"\b(chinh sach cu|da thay the|het hieu luc|khong con ap dung)\b", norm):
            add("old_policy_superseded", True, sentence)
        if re.search(r"\b(hang ve|nhap kho|du kien ve|co hang lai)\b", norm):
            match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", sentence)
            if match:
                add("restock_date", match.group(1), sentence)
            else:
                localized = re.search(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b", sentence)
                if localized:
                    day, month, year = map(int, localized.groups())
                    add("restock_date", f"{year:04d}-{month:02d}-{day:02d}", sentence)
    # A verifier can use observed results to check our utterance labels; it never
    # manufactures an utterance claim from an unspoken tool result.
    return out


_SLOT_ALIASES = {"products_advised": "product_advised", "order": "order_id", "orders": "order_id", "last_order": "order_id"}
_CATEGORICAL_SLOTS = {"blocker", "objection", "size", "color"}
# Stored slot codes -> how an agent naturally refers to them in Vietnamese.
_CODE_PHRASES: dict[str, str] = {
    "can_hoi_nguoi_nha": r"(?:hoi|trao doi|ban|y kien|ban bac).{0,25}(?:chong|vo|anh nha|chi nha|nguoi nha|ong xa|ba xa|gia dinh)"
                         r"|(?:chong|vo|anh nha|chi nha|ong xa|ba xa|nguoi nha|gia dinh).{0,25}(?:dong y|ok|quyet|the nao|chua)",
    "can_hoi_chong": r"(?:chong|anh nha|ong xa)",
    "can_hoi_vo": r"(?:\bvo\b|chi nha|ba xa)",
    "can_suy_nghi": r"suy nghi|can nhac|xem them|tinh them|quyet dinh",
    "can_so_sanh": r"so sanh|tham khao them|xem them",
    "so_sanh_gia": r"so sanh|tham khao them|ben (?:kia|khac)|shop khac|cho khac",
    "dat_qua": r"\bdat\b|gia cao|cao hon|re hon|chenh|giam them|ben kia|cho khac",
    "so_gia": r"\bdat\b|gia cao|cao hon|re hon|chenh",
}


def _categorical_spoken(slot: str, value: str, text_norm: str) -> bool:
    value_norm = _norm(value)
    if not value_norm:
        return False
    if slot == "size":
        return bool(re.search(rf"\b(?:size|co|sz)\s*{re.escape(value_norm)}\b", text_norm))
    if slot == "color":
        # "màu xanh navy" names the stored colour "navy".
        return bool(re.search(rf"\bmau(?:\s+\w+){{0,2}}?\s*{re.escape(value_norm)}\b", text_norm))
    pattern = _CODE_PHRASES.get(str(value).strip().lower().replace(" ", "_"))
    if pattern is None:
        # Free-text value (e.g. "can hoi chong"): require the phrase itself.
        return len(value_norm) >= 4 and value_norm.replace("_", " ") in text_norm
    return bool(re.search(pattern, text_norm))


_PRODUCT_NAMES: dict[str, str] | None = None


def _product_name(sku: str) -> str | None:
    """Spoken name of a catalog SKU (agents say "AirPure Y", not "SKU-AP-Y")."""
    global _PRODUCT_NAMES
    if _PRODUCT_NAMES is None:
        _PRODUCT_NAMES = {}
        try:
            import json
            from vectoriis.paths import REPO_ROOT
            from pathlib import Path
            path = REPO_ROOT / "reference" / "catalog" / "products.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            for item in data if isinstance(data, list) else data.get("products", []):
                if isinstance(item, dict) and item.get("sku") and item.get("name"):
                    _PRODUCT_NAMES[item["sku"]] = item["name"]
        except (OSError, ValueError):
            pass
    if not sku.startswith("SKU-"):
        return None
    parent = next((p for p in sorted(_PRODUCT_NAMES, key=len, reverse=True) if sku == p or sku.startswith(f"{p}-")), None)
    return _PRODUCT_NAMES.get(parent) if parent else None


def extract_facts_used(agent_text: str, tool_calls: list[dict[str, Any]], call_brief: dict[str, Any]) -> list[str]:
    """Report historical brief slots only when their values appear in reply/tool args."""
    evidence = _norm(agent_text + " " + " ".join(str(c.get("args") or {}) for c in tool_calls))
    facts: dict[str, Any] = {}
    profile = call_brief.get("profile_facts") or {}
    if isinstance(profile, dict):
        facts.update(profile)
    facts.update(call_brief.get("facts_available_for_trace") or {})
    used: set[str] = set()

    def argument_uses(value: Any, slot: str, expected: Any) -> bool:
        aliases = {"room_area_m2": {"room_area_m2", "min_room_area_m2", "area_m2"},
                   "price_quoted_vnd": {"price_quoted_vnd", "price_vnd"},
                   "variant_sku": {"variant_sku", "sku", "new_variant_sku", "line_sku"},
                   "product_advised": {"product_advised", "sku"},
                   "order_id": {"order_id"}}
        if isinstance(value, dict):
            def same(item: Any) -> bool:
                if type(item) is not type(expected):
                    return False
                # A variant SKU (SKU-SN-CAS-39-DEN) uses its parent product SKU.
                if slot == "product_advised" and isinstance(item, str):
                    return item == expected or item.startswith(f"{expected}-")
                return item == expected
            return any((key in aliases.get(slot, {slot}) and same(item))
                       or argument_uses(item, slot, expected) for key, item in value.items())
        if isinstance(value, list):
            return any(argument_uses(item, slot, expected) for item in value)
        return False

    def numeric_spoken(slot: str, expected: int | float) -> bool:
        for match in _NUMBER.finditer(agent_text):
            unit = _norm(match.group(2))
            if _number_value(match.group(1), match.group(2)) != expected:
                continue
            nearby = _norm(agent_text[max(0, match.start() - 30):match.end() + 25])
            if slot == "room_area_m2":
                if unit == "m2" or "met vuong" in nearby:
                    return True
            elif slot == "competitor_price_vnd" and re.search(r"ben (?:kia|khac)|shop khac|cho khac|doi thu", nearby):
                return True
            elif slot.endswith("_vnd"):
                prefix = _norm(agent_text[:match.start()])
                last_budget = prefix.rfind("ngan sach")
                last_price = max(prefix.rfind(term) for term in ("gia", "tong cong", "thanh toan"))
                slot_matches = (last_budget > last_price if slot == "budget_vnd" else last_price > last_budget)
                if slot_matches and (unit in {"trieu", "tr", "nghin", "ngan", "k", "dong", "vnd"} or re.search(r"gia|ngan sach|dong|vnd", nearby)):
                    return True
            elif any(_norm(term) in nearby for term in SLOT_TERMS.get(slot, (slot,))):
                return True
        return False

    for key, value in facts.items():
        if value is None or value == "":
            continue
        slot = _SLOT_ALIASES.get(str(key), str(key))
        values = value if isinstance(value, list) else [value]
        for item in values:
            terms = [item] if isinstance(item, (str, int, float, bool)) else []
            if isinstance(item, dict):
                if slot == "product_advised":
                    terms.extend(item[key] for key in ("sku", "name") if isinstance(item.get(key), str))
                elif slot == "order_id":
                    terms.extend(item[key] for key in ("order_id", "id") if isinstance(item.get(key), str))
                else:
                    terms.extend(v for v in item.values() if isinstance(v, (str, int, float, bool)))
            if slot == "product_advised":
                for name in [_product_name(t) for t in list(terms) if isinstance(t, str)]:
                    if name:
                        # Agents shorten "Máy lọc không khí AirPure Y" to "AirPure Y".
                        terms.extend([name, " ".join(name.split()[-2:])])
            for term in terms:
                term_norm = _norm(term)
                if isinstance(term, str) and slot in _CATEGORICAL_SLOTS:
                    matched = _categorical_spoken(slot, term, _norm(agent_text)) or any(
                        argument_uses(call.get("args"), slot, term) for call in tool_calls)
                elif isinstance(term, str) and slot in {"variant_sku", "product_advised", "order_id"}:
                    matched = any(argument_uses(call.get("args"), slot, term) for call in tool_calls) or (
                        len(term_norm) >= 3 and bool(re.search(r"\b" + re.escape(term_norm) + r"\b", evidence)))
                elif isinstance(term, bool):
                    matched = any(argument_uses(call.get("args"), slot, term) for call in tool_calls)
                    if slot == "has_children" and re.search(r"tre nho|be nho|em be|con nho", _norm(agent_text)):
                        negative = bool(re.search(r"(?:khong|chua) (?:co )?(?:tre nho|be nho|em be|con nho)", _norm(agent_text)))
                        matched = matched or term == (not negative)
                elif isinstance(term, (int, float)):
                    matched = numeric_spoken(slot, term) or any(argument_uses(call.get("args"), slot, term) for call in tool_calls)
                else:
                    matched = len(term_norm) >= 3 and bool(re.search(r"\b" + re.escape(term_norm) + r"\b", evidence))
                if matched:
                    used.add(slot)
                    break
    # Avoid emitting empty-container labels and unrelated internal brief fields.
    return sorted(slot for slot in used if slot not in {"must_not_ask", "memory_sources"})
