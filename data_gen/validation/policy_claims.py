"""Kiểm tra claim định lượng theo thuộc tính, SKU và context đã chọn."""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime

from ..config import BTC_DIR


def _fold(text: str) -> str:
    """Chuẩn hóa dấu để cùng rule nhận văn bản có dấu hoặc không dấu."""
    return "".join(char for char in unicodedata.normalize(
        "NFD", text.casefold().replace("đ", "d")
    ) if unicodedata.category(char) != "Mn")


def _targets(clause: str, products: list[dict]) -> list[dict]:
    """Gắn claim vào SKU được nhắc; chỉ suy đơn trị khi có đúng một sản phẩm."""
    matches = []
    for product in products:
        name = _fold(str(product.get("name") or ""))
        short_name = re.sub(
            r"^(?:may loc khong khi|may loc nuoc|giay chay bo|giay sneaker|"
            r"may hut sua|xe day|noi chien khong dau|ao khoac)\s+", "", name,
        )
        aliases = {name, short_name, _fold(str(product.get("sku") or ""))} - {""}
        for alias in aliases:
            for match in re.finditer(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", clause):
                matches.append((match.start(), match.end(), product))
    selected = {}
    for start, end, product in matches:
        if not any(a <= start and b >= end and b - a > end - start
                   for a, b, _ in matches):
            selected[product["sku"]] = product
    return list(selected.values()) or (products if len(products) == 1 else [])


def _range(value: object) -> tuple[int, int] | None:
    """Chuyển khoảng thời gian có nguồn về hai đầu mút để đối chiếu."""
    match = re.search(r"(\d+)(?:\s*[-–]\s*(\d+))?", str(value))
    return (int(match[1]), int(match[2] or match[1])) if match else None


def _spoken_durations(text: str) -> str:
    """Nhận số ngày/tháng viết bằng chữ, tránh phụ thuộc cách LLM viết số."""
    units = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "tu": 4,
             "nam": 5, "lam": 5, "sau": 6, "bay": 7, "tam": 8, "chin": 9}
    digit = "|".join(units)

    def tens(match: re.Match[str]) -> str:
        words = match[0].split()
        index = words.index("muoi")
        value = 10 if index == 0 else units[words[0]] * 10
        if words[-1] != "muoi":
            value += units[words[-1]]
        return str(value)

    text = re.sub(rf"\b(?:(?:{digit})\s+)?muoi(?:\s+(?:{digit}))?\b", tens, text)
    return re.sub(
        r"\b(mot|hai|ba|bon|nam|lam|sau|bay|tam|chin)\b(?=\s*(?:ngay|thang|den|[-–]))",
        lambda match: str(units[match[1]]), text,
    )


