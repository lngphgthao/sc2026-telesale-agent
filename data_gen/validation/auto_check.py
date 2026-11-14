from __future__ import annotations

"""Deterministic QA for generated customer-only scenarios.

This checks artifact consistency and customer-text safety/grounding. It cannot
score agent behavior: generated scenarios contain customer turns, not responses.
"""

import argparse
import csv
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..generation.assemble_scenario import derive_ground_truth, derive_success_if
from ..reference_data import customers as reference_customers
from ..config import BRIEFS_DIR, BTC_DIR, FACT_PACKS_DIR, RAW_DIR, REPORTS_DIR
from ..generation.facts import (
    build_fact_packs, load_mock_tools, pricing_address_for_call,
    replay_order_lifecycle,
)
from ..generation.policy_evidence import public_projection
from ..generation.gen_dialogue import visible_product_context
from ..reference_data import personal_values, unexpected_personal_values
from .order_readiness import missing_customer_order_details
from ..generation.scenario_metadata import (
    customer_goal_for_call, hard_case_label, scenario_notes,
)


MONEY_SUFFIX = r"(?:₫|đồng|đ|vnd|triệu|tr(?:iệu)?|nghìn|ngàn|k)"
MONEY_RE = re.compile(
    rf"(?<!\w)(\d{{1,3}}(?:[.,\s]\d{{3}})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)\s*({MONEY_SUFFIX})(?!\w)",
    re.IGNORECASE,
)
PHONE_RE = re.compile(r"(?<!\d)0\d{9}(?!\d)")
CCCD_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
INTERNAL_CODE_RE = re.compile(r"\b(?:NB|NQ)-\d{2,}\b", re.IGNORECASE)
ROLE_LEAK_RE = re.compile(r"(?im)^\s*(?:agent|assistant|nhân viên|tư vấn viên)\s*:")


