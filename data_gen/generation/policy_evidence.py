"""Chọn policy và giới hạn dữ liệu được phép dùng trong pipeline text."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import TypedDict

from ..config import BTC_DIR, DATA_GEN_DIR

POLICY_CATALOG = DATA_GEN_DIR / "policy_catalog.json"


class Discrepancy(TypedDict):
    code: str
    severity: str
    sources: list[str]
    message: str
    next_action: str


def discrepancy(code: str, message: str, sources: list[str], *,
                blocking: bool = False) -> Discrepancy:
    """Ghi mâu thuẫn có nguồn và bước xử lý, không đưa dữ liệu bí mật vào lỗi."""
    return {
        "code": code, "severity": "blocking" if blocking else "warning",
        "sources": sources, "message": message,
        "next_action": (
            "Sửa brief hoặc bổ sung căn cứ trước khi duyệt."
            if blocking else "Reviewer đối chiếu nguồn và ghi bằng chứng lựa chọn mock."
        ),
    }


def read_policy_chunks(chunk_ids: list[str], root: Path = BTC_DIR) -> list[dict]:
    """Đọc đúng ranh giới mục và metadata đã được review, giữ nguyên mã BTC."""
    metadata = json.loads(POLICY_CATALOG.read_text(encoding="utf-8"))["policies"]
    unknown = set(chunk_ids) - metadata.keys()
    if unknown:
        raise ValueError(f"Policy chưa có metadata: {sorted(unknown)}")
    result = []
    for relative in sorted({metadata[key]["source"] for key in chunk_ids}):
        text = (root / relative).read_text(encoding="utf-8")
        matches = list(re.finditer(r"^## \[([A-Z0-9-]+)\].*$", text, re.M))
        for index, match in enumerate(matches):
            code = match[1]
            if code not in chunk_ids:
                continue
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            meta = metadata[code]
            result.append({
                "chunk_id": code, "file": relative,
                "type": "internal" if meta["audience"] in {"restricted", "agent"}
                else "old" if code.startswith("DT-OLD-") else "current",
                "text": text[match.end():end].strip(),
                "source": f"policy:{Path(relative).name}#{code}",
                **{key: value for key, value in meta.items() if key != "source"},
            })
    missing = set(chunk_ids) - {item["chunk_id"] for item in result}
    if missing:
        raise ValueError(f"Thiếu mục policy trong nguồn BTC: {sorted(missing)}")
    return result


def public_projection(value: object, on: str | None = None,
                      root: Path = BTC_DIR, *, preserve_fictional_pii: bool = False) -> object:
    """Loại dữ liệu hạn chế trước persistence, CLI, card và prompt."""
    future_codes = []
    if on:
        promos = json.loads((root / "catalog/promotions.json").read_text(encoding="utf-8"))
        future_codes = [p["promo_code"] for p in promos["promotions"] if p["start"] > on]

    def project(item: object) -> object:
        if isinstance(item, dict):
            if item.get("status", item.get("time_status")) == "not_started":
                return None
            return {
                key: project(child) for key, child in item.items()
                if not key.startswith("_") and key not in {
                    "supplier", "supplier_id", "internal_policy_ids",
                    "customer_phone", "identities",
                }
                and not (isinstance(child, dict) and child.get(
                    "status", child.get("time_status")
                ) == "not_started")
            }
        if isinstance(item, list):
            return [clean for child in item if (clean := project(child)) is not None]
        if isinstance(item, str):
            if item in future_codes:
                return None
            for code in future_codes:
                item = re.sub(r"(?<!\w)" + re.escape(code) + r"(?!\w)",
                              "[chương trình chưa công bố]", item)
            if not preserve_fictional_pii:
                item = re.sub(r"(?<!\d)(\d{9,19})(?!\d)",
                              lambda m: "*" * (len(m[1]) - 4) + m[1][-4:], item)
            return item
        return item

    return project(value)


def public_policy_text(chunk: dict) -> str:
    """Tách phần công khai của mục hỗn hợp bằng câu nguồn có phạm vi rõ."""
    code, text = chunk["chunk_id"], chunk["text"]
    if chunk["audience"] in {"restricted", "agent"}:
        return ""
    if code == "KM-06":
        sentences = re.split(r"(?<=[.!?])\s+", text)
        text = " ".join(s for s in sentences if "giá sàn" not in s.lower())
    if code == "NB-02":
        safe = []
        for sentence in re.split(r"\.\s+", text):
            if ":" not in sentence:
                continue
            label, detail = sentence.split(":", 1)
            dates = re.findall(r"(?<!\d)\d{1,2}/\d{1,2}(?:/\d{4})?(?!\d)", detail)
            safe.append(f"{label.strip()}: ngày dự kiến {dates[-1]}" if dates
                        else f"{label.strip()}: chưa có ngày dự kiến")
        text = ". ".join(safe)
    if code == "LN-02":
        text = re.sub(r"\s*\(teambuilding\)", "", text)
        text = text.replace("ngày sale lớn, ", "")
    # Ví dụ marketing tương lai không phải dữ kiện được phép gợi ý cho khách.
    text = re.sub(r"\([^)]*(?:11/11|11-11)[^)]*\)", "", text)
    return text.strip()


def resolve_policy_context(call: dict, customer: dict | None = None) -> dict:
    """Tách ngày cuộc gọi, ngày đơn và lời khách chưa được xác minh."""
    on = date.fromisoformat(call["call_date"]).isoformat()
    context = call.get("policy_context")
    if context is not None:
        if not isinstance(context, dict) or context.get("source") not in {
            "crm_order", "scenario_fixture"
        }:
            raise ValueError("policy_context cần source crm_order hoặc scenario_fixture")
        if set(context) - {"source", "order_date", "received_date", "order_id"}:
            raise ValueError("policy_context chứa field ngoài schema")
        order_date = date.fromisoformat(context["order_date"]).isoformat()
        received = context.get("received_date")
        if order_date > on or received and not order_date <= date.fromisoformat(received).isoformat() <= on:
            raise ValueError("policy_context cần ngày đơn ≤ ngày nhận ≤ ngày gọi")
        if context["source"] == "crm_order":
            orders = (customer or {}).get("orders", [])
            order = next((o for o in orders if o["order_id"] == context.get("order_id")), None)
            if not order or order.get("date", order.get("created_on")) != order_date:
                raise ValueError("policy_context không khớp đơn CRM của đúng khách")
            if received and received != order.get("received_date"):
                raise ValueError("Ngày nhận chưa có bằng chứng trong đơn CRM")
        return {**context, "order_date": order_date, "call_date": on, "verified": True}
    claimed = call.get("facts_to_establish", {}).get("purchase_date")
    if claimed:
        claimed = date.fromisoformat(claimed).isoformat()
        if claimed > on:
            raise ValueError("purchase_date không được sau ngày gọi")
        return {"order_date": claimed, "call_date": on,
                "source": "customer_statement", "verified": False}
    return {"call_date": on, "source": "call_date", "verified": True}


def callback_discrepancies(requested: str, scheduled: str,
                           root: Path = BTC_DIR) -> list[Discrepancy]:
    """Giữ lịch mock, ghi mâu thuẫn với giờ phục vụ hoặc chiều thời gian."""
    start, result = datetime.fromisoformat(requested), datetime.fromisoformat(scheduled)
    chunks = {c["chunk_id"]: c for c in read_policy_chunks(["LN-01", "LN-02"], root)}
    ranges = re.findall(r"(\d{2}:\d{2})[–-](\d{2}:\d{2})", chunks["LN-01"]["text"])
    if len(ranges) < 2:
        raise ValueError("Không đọc được giờ phục vụ LN-01")
    opening, closing = ranges[1 if result.weekday() == 6 else 0]
    for line in chunks["LN-02"]["text"].splitlines():
        if result.strftime("%d/%m/%Y") in line:
            special = re.search(r"(\d{2}:\d{2})[–-](\d{2}:\d{2})", line)
            if special:
                opening, closing = special[1], special[2]
    if result < start or not opening <= result.strftime("%H:%M") < closing:
        return [discrepancy(
            "CALLBACK_MOCK_POLICY", "Lịch mock trả về trước yêu cầu hoặc ngoài giờ LN; giữ oracle mock để đối chiếu.",
            ["eval.mock_tools.schedule_callback", chunks["LN-01"]["source"], chunks["LN-02"]["source"]],
        )]
    return []


def resolve_policy_evidence(call: dict, customer: dict | None = None,
                            root: Path = BTC_DIR) -> dict:
    """Chọn phiên bản đúng context và xuất facts công khai có nguồn."""
    context = resolve_policy_context(call, customer)
    chunks = read_policy_chunks(call.get("policy_chunk_ids", []), root)
    evidence, restricted, findings = [], [], []
    for chunk in chunks:
        effective = context.get("order_date", call["call_date"]) if chunk["applies_by"] == "order_date" else call["call_date"]
        if (chunk.get("valid_from") and effective < chunk["valid_from"]
                or chunk.get("valid_to") and effective > chunk["valid_to"]):
            findings.append(discrepancy(
                "POLICY_VERSION_MISMATCH", f"{chunk['chunk_id']} không áp dụng tại ngày {effective}.",
                [chunk["source"]], blocking=True,
            ))
            continue
        text = public_policy_text(chunk)
        if not text:
            restricted.append(chunk["chunk_id"])
            continue
        evidence.append({**chunk, "text": text, "basis_date": effective,
                         "context_source": context["source"]})
    if context["source"] == "customer_statement":
        findings.append(discrepancy(
            "UNVERIFIED_ORDER_DATE", "Ngày đơn mới là lời khách, chỉ được giải thích có điều kiện.",
            ["brief.facts_to_establish.purchase_date"],
            blocking=call.get("success_if", {}).get("tool_called") == "order.update",
        ))
    facts, sources = {}, {}
    for chunk in evidence:
        code, text = chunk["chunk_id"], chunk["text"].replace("**", "")
        if code == "DT-03":
            shipping = re.search(r"(\d[\d.]*)đ/chiều", text)
            if "miễn phí" not in text or not shipping:
                raise ValueError(f"Không đọc được phí đổi từ {chunk['source']}")
            facts.update(first_exchange_fee_vnd=0,
                         repeat_exchange_fee_vnd=int(shipping[1].replace(".", "")) * 2)
            sources.update({key: chunk["source"] for key in (
                "first_exchange_fee_vnd", "repeat_exchange_fee_vnd"
            )})
            facts["policy_version"] = chunk["version"]
            sources["policy_version"] = f"policy_catalog:{code}.version"
            continue
        field = None
        pattern = ""
        if code in {"DT-01", "DT-OLD-01"}:
            field, pattern = "return_days", r"(\d+) ngày"
            manufacturer = re.search(r"lỗi kỹ thuật.*?(\d+) ngày", text)
            if manufacturer:
                facts["manufacturer_exchange_days"] = int(manufacturer[1])
                sources["manufacturer_exchange_days"] = chunk["source"]
        elif code in {"DT-05", "DT-OLD-05"}:
            field, pattern = "manufacturer_exchange_days", r"(\d+) ngày"
        elif code in {"DT-04", "DT-OLD-04"}:
            field, pattern = "refund_days", r"(\d+(?:[–-]\d+)?) ngày làm việc"
        elif code == "DT-OLD-03":
            field, pattern = "exchange_fee_vnd", r"(\d[\d.]*)đ"
        if field:
            match = re.search(pattern, text)
            if not match:
                raise ValueError(f"Không đọc được {field} từ {chunk['source']}")
            value = (match[1].replace("–", "-") if field == "refund_days"
                     else int(match[1].replace(".", "")))
            facts[field] = value
            sources[field] = chunk["source"]
            facts["policy_version"] = chunk["version"]
            sources["policy_version"] = f"policy_catalog:{code}.version"
    return {"policy": public_projection(evidence, call["call_date"], root),
            "internal_policy_ids": restricted, "policy_context": context,
            "policy_facts": facts, "policy_fact_sources": sources,
            "discrepancies": findings}