def validate_policy_claims(turns: list[dict], truth: dict) -> list[str]:
    """Bắt claim sai có thể xác định bằng code; ngữ nghĩa còn lại cần reviewer."""
    from .auto_check import money_values

    errors = []
    products = truth.get("products", [])
    agent_text = " ".join(t.get("text", "") for t in turns if t.get("speaker") == "agent")
    folded = _fold(agent_text)
    promos = json.loads((BTC_DIR / "catalog/promotions.json").read_text(encoding="utf-8"))["promotions"]
    on = truth.get("policy_context", {}).get("call_date")
    for promo in promos:
        if on and promo["start"] > on and re.search(
            r"(?<!\w)" + re.escape(_fold(promo["promo_code"])) + r"(?!\w)", folded
        ):
            errors.append("future_promotion_disclosure")

    for original_clause in re.split(r"[\n;]+|(?<=[!?])\s+|(?<!\d)[.,](?!\d)", agent_text):
        clause = _spoken_durations(_fold(original_clause))
        if not clause or clause.rstrip().endswith("?"):
            continue
        if re.search(r"\b(khong phai|khong ap dung|khong con|truoc day|truoc kia|ban cu)\b", clause):
            continue
        completed = {
            "order.create": r"\bda (?:tao don|len don|dat don)\b",
            "schedule.callback": r"\bda (?:dat lich|hen goi)\b",
            "refund.completed": r"\bda hoan tien\b",
            "privacy.deleted": r"\bda xoa du lieu\b",
            "handoff.transfer": r"\bda chuyen may\b",
        }
        for action, pattern in completed.items():
            evidence = [item.get("result", {}) for item in truth.get("execution_evidence", [])
                        if item.get("name") == action]
            proven = any(isinstance(result, dict) and not result.get("error") and (
                action == "order.create" and bool(result.get("order_id"))
                or action == "schedule.callback" and bool(result.get("callback_at"))
                or action in {"refund.completed", "privacy.deleted", "handoff.transfer"}
                and result.get("status") == "completed"
            ) for result in evidence)
            if re.search(pattern, clause) and not proven:
                errors.append("unproven_tool_completion")
        targets = _targets(clause, products)
        context_truth = truth
        if re.search(r"don (?:hang )?moi|giao dich moi", clause):
            transaction = truth.get("transaction_policy", {})
            context_truth = {**truth, **transaction.get("policy_facts", {})}
            if transaction:
                context_truth["policy_context"] = transaction["policy_context"]
        for promo in promos:
            code = promo["promo_code"]
            if not re.search(r"(?<!\w)" + re.escape(_fold(code)) + r"(?!\w)", clause):
                continue
            selected = targets or products
            if selected and any(code not in {
                value.get("promo_code") if isinstance(value, dict) else value
                for value in item.get("applied_promos", [])
            } for item in selected):
                errors.append("policy_claim_mismatch:promotion")
        for match in re.finditer(r"(\d+)(?:\s*(?:[-–]|den)\s*(\d+))?\s*(ngay|thang)\b", clause):
            before = clause[:match.start()]
            subjects = [(m.start(), field) for field, pattern in (
                ("return_days", r"doi\s*(?:/|hoac|va)?\s*tra|doi hang|tra hang"),
                ("manufacturer_exchange_days", r"doi moi"),
                ("refund_days", r"hoan tien"), ("warranty_months", r"bao hanh"),
            ) for m in re.finditer(pattern, before)]
            if not subjects:
                continue
            field = max(subjects)[1]
            if (context_truth.get("policy_context", {}).get("verified") is False
                    and not re.search(r"\bneu\b|theo (?:ngay|thong tin)|doi voi (?:cac )?don", clause)):
                errors.append("unverified_order_policy_claim")
            if (field == "warranty_months") != (match[3] == "thang"):
                errors.append(f"policy_claim_unit:{field}")
                continue
            expected = [p.get(field) for p in targets] if field == "warranty_months" and products else [context_truth.get(field)]
            if field == "warranty_months" and products and not targets:
                expected = [p.get(field) for p in products]
                if len(set(expected)) != 1:
                    errors.append("ambiguous_product_claim:warranty_months")
                    continue
            actual = (int(match[1]), int(match[2] or match[1]))
            if not expected or any(_range(value) != actual for value in expected):
                errors.append(f"policy_claim_mismatch:{field}")

        amounts = money_values(original_clause)
        if amounts and re.search(r"\bgia\b", clause) and "gia tri" not in clause:
            if re.search(r"tong gia|tong tien|thanh tien|ca don", clause):
                total = truth.get("order_quote", {}).get("total_vnd")
                if total is None or amounts != {total}:
                    errors.append("policy_claim_mismatch:order_total_vnd")
            elif products:
                selected = targets or products
                field = "list_price_vnd" if "niem yet" in clause else "price_vnd"
                values = {p.get(field) for p in selected}
                if field == "price_vnd":
                    values.update(value for p in selected for value in p.get("unit_prices_vnd", []))
                if not targets and len(values) > 1:
                    errors.append("ambiguous_product_claim:price_vnd")
                elif len(amounts) == 1 and not amounts <= values:
                    errors.append("policy_claim_mismatch:price_vnd")
        if amounts and re.search(r"phi doi|phi hoan", clause):
            field = "exchange_fee_vnd"
            if "lan dau" in clause:
                field = "first_exchange_fee_vnd"
            elif re.search(r"lan (?:thu )?(?:hai|2)|tu lan", clause):
                field = "repeat_exchange_fee_vnd"
            expected_fee = truth.get(field)
            if expected_fee is not None and amounts != {expected_fee}:
                errors.append(f"policy_claim_mismatch:{field}")
        stock = None
        if re.search(r"het hang|khong con hang", clause):
            stock = False
        elif "con hang" in clause:
            stock = True
        if stock is not None:
            expected_stock = [p.get("in_stock") for p in targets] if products else [truth.get("in_stock")]
            if products and not targets:
                expected_stock = [p.get("in_stock") for p in products]
            if not expected_stock or any(value is not stock for value in expected_stock):
                errors.append("policy_claim_mismatch:in_stock")
        count = re.search(r"(?:chi )?con (\d+)\s*(?:may|doi|chiec|san pham)\b", clause)
        if count and products:
            expected_counts = [p.get("stock_qty") for p in targets or products]
            if any(value != int(count[1]) for value in expected_counts):
                errors.append("policy_claim_mismatch:stock_qty")
        if re.search(r"goi lai|hen goi", clause):
            dates = re.findall(r"(?<!\d)(\d{1,2})/(\d{1,2})(?:/(\d{4}))?(?!\d)", clause)
            iso_dates = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", clause)
            times = re.findall(r"\b\d{1,2}:\d{2}\b", clause)
            if dates or iso_dates or times:
                callback = truth.get("callback_at")
                if not callback:
                    errors.append("unsupported_policy_claim:callback_at")
                else:
                    scheduled = datetime.fromisoformat(callback)
                    if (any((int(d), int(m), int(y or scheduled.year)) != (
                        scheduled.day, scheduled.month, scheduled.year
                    ) for d, m, y in dates)
                            or any(value != scheduled.date().isoformat() for value in iso_dates)
                            or any(tuple(map(int, value.split(":"))) != (
                                scheduled.hour, scheduled.minute
                            ) for value in times)):
                        errors.append("policy_claim_mismatch:callback_at")
    return sorted(set(errors))