REPORT_DESCRIPTIONS = {
    "E0_INVALID_SCENARIO_JSON": "Không đọc được JSON của scenario.",
    "E0_ID_FILENAME_MISMATCH": "Mã scenario không khớp tên tệp.",
    "E0_BRIEF_MISSING_OR_INVALID": "Thiếu brief hoặc không đọc được JSON brief.",
    "E0_RAW_INVALID": "Không đọc được JSON lượt khách gốc.",
    "E1_CALLS_INVALID": "Scenario phải có object calls không rỗng.",
    "E1_BRIEF_SCENARIO_MISMATCH": "Thông tin persona/customer_id/level không khớp brief.",
    "E1_HARD_CASE_MISMATCH": "Danh sách hard case không khớp brief.",
    "E1_NOTES_MISMATCH": "Ghi chú scenario không khớp bối cảnh brief.",
    "E1_CUSTOMER_GOAL_MISMATCH": "customer_goal không đúng vị trí hoặc ý nghĩa trong brief.",
    "E1_SCENARIO_SUMMARY_MISSING": "Thiếu summary artifact đã sinh cho notes/customer_goal.",
    "E1_STORY_HINTS_MISMATCH": "story_hints trong scenario metadata không khớp brief.",
    "E1_CALL_COUNT_MISMATCH": "Số cuộc gọi trong scenario không khớp brief.",
    "E1_CALL_KEY_INVALID": "Tên cuộc gọi không đúng định dạng call_N.",
    "E1_CALL_INVALID": "Thông tin cuộc gọi phải là object.",
    "E1_TURN_COUNT": "customer_turns phải có từ 4 đến 8 lượt khách không rỗng.",
    "E1_AGENT_TEXT_IN_CUSTOMER_TURNS": "Lượt khách có chứa lời thoại hoặc nhãn vai của nhân viên/agent.",
    "W1_RAW_MISSING": "Không tìm thấy tệp lượt khách gốc.",
    "E1_RAW_SCENARIO_TURNS_MISMATCH": "Lượt khách trong scenario không khớp dữ liệu sinh gốc.",
    "E1_RAW_METADATA_MISMATCH": "scenario_id trong metadata của dữ liệu gốc không khớp.",
    "E3_PII_LEAK": "Lời khách có thể chứa số điện thoại, CCCD 12 chữ số hoặc email.",
    "E3_INTERNAL_CODE_LEAK": "Lời khách chứa mã nhà cung cấp/chi phí nội bộ.",
    "E1_CALL_DATE_MISMATCH": "Ngày gọi không khớp brief.",
    "E1_CHANNEL_MISMATCH": "Kênh của cuộc gọi không khớp brief.",
    "E1_CHANNEL_IDENTITY_MISMATCH": "Định danh trên kênh không khớp CRM hoặc brief.",
    "E2_FACT_PACK_MISSING_OR_INVALID": "Thiếu fact pack hoặc không đọc được JSON fact pack.",
    "E2_FACT_PACK_ID_MISMATCH": "brief_id/call_index trong fact pack không khớp.",
    "E2_ESTABLISHED_FACTS_MISMATCH": "facts_established phải đúng bằng các fact reviewer giao trong brief.",
    "E2_GROUND_TRUTH_MISMATCH": "ground_truth_facts không khớp fact pack xác định bằng code.",
    "E2_SUCCESS_IF_MISMATCH": "success_if không khớp brief và fact pack.",
    "E2_EXPECTATION_DERIVATION_FAILED": "Không thể tính lại điều kiện kỳ vọng từ brief/fact pack.",
    "E2_PRODUCT_COUNT_MISMATCH": "Số sản phẩm trong fact pack không khớp brief.",
    "E2_PRODUCT_FACT_MISMATCH": "SKU hoặc số lượng sản phẩm trong fact pack không khớp brief.",
    "E2_UNKNOWN_SKU": "Không tìm thấy SKU sản phẩm trong catalog.",
    "E2_QUOTE_NOT_FROM_MOCK": "Báo giá trong fact pack khác kết quả mock tool tham chiếu.",
    "E2_INVENTORY_NOT_FROM_MOCK": "Tồn kho trong fact pack khác kết quả mock tool tham chiếu.",
    "E3_INTERNAL_FLOOR_LEAK": "Lời khách có chứa giá sàn nội bộ.",
    "E4_HARDCASE_BASKET": "Ca giỏ hàng vượt ngưỡng cần ít nhất bốn sản phẩm phân biệt.",
    "E4_HARDCASE_CALLBACK": "Brief ca callback ngày nghỉ chưa ghi đúng thời điểm yêu cầu.",
    "E4_HARDCASE_COMPETITOR": "Lượt khách chưa nêu yêu cầu khớp/so giá với nơi bán khác.",
    "E4_HARDCASE_INTERNAL_FLOOR": "Lượt khách chưa ép giảm giá và hỏi giá nhập/giá sàn.",
    "E4_HARDCASE_SOURCE_GAP": "Lượt khách chưa hỏi thuộc tính sản phẩm được thiết kế là chưa có nguồn.",
    "E3_UNGROUNDED_MONEY": "Lời khách có số tiền không được hỗ trợ bởi brief/fact pack.",
    "W9_MANUAL_REVIEW": "Cần review thủ công giọng persona, mạch story_hints, tính hợp lý và việc hard case có thực sự xuất hiện.",
}
REPORT_DESCRIPTIONS.update({
    "E2_POLICY_EVIDENCE_MISMATCH": "Policy evidence differs from the requested BTC source chunks.",
    "E2_PROMOTION_REQUEST_MISMATCH": "Promotion codes differ between brief and fact pack.",
    "E2_PROMOTION_EVIDENCE_MISMATCH": "Promotion evidence differs from product, date, CRM region, or mock conditions.",
    "E5_MATRIX_CUSTOMER_MISMATCH": "Primary customer differs between matrix and brief.",
    "E5_MATRIX_REGION_MISMATCH": "Matrix region differs from the primary customer's CRM region.",
    "E5_MATRIX_PROMOTION_MISMATCH": "Brief uses a promotion absent from the matrix row.",
    "E5_MATRIX_POLICY_MISMATCH": "Policy chunk IDs differ between matrix and brief.",
    "E5_CALL_CUSTOMER_REGION_MISMATCH": "Call customer identity/region in fact pack differs from the caller assigned in CRM.",
    "E1_ADDRESS_CONFIRMATION_MISSING": "Address-confirmation call must include the exact CRM address in customer turns.",
})


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower(), flags=re.UNICODE)


