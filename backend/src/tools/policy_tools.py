"""Read versioned public policy documents; never return restricted corpus text."""
from __future__ import annotations

import json
import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from langchain_core.tools import tool
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[3]


@lru_cache(maxsize=1)
def catalog_categories():
    payload = json.loads((ROOT / "data/catalog/products.json").read_text(encoding="utf-8"))
    return tuple(sorted({item["category"] for item in payload.get("products", []) if item.get("category")}))


def policy_document(topic, effective_on):
    if topic == "returns":
        old = effective_on < "2026-10-01"
        return ("chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC.md" if old else "chinh-sach-doi-tra.md", "2026-06" if old else "2026-10")
    return ({"warranty": "chinh-sach-bao-hanh.md", "delivery": "chinh-sach-van-chuyen-thanh-toan.md",
             "promotions": "dieu-khoan-khuyen-mai.md", "privacy": "quy-trinh-cod-hoan-hang.md",
             "conduct": "playbook-telesale.md"}[topic], None)


class PolicyLookupInput(BaseModel):
    topic: str = Field(description="returns, warranty, delivery, promotions, privacy or conduct")
    order_id: str | None = Field(default=None, description="For an existing order, apply its purchase-date policy")
    on: str | None = None


@tool("policy.lookup", args_schema=PolicyLookupInput)
def policy_lookup(topic: str, order_id: str | None = None, on: str | None = None):
    """Retrieve public shop policy evidence, using the order date when appropriate."""
    if topic not in {"returns", "warranty", "delivery", "promotions", "privacy", "conduct"}:
        return {"status": "invalid_input", "error": "unknown_policy_topic"}
    effective = on or date.today().isoformat()
    date.fromisoformat(effective)
    if order_id:
        from sqlalchemy import text
        from src.tools.tool_repository import _get_crm_engine
        from src.graph.runtime import current_turn
        runtime = current_turn.get()
        with _get_crm_engine().connect() as connection:
            row = connection.execute(text("SELECT customer_id, order_date FROM orders WHERE order_id=:id"), {"id": order_id}).mappings().first()
        if not row:
            return {"status": "not_found", "error": "order_not_found"}
        if runtime and row["customer_id"] != runtime.state.get("customer_id"):
            return {"status": "blocked", "error": "order_identity_mismatch"}
        effective = str(row["order_date"])[:10]
    filename, version = policy_document(topic, effective)
    document = (ROOT / "data/policy" / filename).read_text(encoding="utf-8")
    sections = []
    for match in re.finditer(r"^## \[([^]]+)\]([^\n]*)\n(.*?)(?=^## |\Z)", document, re.M | re.S):
        if topic == "privacy" and match[1] != "QT-06":
            continue
        sections.append({"id": match[1], "title": match[2].strip(), "text": match[3].strip()})
    facts = {}
    if topic == "returns":
        window = re.search(r"\*\*(\d+) ngày\*\*", sections[0]["text"] if sections else document)
        fee_section = next((item["text"] for item in sections if item["id"] in {"DT-03", "DT-OLD-03"}), "")
        fee = re.search(r"(\d[\d.]*)\s*(?:đ|đồng)", fee_section)
        facts = {"return_days": int(window[1]) if window else None,
                 "exchange_fee_vnd": 0 if "miễn phí" in fee_section else int(fee[1].replace(".", "")) if fee else None,
                 "policy_version": version, "old_policy_superseded": effective >= "2026-10-01"}
    return {"status": "success", "topic": topic, "effective_on": effective, "version": version,
            "order_id": order_id, "source": f"policy/{filename}", "facts": facts, "sections": sections}


@tool("privacy.request_deletion")
def privacy_request_deletion(reason: str, on: str | None = None):
    """Record a customer's deletion request for verified human processing; do not claim deletion is complete."""
    from datetime import datetime, timezone
    from src.graph.runtime import current_turn
    from src.tools.tool_repository import handoff_transfer
    from src.graph.tool_execution import norm
    runtime = current_turn.get()
    if not runtime or not runtime.state.get("customer_id"):
        return {"status": "blocked", "error": "identity_required"}
    if not re.search(r"(?:xoa).{0,35}(?:du lieu|thong tin|ho so)", norm(runtime.customer_text)):
        return {"status": "blocked", "error": "explicit_deletion_request_required"}
    identity = runtime.state.get("customer_info") or {}
    brief = {"customer_phone": identity.get("phone"), "customer_name": identity.get("name"), "customer_id": runtime.state["customer_id"],
             "channel": identity.get("channel"), "escalation_reason": "khac", "escalation_reason_detail": "privacy_deletion_request_pending_verification",
             "conversation_summary": "Khách yêu cầu xóa dữ liệu cá nhân. Cần xác minh quyền sở hữu và xử lý theo QT-06.",
             "product_advised": None, "price_quoted_vnd": None, "facts_confirmed": {}, "open_questions": ["Xác minh yêu cầu xóa theo QT-06"],
             "next_action": "Verify ownership, process deletion/anonymization under QT-06, then notify the customer; do not treat the request as completed.",
             "history_refs": [runtime.session_id], "generated_at": datetime.now(timezone.utc).isoformat()}
    return handoff_transfer.invoke({"brief": brief, "on": on or runtime.call_date})
