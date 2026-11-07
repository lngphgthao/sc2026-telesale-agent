from __future__ import annotations

import re
import unicodedata


def _normalized(text: str) -> str:
    text = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return "".join(char for char in text if unicodedata.category(char) != "Mn")


def missing_customer_order_details(
    call: dict,
    turns: list[str],
    visible_products: list[dict] | None = None,
) -> list[str]:
    """Trả về chi tiết đặt hàng còn thiếu trong transcript chỉ gồm lời khách."""
    if call.get("expected_outcome") != "chot_don":
        return []
    facts = call.get("facts_established", call.get("facts_to_establish", {}))
    text = _normalized(" ".join(turns))
    tokens = set(re.findall(r"[a-z0-9]+", text))
    missing = []

    product_names = [
        product.get("name")
        for product in visible_products or []
        if isinstance(product, dict) and isinstance(product.get("name"), str)
    ]
    if not product_names or not any(_normalized(name) in text for name in product_names):
        missing.append("product")

    order_cues = (
        "mua", "lay", "dat", "chot", "len don", "dong y", "tien hanh",
    )
    has_positive_order_intent = False
    for turn in turns:
        normalized_turn = _normalized(turn)
        turn_tokens = set(re.findall(r"[a-z0-9]+", normalized_turn))
        has_order_cue = any(
            cue in normalized_turn if " " in cue else cue in turn_tokens
            for cue in order_cues
        )
        negated_order_cue = re.search(
            r"\b(?:khong|chua|chang)\s+(?:muon\s+)?(?:mua|lay|dat|chot|len don|dong y|tien hanh)\b",
            normalized_turn,
        )
        if has_order_cue and not negated_order_cue:
            has_positive_order_intent = True
            break
    if not has_positive_order_intent:
        missing.append("order_intent")

    payment_terms = {
        "COD": (
            "cod", "thanh toan khi nhan", "tra tien khi nhan",
            "nhan hang tra tien", "thu tien khi giao", "thu tien khi nhan",
        ),
        "bank": ("chuyen khoan", "ngan hang", "bank"),
        "momo": ("momo", "mo mo"),
        "zalopay": ("zalopay", "zalo pay"),
    }
    payment = facts.get("payment")
    expected_payment_terms = payment_terms.get(
        payment, (_normalized(str(payment)),) if payment else ()
    )
    if not payment or not any(
        term in (text if " " in term else tokens)
        for term in expected_payment_terms
    ):
        missing.append("payment")

    number_words = {
        1: ("1", "mot"), 2: ("2", "hai"), 3: ("3", "ba"),
        4: ("4", "bon", "tu"), 5: ("5", "nam"), 6: ("6", "sau"),
        7: ("7", "bay"), 8: ("8", "tam"), 9: ("9", "chin"),
        10: ("10", "muoi"),
    }
    quantity = facts.get("quantity")
    quantity_terms = number_words.get(quantity, (str(quantity),)) if isinstance(quantity, int) else ()
    has_quantity = any(term in tokens for term in quantity_terms)
    if quantity == 1 and not has_quantity:
        has_order_intent = bool(tokens.intersection({"lay", "mua", "dat", "chot", "nhan"}))
        has_single_item = bool(
            tokens.intersection({"doi", "chiec", "cai", "bo", "mon"})
            or "san pham" in text
        )
        has_quantity = has_order_intent and has_single_item
    if not has_quantity:
        missing.append("quantity")

    size = facts.get("requested_variant_size")
    if size is not None and _normalized(str(size)) not in tokens:
        missing.append("variant_size")
    color = facts.get("requested_variant_color")
    if color and not _contains_phrase(text, _normalized(color)):
        missing.append("variant_color")

    address = facts.get("customer_address_to_confirm") if facts.get("address_confirmed") else None
    if address and address not in " ".join(turns):
        missing.append("delivery_address")
    return missing


def _contains_phrase(text: str, phrase: str) -> bool:
    """Kiểm tra cụm từ theo ranh giới từ để tránh khớp màu nằm trong từ khác."""
    words = re.findall(r"[a-z0-9]+", phrase)
    if not words:
        return False
    pattern = r"(?<![a-z0-9])" + r"\s+".join(map(re.escape, words)) + r"(?![a-z0-9])"
    return re.search(pattern, text) is not None