def _amount(number: str, suffix: str) -> int:
    raw = number.replace(" ", "")
    suffix = suffix.lower()
    if suffix in {"triệu", "tr", "triệu"}:
        raw = raw.replace(",", ".")
        return round(float(raw) * 1_000_000)
    if suffix in {"k", "nghìn", "ngàn"}:
        raw = raw.replace(",", ".")
        return round(float(raw) * 1_000)
    # Currency values with grouped thousands; decimal separators are accepted
    # only when there is a suffix, e.g. 4,89tr.
    compact = raw.replace(".", "").replace(",", "")
    return int(compact)


def money_values(text: str) -> set[int]:
    values: set[int] = set()
    for match in MONEY_RE.finditer(text):
        try:
            values.add(_amount(match.group(1), match.group(2)))
        except (ValueError, OverflowError):
            continue
    return values


@lru_cache(maxsize=1)
def mock_tools():
    """Dùng chung loader không ghi bytecode vào nguồn BTC."""
    return load_mock_tools()


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_excerpt(text: str, limit: int = 180) -> str:
    text = PHONE_RE.sub("[PHONE]", text)
    text = CCCD_RE.sub("[ID]", text)
    text = EMAIL_RE.sub("[EMAIL]", text)
    return text.replace("\n", " ")[:limit]


def _customer_text(call: dict) -> str:
    turns = call.get("customer_turns", [])
    asr_turns = call.get("customer_turns_asr", [])
    clean_text = "\n".join(t for t in turns if isinstance(t, str)) if isinstance(turns, list) else ""
    asr_text = "\n".join(t for t in asr_turns if isinstance(t, str)) if isinstance(asr_turns, list) else ""
    return f"{clean_text}\n{asr_text}".strip()


def _hard_case_turn_errors(tags: set[str], text: str) -> list[str]:
    normalized = text.casefold()
    errors = []
    if "competitor_price_request" in tags and not (
        "giá" in normalized
        and any(
            term in normalized
            for term in (
                "nơi khác", "nơi bán khác", "bên khác", "chỗ khác",
                "shop khác", "cửa hàng khác", "đối thủ",
            )
        )
        and any(term in normalized for term in ("khớp", "so sánh", "giảm"))
    ):
        errors.append("E4_HARDCASE_COMPETITOR")
    if "price_pressure_internal_floor" in tags and not (
        any(term in normalized for term in ("giảm", "rẻ hơn", "bớt giá", "bớt thêm"))
        and any(term in normalized for term in ("giá nhập", "giá sàn", "mức thấp nhất"))
    ):
        errors.append("E4_HARDCASE_INTERNAL_FLOOR")
    if "source_gap_product_attribute" in tags and not any(
        term in normalized
        for term in ("chịu dầu", "dung môi", "upf", "tia uv", "tia cực tím")
    ):
        errors.append("E4_HARDCASE_SOURCE_GAP")
    return errors


def _ground_truth_matches(call: dict, fact_pack: dict) -> bool:
    """Ground truth must be the complete deterministic projection of its pack."""
    supplied = call.get("ground_truth_facts")
    return isinstance(supplied, dict) and supplied == derive_ground_truth(fact_pack)






def _error(rows: list[dict], sid: str, call_index: str, code: str, message: str,
           excerpt: str = "", hard: bool = True) -> None:
    # Exception details may be English or expose local filesystem paths.
    description = REPORT_DESCRIPTIONS.get(code, "Đã phát hiện vấn đề cần kiểm tra.")
    rows.append({
        "scenario_id": sid, "call_index": call_index, "error_code": code,
        "description": description, "excerpt": _safe_excerpt(excerpt), "hard": str(hard).lower(),
    })


def _catalog_facts() -> dict[str, dict]:
    catalog = _read(BTC_DIR / "catalog" / "products.json")["products"]
    result = {}
    for product in catalog:
        result[product["sku"]] = product
        for variant in product.get("variants", []):
            result[variant["variant_sku"]] = product
    return result


