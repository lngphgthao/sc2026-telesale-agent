"""Extract BTC-style entities from ASR turns without consulting ground truth."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from datetime import date
from .catalog import get_products
from .entity_primitives import extract_entities, MONEY_RE, money_values
from .build_turns import _parse_vi_number, number_to_words


_WORD = r"(?:không|linh|lẻ|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|mười|mươi|trăm|nghìn|ngàn|triệu)"
_NUMBER = rf"(?:\d+|{_WORD})(?:\s+(?:\d+|{_WORD})){{0,12}}"
_SPOKEN_MONEY = re.compile(rf"\b{_NUMBER}\b", re.I)
_NUMBER_WORDS = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")
_ROLES = (
    ("saving_vnd", re.compile(r"tiết kiệm|saving|giảm được", re.I)),
    ("min_free_ship_vnd", re.compile(r"đơn\s+từ|miễn\s+phí\s+vận\s+chuyển", re.I)),
    ("bulky_fee_vnd", re.compile(r"phụ\s+thu|hàng\s+cồng\s+kềnh", re.I)),
    ("competitor_price_vnd", re.compile(r"bên\s+kia|bên\s+khác|chỗ\s+khác|cửa\s+hàng\s+khác|shop\s+khác|đối\s+thủ", re.I)),
    ("budget_vnd", re.compile(r"ngân\s+sách|tài\s+chính|(?:tầm|tâm|cầm)\s+giá|\btầm\b|hạn\s+mức", re.I)),
    ("list_price", re.compile(r"giá\s+(?:niêm\s+yết|gốc)", re.I)),
    ("price_vnd", re.compile(r"giá\s+(?:ưu\s+đãi|khuyến\s+mãi|bán|hiện\s+tại|chính\s+hãng|chỉ\s+còn)|(?<!tầm )(?<!tâm )(?<!cầm )giá|tổng(?:\s+số\s+tiền)?", re.I)),
)


def _number(phrase: str) -> int | None:
    phrase = phrase.lower().strip()
    if phrase.isdigit():
        return int(phrase)
    tokens = [(_NUMBER_WORDS[int(t)] if t.isdigit() and len(t) == 1 else t) for t in phrase.split()]
    tokens = [word for token in tokens for word in
              (number_to_words(int(token)).split() if token.isdigit() else [token])]
    if "triệu" in tokens and tokens[-1] in _NUMBER_WORDS[1:] and "nghìn" not in tokens and "ngàn" not in tokens:
        head = _parse_vi_number(" ".join(tokens[:-1]))
        if head and head % 1_000_000 == 0:
            return head + _NUMBER_WORDS.index(tokens[-1]) * 100_000
    return _parse_vi_number(" ".join(tokens))


def _money_mentions(text: str) -> list[tuple[int, int, int]]:
    mentions = []
    for match in _SPOKEN_MONEY.finditer(text):
        phrase = match.group()
        if not re.search(r"\b(?:triệu|nghìn|ngàn)\b", phrase, re.I):
            continue
        value = _number(phrase)
        if value is not None:
            mentions.append((match.start(), match.end(), value))
    for match in MONEY_RE.finditer(text):
        if any(start <= match.start() < end for start, end, _ in mentions):
            continue
        values = money_values(match.group())
        if len(values) == 1:
            mentions.append((match.start(), match.end(), values.pop()))
    return sorted(mentions)


def _money_role(text: str, start: int) -> tuple[str, int]:
    prefix = text[max(0, start - 75):start]
    if re.search(r"(?:mã\s+đơn|ô\s+đê|\bod\b)\s*$", prefix, re.I):
        return "order_id", 0
    cues = [(match.end(), role) for role, pattern in _ROLES for match in pattern.finditer(prefix)]
    if not cues:
        return "unclassified_money", 0
    role = max(cues)[1]
    if role == "price_vnd":
        # In "bên kia giá ...", the generic word "giá" does not turn a
        # competitor quote into our selling price. Stop at a prior amount or
        # an explicit change of subject so old context cannot leak forward.
        contextual = []
        for candidate, pattern in _ROLES:
            if candidate in {"price_vnd", "list_price"}:
                continue
            for match in pattern.finditer(prefix):
                tail = prefix[match.end():]
                if len(tail) <= 40 and not re.search(
                        r"\d|\b(?:triệu|nghìn|ngàn|đồng|vnd|nhưng|còn|bên em|shop)\b",
                        tail, re.I):
                    contextual.append((match.end(), candidate))
        if contextual:
            role = max(contextual)[1]
    return ("price_vnd", 1) if role == "list_price" else (role, 3 if role == "price_vnd" else 2)


def _catalog_skus(text: str, products: tuple[dict[str, str], ...]) -> list[str]:
    from .corrections.engine import normalize_catalog_models
    text = normalize_catalog_models(text, products)
    # Gift conditions do not identify the main item being discussed.
    text = re.split(r"\b(?:tặng|quà tặng)\b", text, maxsplit=1, flags=re.I)[0]
    plain = unicodedata.normalize("NFD", text.lower())
    plain = "".join(c for c in plain if unicodedata.category(c) != "Mn")
    plain = re.sub(r"[^\w\s]", " ", plain)
    aliases = {
        "SKU-AP-X": r"air\s*pure\s*x|e\s*pia\s*x|\bep\s*x\b",
        "SKU-AP-Y": r"air\s*pure\s*y|e\s*pia\s*y|ai\s*pi\s*y|aipi\s*(?:ghi|y)|aibi|\bepi\b",
        "SKU-AP-MINI": r"\bairpure\s+mini\b",
        "SKU-AP-PRO": r"\bairpure\s+pro\b",
        "SKU-WF-RO9": r"karofi\s*(?:9|chin)|(?:ka\s*ro\s*phi|kazo\s*phi|carophy)\s*(?:9|chin|chinh)",
        "SKU-WF-RO10": r"\bkangaroo\s+(?:ro\s+)?10\s+loi\b",
        "SKU-FAN-DC1": r"\bpanasonic\s+f\s*409\b",
        "SKU-FAN-SEN": r"\bsenko\s+ts\s*16\b",
        "SKU-FAN-TWR": r"\bxiaomi\s+tower\s+fan\b",
        "SKU-SS-AX40": r"\bsamsung\s+ax\s*40\b",
        "SKU-AF-4L": r"\block\s*lock\s+4\s*l\b",
        "SKU-AF-6L": r"\bphilips\s+6\s*2\s*l\b",
        "SKU-AF-XM": r"\bxiaomi\s+4\s*5\s*l\b",
        "SKU-MB-PUMP1": r"\bspectra\s+s\s*1\b",
        "SKU-MB-PUMP2": r"\bmedela\s+swing\s+maxi\b",
        "SKU-MB-STR1": r"\bjoie\s+pact\b",
        "SKU-MB-STR2": r"\bcombi\s+sugocal\b",
        "SKU-MB-STER": r"\bmoaz\s+bebe\b",
        "SKU-MB-BOT": r"\bpigeon\s+ppsu\s+240\s*ml\b",
        "SKU-MB-CAR": r"\b(?:ghe\s+ngoi\s+o\s+to\s+(?:cho\s+be\s+)?)chicco\b",
        "SKU-MB-BAG": r"\bsunmum\s+50\s+tui\b",
        "SKU-SN-RUN1": r"run\s*lite\s*1",
        "SKU-SN-RUN2": r"run\s*lite\s*2\s*pro",
        "SKU-SN-TRK": r"hike\s*pro",
        "SKU-JK-WND": r"wind\s*break",
        "SKU-JK-DWN": r"warmly",
        "SKU-SN-SOCK": r"tat\s*the\s*thao.*?3\s*doi",
    }
    found = []
    for product in products:
        sku = product["sku"]
        if "NGỪNG BÁN" in product["name"]:
            continue
        name = unicodedata.normalize("NFD", product["name"].lower())
        name = re.sub(r"\s+", " ", "".join(c for c in name if unicodedata.category(c) != "Mn"))
        if name in plain or (sku in aliases and re.search(aliases[sku], plain)):
            found.append(sku)
    return found


def extract_turn_entities(text: str, raw_text: str | None = None, call_date: str | None = None,
                          *, products: tuple[dict[str, str], ...] | None = None) -> tuple[dict, dict]:
    """Return public entities and price evidence for conversation aggregation."""
    entities = extract_entities(text)
    entities.pop("price_vnd", None)
    entities.pop("phone", None)
    raw_phone = extract_entities(raw_text or text).get("phone")
    if raw_phone:
        entities["phone"] = raw_phone
    evidence = {}
    for start, _, value in _money_mentions(text):
        role, score = _money_role(text, start)
        if role in {"order_id", "unclassified_money"}:
            continue
        if role not in evidence or score > evidence[role][1]:
            evidence[role] = (value, score)
    for role, (value, _) in evidence.items():
        entities[role] = value

    skus = _catalog_skus(text, products if products is not None else get_products())
    if len(skus) == 1:
        entities["sku"] = skus[0]
    if re.search(r"\bthanh\s+toán\s+(?:bằng\s+)?(?:khi\s+nhận\s+hàng|cod|cê\s+ô\s+đê)\b", text, re.I):
        entities["payment"] = "COD"
    if re.search(r"\b(?:cần|để|phải)\s+(?:(?:chị|anh|cô|chú|bác|em|tôi|mình)\s+)?hỏi\s+(?:chồng|vợ|ông\s+xã|bà\s+xã|người\s+nhà)\b", text, re.I):
        person = re.search(r"\bhỏi\s+(chồng|vợ|ông\s+xã|bà\s+xã|người\s+nhà)\b", text, re.I)
        target = re.sub(r"\s+", " ", person.group(1).lower()) if person else "người nhà"
        entities["blocker"] = ("can hoi chong" if target in {"chồng", "ông xã"} else
                               "can hoi vo" if target in {"vợ", "bà xã"} else "can hoi nguoi nha")
    elif re.search(r"\b(?:bên\s+kia|bên\s+khác|so\s+sánh\s+giá)\b", text, re.I):
        entities["blocker"] = "so sanh gia"
    if re.search(r"\b(?:nhà\s+(?:mình|chị|anh)\s+)?có\s+bé\b(?![^,.]{0,20}\bkhông\b)", text, re.I):
        entities["has_children"] = True
    if re.search(r"\bkhông\s+có\s+bé\b", text, re.I):
        entities["has_children"] = False
    if re.search(r"\b(?:hết\s+hàng|không\s+còn\s+hàng)\b", text, re.I):
        entities["in_stock"] = False
    elif re.search(r"\b(?:còn\s+hàng|còn\s+hằng|có\s+sẵn\s+hàng)\b(?![^,.]{0,10}\bkhông\b)", text, re.I):
        entities["in_stock"] = True

    for key, pattern in (
        ("room_area_m2", rf"\b(?:phòng|diện\s+tích|khoảng)[^,.]{{0,40}}?({_NUMBER})\s*(?:m2|mét(?:\s+vuông)?)\b"),
        ("warranty_months", rf"\bbảo\s+hành\s+({_NUMBER})\s+tháng\b"),
        ("return_days", rf"\bđổi\s+trả\s+(?:trong\s+)?({_NUMBER})\s+ngày\b"),
        ("delivery_days", rf"\b(?:giao|vận\s+chuyển)(?:(?!đổi\s+trả)[^,.]){{0,65}}?({_NUMBER})\s+ngày\b"),
    ):
        matches = list(re.finditer(pattern, text, re.I))
        if matches:
            value = _number(matches[-1].group(1))
            if value is not None:
                entities[key] = value
    new_size = re.search(rf"\bđổi\s+lên\s+(?:size\s+)?({_NUMBER})\b", text, re.I)
    if new_size:
        value = _number(new_size.group(1))
        if value and 20 <= value <= 60:
            entities["size_new"] = value
    if re.search(r"\bmàu\s+đen\b", text, re.I):
        entities["color"] = "den"
    if re.search(r"\bđổi\s+size\b.*?\bmiễn\s+phí\b", text, re.I):
        entities["exchange_fee_vnd"] = 0

    # Direct evidence from spoken attributes, without filling catalog values.
    for key, cue in {
        "warranty_months": r"warranty months", "return_days": r"return days",
        "room_area_m2": r"room area mét vuông", "volume_ml": r"volume ml",
        "stages": r"stages", "max_weight_kg": r"max weight ki lô gam",
        "saving_vnd": r"saving đồng",
    }.items():
        match = re.search(rf"\b(?:{cue})\b.+?\blà\s+({_NUMBER})", text, re.I)
        if match:
            value = _number(match.group(1))
            if value is not None:
                entities[key] = value
    for color, value in {"đen":"den","den":"den","trắng":"trang","trang":"trang","xám":"xam","xam":"xam","be":"be","xanh":"xanh","đỏ":"do"}.items():
        if re.search(rf"\bmàu\s+{color}\b", text, re.I):
            entities["color"] = value
    for match in re.finditer(rf"\bsize\s+(XL|XXL|XS|L|M|S|{_NUMBER})\b", text, re.I):
        token = match.group(1).strip()
        value = token.upper() if re.fullmatch(r"[a-z]+", token, re.I) and token.upper() in {"XL","XXL","XS","L","M","S"} else _number(token)
        if value is None:
            continue
        prefix = text[max(0,match.start()-45):match.start()]
        entities["size"] = str(value)
        if re.search(r"đổi\s+(?:lên|sang)", prefix, re.I):
            entities["size_new"] = value
        else:
            if re.search(r"(?:cũ|đã mua|đã nhận|mới nhận|đang mang|đang đi)",prefix,re.I):
                entities["size_old"] = value
    alpha = re.search(r"\bsize\s+(e lờ|ích lờ|mờ|ét|lờ)\b", text, re.I)
    if alpha:
        value = {"e lờ":"L","lờ":"L","ích lờ":"XL","mờ":"M","ét":"S"}[alpha.group(1).lower()]
        entities["size"] = value
        if re.search(r"đổi\s+(?:lên|sang)", text[:alpha.start()], re.I):
            entities["size_new"] = value
    address = re.search(r"(?:địa chỉ(?:\s+(?:là|anh ở|chị ở))?|giao (?:tới|về))\s+(.+?)(?=\s+(?:nhé|nha|mẫu|thanh toán|tổng)\b|[,.?!]|$)", text, re.I)
    if address and re.search(r"\b(?:số|đường|phố|ngõ|quận)\b", address.group(1), re.I):
        value = re.split(r"\s+(?:(?:một|hai|ba|\d+)\s+(?:máy|chiếc|sản phẩm)|giá|thanh toán)\b", address.group(1), maxsplit=1, flags=re.I)[0]
        value = re.sub(r"\s+(?:ạ|nhé|nha)\s*$", "", value, flags=re.I).strip()
        value = re.sub(rf"\bsố\s+({_NUMBER})\b", lambda m: "số " + str(_number(m.group(1))) if _number(m.group(1)) is not None else m.group(), value, flags=re.I)
        value = re.sub(rf"\b({_NUMBER})\s+(?=đường|phố|ngõ|quận)", lambda m: str(_number(m.group(1)))+" " if _number(m.group(1)) is not None else m.group(), value, flags=re.I)
        value = re.sub(r"\b(đường|phố)\s+(.+)", lambda m: m.group(1).lower()+" "+m.group(2).title(), value, flags=re.I)
        entities["address"] = value
    if re.search(r"\b(?:cả nhà|gia đình)\b",text,re.I) and not text.rstrip().endswith("?"):
        entities["use_case"] = "gia_dinh"
    if re.search(r"\b(?:không có (?:trẻ|bé)|chỉ (?:có )?người lớn)\b",text,re.I):
        entities["has_children"] = False
    elif re.search(r"\b(?:nhà có|có con|có trẻ|có bé)\b",text,re.I) and not re.search(r"\bkhông\b",text,re.I):
        entities["has_children"] = True

    # Explicit field answers are extracted from the utterance, not a catalog row.
    for key in ("material", "features"):
        match = re.search(rf"\b{key}\b.+?\blà\s+(.+?)(?:[.!?]|$)", text, re.I)
        if match:
            entities[key] = match.group(1).strip()
    successor = re.search(r"\bsuccessor\s+sku\b.+?\blà\s+(SKU(?:[-\s][A-Z0-9]+)+)", text, re.I)
    if successor:
        entities["successor_sku"] = re.sub(r"\s+", "-", successor.group(1).upper())
    gift = re.search(r"\btặng\s+kèm\s+(.+?)(?=[.!?]|\s+mẫu này\b|$)",text,re.I)
    if gift:
        value = gift.group(1).strip()
        value = re.sub(rf"\b({_NUMBER})\b", lambda m: str(_number(m.group(1))) if _number(m.group(1)) is not None else m.group(), value, flags=re.I)
        entities["gift"] = value[:1].upper()+value[1:]
    promo = re.search(r"\b(?:mã khuyến mãi|mã ưu đãi|ưu đãi|khuyến mãi)\s+([A-Z]+-[A-Z0-9]+)\b",text,re.I)
    if promo:
        entities["promo_code"] = promo.group(1).upper()

    order = re.search(rf"\b(?:mã\s+đơn|đơn)(?:\s+(?:của|anh|chị|là|em)){{0,4}}\s+(?:ô\s+đê|od)\s+({_NUMBER})\b", text, re.I)
    if order:
        value = _number(order.group(1))
        if value is not None and value >= 1000:
            entities["order_id"] = f"OD{value}"
    expiry = re.search(rf"\b(?:đến\s+hết|hết\s+hạn)\s+ngày\s+({_NUMBER})\s+tháng\s+({_NUMBER})\b", text, re.I)
    if expiry:
        month_words = re.split(r"\s+năm\s+", expiry.group(2), maxsplit=1, flags=re.I)
        day, month = _number(expiry.group(1)), _number(month_words[0])
        explicit_year = _number(month_words[1]) if len(month_words) == 2 else None
        year = explicit_year or (date.fromisoformat(call_date).year if call_date else None)
        if day and month:
            try:
                if year:
                    entities["promo_expiry"] = date(year, month, day).isoformat()
                else:
                    date(2000, month, day)  # Validate day/month without inventing a year.
                    entities["promo_expiry_partial"] = f"--{month:02d}-{day:02d}"
            except ValueError:
                pass
    for key in ("material", "features", "gift"):
        if key in entities:
            for pattern, replacement in ((r"\beva\b", "EVA"), (r"\bhepa\b", "HEPA"),
                                         (r"\bh13\b", "H13"), (r"\buv\b", "UV"),
                                         (r"\bairpure\b", "AirPure")):
                entities[key] = re.sub(pattern, replacement, entities[key], flags=re.I)
    return entities, evidence


def attach_entities(dialogue: dict, call_date: str | None = None, *,
                    products: tuple[dict[str, str], ...] | None = None) -> None:
    """Populate turns and pick one supported dialogue value per BTC entity key."""
    products = products if products is not None else get_products()
    mentions = {}
    for turn in dialogue["turns"]:
        turn["entities"], evidence = extract_turn_entities(
            turn["text"], turn.get("raw_text"), call_date, products=products
        )
        for role, (value, score) in evidence.items():
            mentions.setdefault(role, []).append((value, score))
    result = {}
    for turn in dialogue["turns"]:
        for key, value in turn["entities"].items():
            if key not in mentions:
                result[key] = value
    for role, values in mentions.items():
        scores = Counter()
        for value, score in values:
            scores[value] += score + 1
        result[role] = max(scores, key=lambda value: scores[value])
    for key in ("phone", "order_id"):
        values = {turn["entities"][key] for turn in dialogue["turns"] if key in turn["entities"]}
        if len(values) > 1:
            result.pop(key, None)
    dialogue["entities"] = result
    from .context_entities import enrich_contextual_entities

    enriched = enrich_contextual_entities(dialogue, products, call_date)
    dialogue["turns"] = enriched["turns"]
    dialogue["entities"] = enriched["entities"]
    dialogue["entity_relation_evidence"] = enriched["entity_relation_evidence"]
    dialogue["entity_field_evidence"] = enriched["entity_field_evidence"]
    if "entity_warnings" in enriched:
        dialogue["entity_warnings"] = enriched["entity_warnings"]
