"""Policy files indexed into Qdrant. Visibility matches public.policies."""

from pathlib import Path
from typing import Any, Dict, List

# Same values as supabase/seed.sql policies.visibility. A file absent from this
# map is not indexed.
POLICY_VISIBILITY = {
    "changelog": "agent",
    "chinh-sach-bao-hanh": "customer",
    "chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC": "expired",
    "chinh-sach-doi-tra": "customer",
    "chinh-sach-van-chuyen-thanh-toan": "customer",
    "dieu-khoan-khuyen-mai": "customer",
    "faq": "customer",
    "ghi-chu-nhap-hang-NOI-BO": "internal",
    "noi-quy-nhan-vien": "internal",
    "playbook-telesale": "agent",
    "quy-trinh-cod-hoan-hang": "customer",
    "spec-gia-dung": "customer",
    "spec-thoi-trang-me-be": "customer",
    "thong-bao-lich-nghi": "customer",
}

POLICY_TOPIC = {
    "changelog": "changelog",
    "chinh-sach-bao-hanh": "warranty",
    "chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC": "returns",
    "chinh-sach-doi-tra": "returns",
    "chinh-sach-van-chuyen-thanh-toan": "delivery",
    "dieu-khoan-khuyen-mai": "promotions",
    "faq": "faq",
    "ghi-chu-nhap-hang-NOI-BO": "internal",
    "noi-quy-nhan-vien": "internal",
    "playbook-telesale": "conduct",
    "quy-trinh-cod-hoan-hang": "privacy",
    "spec-gia-dung": "spec_appliance",
    "spec-thoi-trang-me-be": "spec_fashion",
    "thong-bao-lich-nghi": "holiday",
}


def policy_documents(root: Path) -> List[Dict[str, Any]]:
    """Markdown the customer or staff policy index is allowed to store."""
    documents = []
    for path in sorted(root.glob("*.md")):
        visibility = POLICY_VISIBILITY.get(path.stem)
        if not visibility:
            continue
        documents.append({
            "text": path.read_text(encoding="utf-8"),
            "meta": {
                "source_path": str(path),
                "source_file": path.name,
                "type": "policy",
                "policy_id": path.stem,
                "topic": POLICY_TOPIC[path.stem],
                "visibility": visibility,
                "is_active": visibility != "expired",
                "title": path.stem.replace("-", " ").title(),
            },
        })
    return documents


def point_id(chunk: Dict[str, Any]) -> str:
    """Stable point key. The section code stays intact after the file id."""
    return f"{chunk['meta']['policy_id']}::{chunk['id']}"