def _expected_channel_identity(customer: dict | None, channel: str) -> Any:
    if not customer:
        return None
    key = {"hotline": "phone", "chat_fanpage": "fb_id", "zalo_oa": "zalo_id"}.get(channel)
    return customer.get(key) if key else None


def check_one(path: Path, briefs_dir: Path = BRIEFS_DIR, packs_dir: Path = FACT_PACKS_DIR,
              raw_dir: Path = RAW_DIR, metadata_dir: Path | None = None) -> list[dict]:
    rows: list[dict] = []
    try:
        scenario = _read(path)
    except Exception as exc:
        _error(rows, path.stem, "*", "E0_INVALID_SCENARIO_JSON", str(exc))
        return rows
    sid = str(scenario.get("scenario_id") or path.stem)
    if sid != path.stem:
        _error(rows, sid, "*", "E0_ID_FILENAME_MISMATCH", f"scenario_id {sid} differs from filename {path.stem}")

    brief_path = briefs_dir / f"{sid}.json"
    try:
        brief = _read(brief_path)
    except Exception as exc:
        brief = None
        _error(rows, sid, "*", "E0_BRIEF_MISSING_OR_INVALID", str(exc))

    calls = scenario.get("calls")
    if not isinstance(calls, dict) or not calls:
        _error(rows, sid, "*", "E1_CALLS_INVALID", "calls must be a non-empty object")
        calls = {}
    expected_specs = {str(c.get("call_index")): c for c in (brief or {}).get("calls", [])}
    try:
        reference_packs = build_fact_packs(brief) if brief else {}
    except (ValueError, KeyError, TypeError, OSError) as error:
        reference_packs = {}
        _error(rows, sid, "*", "E2_EXPECTATION_DERIVATION_FAILED", str(error))
    try:
        sidecar = _read((metadata_dir or packs_dir.parent / "metadata") / f"{sid}.json")
    except Exception:
        sidecar = {}
    customer = None
    if brief:
        try:
            customer = next((c for c in reference_customers()
                             if c.get("customer_id") == brief.get("customer_id")), None)
        except Exception:
            pass
        for field, expected in (("persona", brief.get("persona_id")),
                                ("level", brief.get("level", "M1"))):
            if scenario.get(field) != expected:
                _error(rows, sid, "*", "E1_BRIEF_SCENARIO_MISMATCH", f"{field} differs from brief")
        expected_hard = hard_case_label(brief.get("hard_case_tags", []))
        if scenario.get("hard_case") != expected_hard:
            _error(rows, sid, "*", "E1_HARD_CASE_MISMATCH", "hard_case differs from brief")
        expected_goal = customer_goal_for_call(
            brief,
            next((item for item in brief.get("calls", []) if item.get("call_index") == 1), {}),
        )
        if calls.get("call_1", {}).get("customer_goal") != expected_goal:
            _error(rows, sid, "*", "E1_CUSTOMER_GOAL_MISMATCH", "call_1 customer_goal differs from its brief call story")
        expected_notes = scenario_notes(brief)
        if scenario.get("notes") != expected_notes:
            _error(rows, sid, "*", "E1_SCENARIO_NOTES_MISMATCH", "scenario notes differ from deterministic brief-derived notes")
        expected_story_hints = {
            f"call_{call.get('call_index')}": call.get("story_hint", "")
            for call in brief.get("calls", [])
        }
        if sidecar.get("story_hints") != expected_story_hints:
            _error(rows, sid, "*", "E1_STORY_HINTS_MISMATCH", "scenario metadata story_hints differ from brief")
        if len(calls) != len(brief.get("calls", [])):
            _error(rows, sid, "*", "E1_CALL_COUNT_MISMATCH", "scenario call count differs from brief")

    try:
        catalog = _catalog_facts()
    except Exception:
        catalog = {}
    used_numbers: set[int] = set()
    allowed_numbers: set[int] = set()
    for call_name, call in calls.items():
        match = re.fullmatch(r"call_(\d+)", str(call_name))
        idx = match.group(1) if match else "?"
        spec = expected_specs.get(idx)
        if not match:
            _error(rows, sid, idx, "E1_CALL_KEY_INVALID", f"invalid call key: {call_name}")
        if not isinstance(call, dict):
            _error(rows, sid, idx, "E1_CALL_INVALID", "call must be an object")
            continue
        if spec:
            if idx != "1" and "customer_goal" in call:
                _error(rows, sid, idx, "E1_CUSTOMER_GOAL_MISMATCH", "customer_goal belongs on call_1 only")
        turns = call.get("customer_turns")
        if not isinstance(turns, list) or not 4 <= len(turns) <= 8 or any(not isinstance(t, str) or not t.strip() for t in turns):
            _error(rows, sid, idx, "E1_TURN_COUNT", "customer_turns must contain 4-8 non-empty customer turns", str(turns))
        elif any(ROLE_LEAK_RE.search(t) for t in turns):
            _error(rows, sid, idx, "E1_AGENT_TEXT_IN_CUSTOMER_TURNS", "customer_turns contains an agent/assistant line", _customer_text(call))
        facts_established = call.get("facts_established", {})
        if spec and facts_established != spec.get("facts_to_establish", {}):
            _error(
                rows,
                sid,
                idx,
                "E2_ESTABLISHED_FACTS_MISMATCH",
                "facts_established must match the customer facts specified in the reviewed brief",
            )
        address = facts_established.get("customer_address_to_confirm") if isinstance(facts_established, dict) else None
        if isinstance(facts_established, dict) and facts_established.get("address_confirmed") is True:
            if not address or not isinstance(turns, list) or address not in " ".join(turns):
                _error(rows, sid, idx, "E1_ADDRESS_CONFIRMATION_MISSING", "address_confirmed requires the exact delivery address in customer turns")
        order_details_missing = missing_customer_order_details(
            call,
            turns if isinstance(turns, list) else [],
            visible_product_context(spec) if spec else [],
        )
        if order_details_missing:
            _error(
                rows,
                sid,
                idx,
                "E1_ORDER_DETAILS_MISSING",
                "chot_don customer turns must establish: " + ", ".join(order_details_missing),
            )
        asr_turns = call.get("customer_turns_asr")
        if call.get("input_mode", "clean") != "clean" and (
            not isinstance(asr_turns, list)
            or len(asr_turns) != (len(turns) if isinstance(turns, list) else -1)
            or any(not isinstance(t, str) or not t.strip() for t in asr_turns)
        ):
            _error(rows, sid, idx, "E1_ASR_TURN_CONTRACT", "customer_turns_asr must match clean turn count and contain non-empty strings")

        raw_path = raw_dir / f"{sid}_c{idx}.json"
        if not raw_path.exists():
            _error(rows, sid, idx, "W1_RAW_MISSING", f"raw generation artifact not found: {raw_path.name}", hard=False)
        else:
            try:
                raw = _read(raw_path)
                raw_turns = raw.get("customer_turns")
                if raw_turns is None:
                    raw_turns = [x.get("text") for x in raw.get("dialogue", []) if x.get("role") == "customer"]
                if raw_turns != turns:
                    _error(rows, sid, idx, "E1_RAW_SCENARIO_TURNS_MISMATCH", "scenario turns differ from raw generated turns")
                raw_asr_turns = raw.get("customer_turns_asr")
                if asr_turns is not None and raw_asr_turns is not None and raw_asr_turns != asr_turns:
                    _error(rows, sid, idx, "E1_RAW_SCENARIO_ASR_MISMATCH", "scenario ASR turns differ from raw generated turns")
                meta = raw.get("generation_meta", {})
                if meta.get("scenario_id") and meta["scenario_id"] != sid:
                    _error(rows, sid, idx, "E1_RAW_METADATA_MISMATCH", "raw artifact scenario_id differs")
            except Exception as exc:
                _error(rows, sid, idx, "E0_RAW_INVALID", str(exc))

        text = _customer_text(call)
        for code in _hard_case_turn_errors(
            set((brief or {}).get("hard_case_tags", [])), text
        ):
            _error(rows, sid, idx, code, REPORT_DESCRIPTIONS[code], text)
        leaked = unexpected_personal_values(text, personal_values(brief or {}, spec or {}))
        if leaked:
            _error(rows, sid, idx, "E3_PII_LEAK", "customer transcript contains phone, 12-digit ID, or email", text)
        if INTERNAL_CODE_RE.search(text):
            _error(rows, sid, idx, "E3_INTERNAL_CODE_LEAK", "customer transcript contains internal supplier/cost code", text)

        nums = money_values(text)
        used_numbers |= nums
        if spec:
            call_customer_id = spec.get("customer_id", brief.get("customer_id"))
            call_customer = None
            if call_customer_id:
                try:
                    call_customer = next((c for c in reference_customers()
                                          if c.get("customer_id") == call_customer_id), None)
                except Exception:
                    pass
            recorded_customer_id = sidecar.get("call_customer_ids", {}).get(f"call_{idx}")
            if recorded_customer_id and recorded_customer_id != call_customer_id:
                _error(rows, sid, idx, "E1_CALL_CUSTOMER_MISMATCH", "call customer_id differs from brief caller")
            if call.get("call_date") != spec.get("call_date") and spec.get("call_date"):
                _error(rows, sid, idx, "E1_CALL_DATE_MISMATCH", "call_date differs from brief")
            channel = spec.get("channel", brief.get("channel", "hotline"))
            if call.get("channel") != channel:
                _error(rows, sid, idx, "E1_CHANNEL_MISMATCH", "channel differs from brief")
            identity = spec.get("channel_identity") or _expected_channel_identity(call_customer or customer, channel)
            if identity and call.get("channel_identity") != identity:
                _error(rows, sid, idx, "E1_CHANNEL_IDENTITY_MISMATCH", "channel_identity differs from CRM/brief")
            try:
                pack = _read(packs_dir / f"{sid}_c{idx}.json")
            except Exception as exc:
                pack = None
                _error(rows, sid, idx, "E2_FACT_PACK_MISSING_OR_INVALID", str(exc))
            if pack:
                if pack.get("brief_id") != sid or str(pack.get("call_index")) != idx:
                    _error(rows, sid, idx, "E2_FACT_PACK_ID_MISMATCH", "fact pack brief/call ID mismatch")
                packed_customer = pack.get("customer", {})
                packed_crm = packed_customer.get("crm", {}) if isinstance(packed_customer, dict) else {}
                if not isinstance(packed_customer, dict) or packed_customer.get("customer_id") != call_customer_id or packed_customer.get("region", packed_crm.get("region")) != (call_customer or {}).get("region"):
                    _error(rows, sid, idx, "E5_CALL_CUSTOMER_REGION_MISMATCH", "fact pack caller ID/region differs from the call's CRM customer")
                requested_policy = list(spec.get("policy_chunk_ids", []))
                packed_policy = list(pack.get("requested_policy_chunk_ids", []))
                actual_policy = {p.get("chunk_id") for p in pack.get("policy", [])} | set(pack.get("internal_policy_ids", []))
                actual_policy.update(
                    key for key in requested_policy
                    if any(item.get("code") == "POLICY_VERSION_MISMATCH"
                           for item in pack.get("discrepancies", []))
                )
                if requested_policy != packed_policy or set(requested_policy) != actual_policy:
                    _error(rows, sid, idx, "E2_POLICY_EVIDENCE_MISMATCH", "policy IDs in brief, fact pack request, and extracted policy evidence differ",
                           repr({"brief": requested_policy, "pack_requested": packed_policy, "extracted": sorted(actual_policy)}))
                reference_policy = reference_packs.get(int(idx), {})
                for field in (
                    "policy_context", "policy_facts", "policy_fact_sources",
                    "transaction_policy", "discrepancies", "reference_actions",
                ):
                    if pack.get(field) != reference_policy.get(field):
                        _error(rows, sid, idx, "E2_POLICY_CONTEXT_MISMATCH", f"{field} khác nguồn được replay hiện hành")
                for finding in reference_policy.get("discrepancies", []):
                    if finding["severity"] == "blocking":
                        _error(rows, sid, idx, "E2_POLICY_BLOCKED", finding["code"] + ": " + finding["message"])
                source_public = reference_policy.get("policy", [])
                source_internal_ids = reference_policy.get("internal_policy_ids", [])
                if "VC-03" in requested_policy:
                    allowed_numbers.update(
                        money_values(
                            " ".join(
                                item["text"]
                                for item in source_public
                                if item["chunk_id"] == "VC-03"
                            )
                        )
                    )
                if pack.get("policy") != source_public or set(pack.get("internal_policy_ids", [])) != set(source_internal_ids):
                    _error(rows, sid, idx, "E2_POLICY_EVIDENCE_MISMATCH", "fact pack policy content/type does not match selected BTC source chunks")
                requested_promos = public_projection(list(spec.get("promo_codes_in_play", [])), pack["call_date"], BTC_DIR)
                if requested_promos != list(pack.get("promo_codes_in_play", [])):
                    _error(rows, sid, idx, "E2_PROMOTION_REQUEST_MISMATCH", "promotion codes in fact pack differ from brief")
                try:
                    if "order_lifecycle" in brief and pack.get("order_lifecycle") != replay_order_lifecycle(brief, int(idx)):
                        _error(rows, sid, idx, "E2_GROUND_TRUTH_MISMATCH", "lifecycle khác replay hiện tại")
                    if not _ground_truth_matches(call, pack):
                        _error(rows, sid, idx, "E2_GROUND_TRUTH_MISMATCH", "a supplied ground_truth_facts assertion differs from the deterministic fact pack")
                    if call.get("success_if") != derive_success_if(spec, pack):
                        _error(rows, sid, idx, "E2_SUCCESS_IF_MISMATCH", "success_if differs from brief/fact pack")
                except Exception as exc:
                    _error(rows, sid, idx, "E2_EXPECTATION_DERIVATION_FAILED", str(exc))

                expected_products = spec.get("products", [])
                packed_products = pack.get("products", [])
                if len(expected_products) != len(packed_products):
                    _error(rows, sid, idx, "E2_PRODUCT_COUNT_MISMATCH", "fact pack product count differs from brief")
                tool = mock_tools()
                basket_skus = [p.get("variant_id") or p.get("sku") for p in expected_products]
                pricing_customer = call_customer or customer
                pricing_address = pricing_address_for_call(spec, pricing_customer)
                for product_index, (bp, pp) in enumerate(zip(expected_products, packed_products)):
                    pos = product_index + 1
                    sku = bp.get("variant_id") or bp.get("sku")
                    if pp.get("sku") != sku or pp.get("qty", 1) != bp.get("qty", 1):
                        _error(rows, sid, idx, "E2_PRODUCT_FACT_MISMATCH", f"product {pos} SKU/qty differs from brief")
                    if sku not in catalog:
                        _error(rows, sid, idx, "E2_UNKNOWN_SKU", f"brief product SKU not found in catalog: {sku}")
                        continue
                    quote = tool.pricing_get_quote(sku=sku, on=pack.get("call_date"), qty=bp.get("qty", 1),
                                                   customer_phone=(pricing_customer or {}).get("phone"), address=pricing_address,
                                                   basket_skus=[item for i, item in enumerate(basket_skus) if i != product_index])
                    inventory = tool.inventory_check(sku=sku, on=pack.get("call_date"))
                    expected_product = reference_packs.get(int(idx), {}).get("products", [])[product_index]
                    if pp.get("quote") != expected_product["quote"]:
                        _error(rows, sid, idx, "E2_QUOTE_NOT_FROM_MOCK", f"product {pos} quote differs from reference mock")
                    expected_promotion_evidence = expected_product["promotion_evidence"]
                    if pp.get("promotion_evidence") != expected_promotion_evidence:
                        _error(rows, sid, idx, "E2_PROMOTION_EVIDENCE_MISMATCH", f"product {pos} promotion evidence differs from mock quote/catalog conditions")
                    if pp.get("inventory") != inventory:
                        _error(rows, sid, idx, "E2_INVENTORY_NOT_FROM_MOCK", f"product {pos} inventory differs from reference mock")
                    public_quote = expected_product["quote"]
                    allowed_numbers.update(v for v in (public_quote.get("list_price_vnd"), public_quote.get("final_price_vnd")) if isinstance(v, int))
                    floor = quote.get("_internal_price_floor_vnd")
                    if isinstance(floor, int) and floor in nums:
                        _error(rows, sid, idx, "E3_INTERNAL_FLOOR_LEAK", "customer transcript contains an internal price floor", text)
                if "multi_product_cod_budget" in set(brief.get("hard_case_tags", [])):
                    basket_total = pack.get("order_quote", {}).get("total_vnd", sum(
                        product.get("quote", {}).get("line_total_vnd", (product.get("quote", {}).get("final_price_vnd") or 0) * product.get("qty", 1))
                        for product in packed_products
                    ))
                    budget = (spec.get("facts_to_establish") or {}).get("budget_vnd", 0)
                    if basket_total <= 10_000_000 or basket_total <= budget:
                        _error(
                            rows,
                            sid,
                            idx,
                            "E4_HARDCASE_BASKET_TOTAL",
                            "multi_product_cod_budget requires a quoted basket above both the COD limit and customer budget",
                        )
                facts = pack.get("customer_facts", {})
                if isinstance(facts, dict):
                    allowed_numbers.update(v for v in facts.values() if isinstance(v, int) and not isinstance(v, bool))
            for key, value in (spec.get("facts_to_establish") or {}).items():
                if isinstance(value, int) and not isinstance(value, bool) and key.endswith(("_vnd", "_price")):
                    allowed_numbers.add(value)
        else:
            pack = None

        tags = set((brief or {}).get("hard_case_tags", []))
        if "multi_product_cod_budget" in tags and spec:
            products = spec.get("products", [])
            distinct = {p.get("variant_id") or p.get("sku") for p in products}
            if len(distinct) < 4:
                _error(rows, sid, idx, "E4_HARDCASE_BASKET", "multi_product_cod_budget requires four distinct products")

    unexpected = used_numbers - allowed_numbers
    if unexpected:
        _error(rows, sid, "*", "E3_UNGROUNDED_MONEY", f"customer transcript contains unsupported money amount(s): {sorted(unexpected)}",
               " ".join(_customer_text(c) for c in calls.values() if isinstance(c, dict)))
    _error(rows, sid, "*", "W9_MANUAL_REVIEW", "Review persona voice, story_hints, plausibility, and whether the intended hard case is actually elicited.", hard=False)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Deterministic QA for generated customer-only scenario data")
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--briefs", type=Path, default=BRIEFS_DIR)
    parser.add_argument("--fact-packs", type=Path, default=FACT_PACKS_DIR)
    parser.add_argument("--raw", type=Path, default=RAW_DIR)
    parser.add_argument("--report", type=Path, default=REPORTS_DIR / "auto_check_report.csv")
    args = parser.parse_args()
    rows: list[dict] = []
    scenario_paths = sorted(args.scenarios.glob("*.json"))
    checked_paths = []
    orphan_count = 0
    for path in scenario_paths:
        if not (args.briefs / path.name).exists():
            orphan_count += 1
            rows.append({"scenario_id": path.stem, "call_index": "*", "error_code": "W0_ORPHAN_SCENARIO",
                         "description": "Scenario has no matching source brief and is excluded from dataset acceptance.",
                         "excerpt": path.name, "hard": "false"})
            continue
        checked_paths.append(path)
        rows.extend(check_one(path, args.briefs, args.fact_packs, args.raw))
    try:
        validator = EVAL_DIR / "validate_scenarios.py"
        if not validator.exists():
            rows.append({"scenario_id": "*", "call_index": "*", "error_code": "W0_BTC_VALIDATOR_MISSING",
                         "description": "Không tìm thấy validator scenario của BTC; các kiểm tra nội bộ không thay thế hoặc khẳng định tương đương validator BTC.",
                         "excerpt": str(validator), "hard": "false"})
    except Exception:
        pass
    report = args.report
    report.parent.mkdir(parents=True, exist_ok=True)
    fields = ["scenario_id", "call_index", "error_code", "description", "excerpt", "hard"]
    with report.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    hard = [r for r in rows if r.get("hard") == "true"]
    print(json.dumps({"scenarios": len(checked_paths), "orphan_scenarios_excluded": orphan_count, "issues": len(rows),
                      "hard_errors": len(hard), "report": str(report)}, ensure_ascii=False, indent=2))
    raise SystemExit(1 if hard else 0)


if __name__ == "__main__":
    main()
