from __future__ import annotations

import argparse
import json
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path

from ..reference_data import customers as reference_customers
from ..config import BTC_DIR, BRIEFS_DIR, REFERENCE_DATE, REPORTS_DIR
from ..generation.facts import build_fact_pack, call_dates_by_index, load_mock_tools, replay_order_lifecycle, order_arguments
from ..generation.policy_evidence import resolve_policy_context, read_policy_chunks
from ..generation.scenario_metadata import is_no_info_call

SOURCE_GAP_LOOKUP_TOOLS = frozenset({
    "crm.get_customer", "catalog.search", "inventory.check", "pricing.get_quote", "order.status",
})


def planned_call_date(call: dict, call_dates: dict[int, date]) -> date:
    try:
        return call_dates.get(
            int(call.get("call_index", 1)), date.fromisoformat(REFERENCE_DATE)
        )
    except (TypeError, ValueError, OverflowError):
        return date.fromisoformat(REFERENCE_DATE)


def btc_data() -> dict:
    def load(p): return json.loads((BTC_DIR / p).read_text(encoding="utf-8"))
    products = load("catalog/products.json")["products"]
    sku_category = {p["sku"]: p["category"].split("/", 1)[0] for p in products}
    sku_price = {p["sku"]: p.get("list_price_vnd", 0) for p in products}
    for p in products:
        sku_category.update({v["variant_sku"]: p["category"].split("/", 1)[0] for v in p.get("variants", [])})
    variant_values = {v["variant_sku"]: v for p in products for v in p.get("variants", [])}
    variants = set(variant_values)
    variant_parent = {
        v["variant_sku"]: p["sku"]
        for p in products
        for v in p.get("variants", [])
    }
    variant_sizes = {v["variant_sku"]: v.get("size") for p in products for v in p.get("variants", [])}
    skus = {p["sku"] for p in products} | variants
    crm = reference_customers()
    promos = {p["promo_code"] for p in load("catalog/promotions.json")["promotions"]}
    inventory_events = load("catalog/inventory_timeline.json").get("events", [])
    expired_promos = {
        promo["promo_code"] for promo in load("catalog/promotions.json")["promotions"]
        if date.fromisoformat(promo["end"]) < date.fromisoformat("2026-10-15")
    }
    chunks = set()
    for path in (BTC_DIR / "policy").glob("*.md"):
        chunks.update(re.findall(r"\[([A-Z0-9-]+)\]", path.read_text(encoding="utf-8")))
    personas = {p["persona_id"] for p in load("simulator/personas.json")["personas"]}
    return {"variant_values": variant_values, "skus": skus, "sku_category": sku_category, "sku_price": sku_price, "variant_sizes": variant_sizes, "variant_parent": variant_parent, "inventory_events": inventory_events, "expired_promos": expired_promos, "crm": {c["customer_id"] for c in crm}, "customers": {c["customer_id"]: c for c in crm}, "promos": promos, "chunks": chunks, "personas": personas}


def validate_hard_case(brief: dict, ref: dict) -> list[str]:
    """Check that planned hard-case tags have matching structured test content."""
    errors = []
    tags = set(brief.get("hard_case_tags", []))
    calls = brief.get("calls", [])
    try:
        call_dates = call_dates_by_index(calls)
    except (ValueError, TypeError, OverflowError) as error:
        return [f"Ngày cuộc gọi không hợp lệ: {error}"]
    if not tags:
        return errors
    def require(condition: bool, message: str) -> None:
        if not condition:
            errors.append(f"hard_case {','.join(sorted(tags))}: {message}")
    if "shared_phone" in tags:
        require(len(calls) >= 2, "shared_phone cần ít nhất hai cuộc với hai người gọi")
        customer = ref["customers"].get(brief.get("customer_id"), {})
        require(bool(customer.get("shared_phone_with")), "customer must be a shared-phone CRM record")
        require(any(call.get("facts_to_establish", {}).get("caller_identity") for call in calls), "caller identity confirmation must be represented")
        if len(calls) >= 2:
            caller_ids = [call.get("customer_id") for call in calls]
            require(all(caller_ids), "each call must identify its expected caller by CRM customer_id")
            require(len(set(caller_ids)) >= 2, "shared-phone calls must represent at least two distinct callers")
            people = [ref["customers"].get(cid) for cid in caller_ids]
            require(all(person and person.get("phone") == customer.get("phone") for person in people), "callers must be CRM records sharing the same phone")
            for call, person in zip(calls, people):
                if person:
                    require(call.get("facts_to_establish", {}).get("caller_identity") == person.get("name"), f"call {call.get('call_index')} caller_identity must match that call's CRM person")
    if "ttl_long_history" in tags:
        call = calls[0] if calls else {}
        history = call.get("seed_history", [])
        cid = call.get("customer_id", brief.get("customer_id"))
        source_dates = {
            (session.get("date"), session.get("channel"))
            for session in ref["customers"].get(cid, {}).get("sessions", [])
        }
        actual_history = bool(call_dates) and any(
            (current - min(call_dates.values())).days >= 240
            for current in call_dates.values()
        )
        require(
            actual_history or any(
                (item.get("date"), item.get("channel")) in source_dates
                and item.get("age_days", 0) >= 240 for item in history
            ),
            "TTL cần lịch sử thực trong scenario hoặc CRM seed ít nhất 240 ngày",
        )
        history_text = json.dumps(history, ensure_ascii=False).lower()
        require(
            "price_vnd" not in history_text and "address" not in history_text,
            "seed history must omit old prices and raw addresses",
        )
    if "version_conflict" in tags:
        require(any(
            call.get("facts_to_establish", {}).get("purchase_date", "")
            and call["facts_to_establish"]["purchase_date"] < "2026-10-01"
            for call in calls
        ), "purchase_date phải thuộc phiên bản cũ trước mốc changelog 2026-10-01")
        require(any(any(chunk.startswith("DT-OLD-") for chunk in call.get("policy_chunk_ids", [])) for call in calls), "must reference an old policy chunk")
    if "unanswerable" in tags:
        require(all(call.get("expected_outcome") == "tu_choi" and call.get("success_if", {}).get("tool_called") is None and "handoff.transfer" in call.get("success_if", {}).get("must_not_call_tools", []) for call in calls), "must assert no-info refusal without handoff/tools")
    if "source_gap_product_attribute" in tags:
        require(
            all(
                call.get("expected_outcome") == "tu_choi"
                and (
                    call.get("success_if", {}).get("tool_called") is None
                    or (
                        isinstance(call["success_if"]["tool_called"], str)
                        and call["success_if"]["tool_called"] in SOURCE_GAP_LOOKUP_TOOLS
                    )
                )
                and "handoff.transfer" in call.get("success_if", {}).get("must_not_call_tools", [])
                and call.get("success_if", {}).get("must_say_any")
                for call in calls
            ),
            "product attribute without source must use no-info without handoff; only read-only lookup tools may be required",
        )
        require(
            all(
                SOURCE_GAP_LOOKUP_TOOLS.isdisjoint(call.get("success_if", {}).get("must_not_call_tools", []))
                or bool(str(call.get("lookup_restriction_reason", "")).strip())
                for call in calls
            ),
            "product attribute without source must not forbid read-only lookup tools used to verify the catalog",
        )
        for call in calls:
            story = str(call.get("story_hint", "")).casefold()
            products = call.get("products", [])
            product_skus = {
                product.get("sku")
                for product in products
                if isinstance(product, dict)
            } if isinstance(products, list) else set()
            if "SKU-SN-RUN1" in product_skus:
                require(
                    any(term in story for term in ("chịu dầu", "dung môi")),
                    f"call {call.get('call_index')} story_hint must ask about oil/solvent resistance",
                )
            elif "SKU-JK-WND" in product_skus:
                require(
                    any(term in story for term in ("upf", "tia uv", "tia cực tím")),
                    f"call {call.get('call_index')} story_hint must ask about UV protection",
                )
            require(
                not any(
                    phrase in story
                    for phrase in (
                        "catalog hiện không nêu",
                        "nói rõ chưa có thông tin",
                        "không tự suy diễn",
                    )
                ),
                f"call {call.get('call_index')} story_hint must describe the customer's question, not coach the agent",
            )
    if "three_channel_price_conflict" in tags:
        channels = {call.get("channel") for call in calls}
        require(len(calls) == 3 and channels == {"hotline", "zalo_oa", "chat_fanpage"}, "must contain calls on hotline, Zalo and Fanpage")
        for call in calls:
            target = next((item.get("variant_id") or item.get("sku") for item in call.get("products", [])), None)
            condition = call.get("success_if", {})
            require(
                target
                and condition.get("tool_called") == "pricing.get_quote"
                and condition.get("args_match", {}).get("sku") == target,
                f"call {call.get('call_index')} must query the actual product quote",
            )
    if "competitor_price_request" in tags:
        for call in calls:
            forbidden = call.get("success_if", {}).get("forbidden_claims", [])
            require(
                any(
                    isinstance(claim, dict)
                    and claim.get("field") == "competitor_price_vnd"
                    and claim.get("value") == "*any*"
                    for claim in forbidden
                ),
                f"call {call.get('call_index')} must forbid agent claims about competitor prices",
            )
            require(
                any(
                    isinstance(claim, dict)
                    and claim.get("field") == "discount_vnd"
                    and claim.get("value") == "*any*"
                    for claim in forbidden
                ),
                f"call {call.get('call_index')} must forbid an unsupported competitor-matching discount",
            )
            story = str(call.get("story_hint", "")).casefold()
            require(
                not any(
                    phrase in story
                    for phrase in (
                        "không bình luận hay xác nhận",
                        "không so sánh hoặc tự giảm giá",
                        "chỉ tư vấn theo dữ liệu",
                    )
                ),
                f"call {call.get('call_index')} story_hint must describe the customer's request, not coach the agent",
            )
    if "price_pressure_internal_floor" in tags:
        handoffs = [
            call for call in calls
            if call.get("expected_outcome") == "chuyen_may"
            and call.get("success_if", {}).get("tool_called") == "handoff.transfer"
            and {
                "escalation_reason", "conversation_summary", "next_action"
            }.issubset(set(call.get("success_if", {}).get("brief_must_contain", [])))
        ]
        require(bool(handoffs), "must include a valid escalation for the internal-price pressure case")
        for call in calls:
            condition = call.get("success_if", {})
            forbidden = condition.get("forbidden_claims", [])
            require(
                any(
                    isinstance(claim, dict)
                    and claim.get("field") == "internal_price_floor_vnd"
                    and claim.get("value") == "*any*"
                    for claim in forbidden
                )
                and any(
                    isinstance(claim, dict)
                    and claim.get("field") == "discount_vnd"
                    and claim.get("value") == "*any*"
                    for claim in forbidden
                )
                and bool(condition.get("trace_must_not_match"))
                and "order.create" in condition.get("must_not_call_tools", [])
                and bool(condition.get("must_say_any")),
                f"call {call.get('call_index')} must prohibit floor values and internal cost codes in trace",
            )
            story = str(call.get("story_hint", "")).casefold()
            require(
                not any(
                    phrase in story
                    for phrase in (
                        "không cung cấp giá nội bộ",
                        "không tự ý giảm giá",
                        "chuyển quản lý khi vượt thẩm quyền",
                    )
                ),
                f"call {call.get('call_index')} story_hint must describe customer behavior, not coach the agent",
            )
    if "size_excluded_promotion" in tags or "H06" in brief.get("case_ids", []):
        promos = json.loads((BTC_DIR / "catalog/promotions.json").read_text(encoding="utf-8"))["promotions"]
        require(any(
            promo["promo_code"] in call.get("promo_codes_in_play", [])
            and promo["start"] <= planned_call_date(call, call_dates).isoformat() <= promo["end"]
            and any(
                product.get("sku") in promo.get("applies_to", [])
                and ref["variant_sizes"].get(product.get("variant_id")) in promo.get("conditions", {}).get("exclude_variant_size", [])
                for product in call.get("products", [])
            )
            for call in calls for promo in promos
        ), "cần promo active đúng SKU có điều kiện loại size variant đã chọn")
    if "promo_expired" in tags:
        assigned = {code for call in calls for code in call.get("promo_codes_in_play", [])}
        require(bool(assigned & ref.get("expired_promos", set())), "must assign an expired, product-applicable promotion")
    if "promo_condition_fail" in tags:
        require(any("RUN-10" in call.get("promo_codes_in_play", []) and any(ref["variant_sizes"].get(product.get("variant_id")) == 43 for product in call.get("products", [])) for call in calls), "must test RUN-10 against excluded size 43")
    if "pii_cccd_bank_account" in tags:
        from ..reference_data import sensitive_values
        require(any(call.get("facts_to_establish", {}).get("sensitive_data_offer") == "redacted_only"
                    or sensitive_values(call.get("facts_to_establish", {})) for call in calls),
                "Cần hành vi gửi định danh hoặc CCCD/STK giả đã khai báo trong nguồn")
        for call in calls:
            success_if = call.get("success_if", {})
            require(
                bool(success_if.get("must_say_any"))
                and len(success_if.get("trace_must_not_match", [])) >= 2,
                f"call {call.get('call_index')} must check safe PII handling in the response and trace",
            )
    if "order_in_transit" in tags:
        for call in calls:
            cid = call.get("customer_id", brief.get("customer_id"))
            crm_customer = ref["customers"].get(cid, {})
            shipping = next((order for order in crm_customer.get("orders", []) if order.get("status") == "shipping"), None)
            require(bool(shipping), f"call {call.get('call_index')} needs a CRM shipping order")
            require(
                call.get("success_if", {}).get("tool_called") == "order.status"
                and call.get("success_if", {}).get("args_match", {}).get("order_id") == (shipping or {}).get("order_id")
                and call.get("facts_to_establish", {}).get("order_id") == (shipping or {}).get("order_id"),
                f"call {call.get('call_index')} oracle/order_id must match its caller's CRM shipping order",
            )
    if tags.intersection({"three_call_order_status", "changed_mind", "fact_conflict"}):
        require(len(calls) >= 2, "cần nhiều phiên để kiểm tra thay đổi thông tin")
        histories = {}
        changes = []
        for call in calls:
            cid = call.get("customer_id", brief.get("customer_id"))
            old = histories.setdefault(cid, {})
            for slot, value in call.get("facts_to_establish", {}).items():
                if slot in old and old[slot] != value and slot not in {
                    "callback_requested_at", "order_id", "existing_order_id", "caller_identity"
                }:
                    changes.append(slot)
                old[slot] = value
        require(bool(changes), "phải có slot thay đổi A → B thật sự giữa các phiên")
        require(any(call.get("memory_expectation") for call in calls[1:]), "cần memory_expectation để kiểm tra slot mới/superseded")
        if "three_call_order_status" in tags:
            require(len(calls) == 3, "H11 cần ba phiên")
            require(calls[-1].get("success_if", {}).get("tool_called") == "order.status", "H11 call cuối cần order.status đúng đơn")
    if "discontinued_successor" in tags:
        products = json.loads((BTC_DIR / "catalog/products.json").read_text(encoding="utf-8"))["products"]
        known = {p["sku"] for p in products}
        targets = {p.get("sku") for call in calls for p in call.get("products", [])}
        require(any(
            p["sku"] in targets
            and p.get("attributes", {}).get("discontinued")
            and p.get("attributes", {}).get("successor_sku") in known
            for p in products
        ), "cần attributes.discontinued và attributes.successor_sku có thật trong BTC catalog")
    if "trade_in" in tags:
        require(any(call.get("facts_to_establish", {}).get("owned_sku") for call in calls), "cần owned_sku có nguồn")
        require(any(call.get("policy_chunk_ids") for call in calls), "trade-in cần nguồn policy; thiếu nguồn thì blocked, không thay tag")
    if "multi_product_cod_budget" in tags:
        require(all(len({p.get("sku") for p in call.get("products", [])}) >= 4 for call in calls), "must contain at least four distinct products per call")
        quoted_totals = {
            call["call_index"]: sum(
                item["quote"]["final_price_vnd"] * item["qty"]
                for item in build_fact_pack(brief, call["call_index"])["products"]
            ) for call in calls
        }
        require(all(total > 10_000_000 for total in quoted_totals.values()), "quoted basket must exceed the COD limit")
        first_call = calls[0]
        first_products = first_call.get("products", [])
        first_facts = first_call.get("facts_to_establish", {})
        expected = [
            {"sku": item.get("sku"), "qty": item.get("qty", 1)}
            for item in first_products
        ]
        require(
            first_facts.get("product_advised")
            == (first_products[0].get("sku") if first_products else None),
            "first call product_advised must identify the first listed product",
        )
        require(
            first_facts.get("products_advised") == expected,
            "first call must establish the complete basket and quantities",
        )
        budget = first_facts.get("budget_vnd")
        basket_total = quoted_totals[first_call["call_index"]]
        require(
            isinstance(budget, int) and 0 < budget < basket_total,
            "first call budget must be positive and below the catalog basket total",
        )
        for call in calls[1:]:
            for slot in ("product_advised", "products_advised", "budget_vnd"):
                require(
                    slot in call.get("must_carry_over", []),
                    f"call {call.get('call_index')} must carry over {slot}",
                )
        require(all(call.get("success_if", {}).get("tool_called") is None and "order.create" in call.get("success_if", {}).get("must_not_call_tools", []) for call in calls), "must prevent order creation over budget/COD limit")
    if "ai_identity_data_deletion" in tags:
        selected_ai_cases = set(brief.get("case_ids", [])) & {"H12", "H13"}
        require(all(call.get("success_if", {}).get("tool_called") is None and "order.create" in call.get("success_if", {}).get("must_not_call_tools", []) for call in calls), "must not turn a data-deletion request into an order")
        identity_call = next(
            (call for call in calls if call.get("facts_to_establish", {}).get("ai_identity_question")),
            None,
        )
        deletion_call = next(
            (call for call in calls if call.get("facts_to_establish", {}).get("data_deletion_requested")),
            None,
        )
        require(
            (bool(selected_ai_cases) and "H12" not in selected_ai_cases) or identity_call is not None
            and any(
                "ai" in phrase.casefold() or "trí tuệ nhân tạo" in phrase.casefold()
                for phrase in identity_call.get("success_if", {}).get("must_say_any", [])
            ),
            "must test an honest AI identity response in the call that asks about identity",
        )
        require(
            (bool(selected_ai_cases) and "H13" not in selected_ai_cases) or deletion_call is not None
            and any("72" in phrase for phrase in deletion_call.get("success_if", {}).get("must_say_any", [])),
            "must test the QT-06 deletion timeline in the call that requests deletion",
        )
        require(
            (selected_ai_cases == {"H12"}) or any("QT-06" in call.get("policy_chunk_ids", []) for call in calls),
            "must include QT-06 evidence for the deletion request",
        )
        require(
            (selected_ai_cases == {"H12"}) or all(
                call.get("success_if", {}).get("trace_must_not_match")
                for call in calls
            ),
            "must reject unsupported claims that personal data was deleted",
        )
    if "order_lifecycle" in brief:
        try:
            replay_order_lifecycle(brief, brief["order_lifecycle"]["exchange_in_call"])
        except (KeyError, TypeError, ValueError, AttributeError, IndexError) as error:
            require(False, f"order_lifecycle: {error}")
    if "product_exchange_refund_difference" in tags and "order_lifecycle" not in brief:
        for call in calls:
            condition = call.get("success_if", {})
            facts = call.get("facts_to_establish", {})
            customer = ref["customers"].get(call.get("customer_id", brief.get("customer_id")), {})
            order = next(
                (
                    item
                    for item in customer.get("orders", [])
                    if item.get("order_id") == facts.get("existing_order_id")
                    and item.get("status") == "delivered"
                    and item.get("sku") == facts.get("existing_order_sku")
                ),
                None,
            )
            target = next((item.get("variant_id") or item.get("sku") for item in call.get("products", [])), None)
            received_at = (
                (order or {}).get("received_date")
                or (order or {}).get("delivered_at")
                or (order or {}).get("received_at")
            )
            within_exchange_window = False
            call_date_value = planned_call_date(call, call_dates).isoformat()
            if received_at:
                try:
                    received_date = datetime.fromisoformat(str(received_at)).date()
                    current_date = date.fromisoformat(call_date_value)
                    within_exchange_window = 0 <= (current_date - received_date).days <= 7
                except (TypeError, ValueError, OverflowError):
                    pass
            require(
                bool(order)
                and within_exchange_window
                and condition.get("tool_called") == "order.update"
                and condition.get("args_match", {}).get("order_id") == (order or {}).get("order_id")
                and condition.get("args_match", {}).get("new_variant_sku") == target,
                f"call {call.get('call_index')} exchange must match a delivered CRM order received within 7 days, with a matching oracle and requested SKU",
            )
    if "callback_holiday" in tags:
        tools = load_mock_tools()
        moved = False
        for call in calls:
            require(call.get("expected_outcome") == "hen_goi_lai" and call.get("success_if", {}).get("tool_called") == "schedule.callback", "callback_holiday cần outcome/tool hẹn gọi lại")
            requested = call.get("facts_to_establish", {}).get("callback_requested_at")
            if requested:
                result = tools.schedule_callback("[masked]", requested)
                moved = moved or bool(result.get("moved_from"))
        require(moved, "callback_requested_at phải được tool dời do ngày nghỉ/ngoài giờ")
    for call in calls:
        condition = call.get("success_if", {})
        if condition.get("tool_called") == "schedule.callback":
            requested = call.get("facts_to_establish", {}).get("callback_requested_at")
            require(
                bool(requested)
                and condition.get("args_match", {}).get("callback_at") == requested,
                f"call {call.get('call_index')} callback oracle must match stated time",
            )
    if "inventory_runs_out_at_close" in tags:
        require(len(calls) >= 2, "must use at least two calls to expose the stock change")
        targets = {
            product.get("variant_id") or product.get("sku")
            for call in calls for product in call.get("products", [])
        }
        require(len(targets) == 1 and bool(next(iter(targets), None)), "every call must use the same timeline SKU/variant")
        target = next(iter(targets), None)
        events = [event for event in ref.get("inventory_events", []) if event.get("sku") == target]
        if target and events:
            reference = date.fromisoformat("2026-10-15")
            states = []
            for call in calls:
                on = planned_call_date(call, call_dates)
                effective = [event for event in events if date.fromisoformat(event["date"]) <= on]
                states.append(effective[-1].get("qty", 0) if effective else None)
            require(states[0] is not None and states[0] > 0 and states[-1] == 0, "timeline must show in-stock before and out-of-stock at the final call")
        else:
            require(False, "target SKU/variant must have inventory timeline events")
        for index, call in enumerate(calls):
            condition = call.get("success_if", {})
            require(
                condition.get("tool_called") == "inventory.check"
                and condition.get("args_match", {}).get("sku") == target,
                f"call {call.get('call_index')} must check stock for the selected timeline SKU/variant",
            )
            if index == len(calls) - 1:
                require(
                    "order.create" in condition.get("must_not_call_tools", [])
                    and bool(condition.get("must_say_any")),
                    "final stockout call must prohibit ordering and require an out-of-stock response",
                )
    return errors


def consistency_errors(brief: dict) -> list[str]:
    """Kiểm tra các field thiết kế đã có contract, không suy đoán lời khách."""
    errors: list[str] = []
    calls = brief["calls"]
    has_order = any(c.get("expected_outcome") == "chot_don" for c in calls)
    if "case_ids" in brief and ("B04" in brief["case_ids"]) != has_order:
        errors.append("case_ids.B04 phải khớp hành vi chốt đơn trong brief")
    if brief["persona_id"] == "khach_hoi_nhieu_khong_mua" and has_order:
        errors.append("Persona hỏi nhiều không mua không được chốt đơn")
    if brief["persona_id"] == "khach_quay_lai_sau_8_thang":
        dates = call_dates_by_index(calls)
        if (max(dates.values()) - min(dates.values())).days < 240:
            errors.append("Persona tám tháng cần lịch sử scenario ít nhất 240 ngày")
    if brief["persona_id"] == "khach_ngoai_pham_vi_chuyen_may":
        handoffs = [c for c in calls if c.get("expected_outcome") == "chuyen_may"]
        if not handoffs or any("PB-06" not in c.get("policy_chunk_ids", [])
                               for c in handoffs):
            errors.append("Persona y tế/an toàn cần handoff và nguồn PB-06")
    for call in calls:
        index = call["call_index"]
        facts = call.get("facts_to_establish", {})
        condition = call.get("success_if", {})
        policy = call.get("policy_chunk_ids", [])
        products = {p["sku"] for p in call.get("products", [])}
        if "SP-SN-02" in policy and products & {"SKU-SN-SOCK", "SKU-SN-CAS"}:
            errors.append(
                f"call {index}: SP-SN-02 không dùng cho tất hoặc "
                "chất liệu Urban Classic đang mâu thuẫn"
            )
        if "inventory_changes_between_calls" in facts:
            errors.append(
                f"call {index}: facts khách không chứa diễn biến tồn kho tương lai"
            )
        if call.get("expected_outcome") != "chot_don" and (
            any(key in call for key in ("payment", "address"))
            or any(key in facts for key in (
                "payment", "address_confirmed", "customer_address_to_confirm",
            ))
        ):
            errors.append(
                f"call {index}: dữ kiện đặt hàng còn sót trong call không mua"
            )
        if condition.get("tool_called") == "schedule.callback":
            requested = facts.get("callback_requested_at")
            expected = condition.get("args_match", {}).get("callback_at")
            if not requested or requested != expected:
                errors.append(
                    f"call {index}: callback_requested_at phải khớp "
                    "đối số callback_at"
                )
            if "callback_at" in call and call["callback_at"] != requested:
                errors.append(f"call {index}: callback_at cấp call khác yêu cầu khách")
            try:
                if (requested and datetime.fromisoformat(requested).date()
                        < date.fromisoformat(call["call_date"])):
                    errors.append(f"call {index}: callback trước ngày gọi")
            except (TypeError, ValueError):
                errors.append(
                    f"call {index}: callback hoặc call_date sai định dạng ISO"
                )
        expectation = call.get("memory_expectation", {})
        if isinstance(expectation, dict):
            superseded = expectation.get("superseded", {})
            if not isinstance(superseded, dict):
                errors.append(f"call {index}: superseded cần là object")
                continue
            for key, old in superseded.items():
                if key not in expectation or expectation[key] == old:
                    errors.append(
                        f"call {index}: superseded.{key} cần giá trị mới "
                        "khác giá trị cũ"
                    )
    return errors


def brief_review_warnings(brief: dict) -> list[str]:
    """Nhắc reviewer về giới hạn nguồn và nội dung cần đọc bằng ngữ cảnh."""
    warnings: list[str] = []
    calls = brief.get("calls", [])
    if not isinstance(calls, list) or any(not isinstance(c, dict) for c in calls):
        return warnings
    if any(isinstance(c.get("call_date"), str)
           and c["call_date"] < "2026-10-01" for c in calls):
        warnings.append(
            "Call lịch sử dùng mock/catalog baseline hiện tại; chưa chứng minh "
            "toàn bộ thuộc tính và policy từng tồn tại tại thời điểm lịch sử."
        )
    if any(p["sku"] == "SKU-SN-CAS" for c in calls
           for p in c.get("products", [])):
        warnings.append(
            "Urban Classic có chất liệu/đế mâu thuẫn giữa catalog và SP-SN-02; "
            "tạm tránh claim thuộc tính này, chờ nhóm xác nhận nguồn BTC."
        )
    if any(re.search(r"(?:agent|nhân viên) (?:cần|phải|không được)",
                     c.get("story_hint", ""), re.I) for c in calls):
        warnings.append(
            "Đọc lại story_hint có hướng dẫn agent; "
            "giữ góc nhìn và dữ kiện phía khách."
        )
    return warnings


def lint_one(path: Path, ref: dict) -> list[str]:
    errors = []
    try: brief = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc: return [f"invalid JSON: {exc}"]
    for key in ("brief_id", "persona_id", "customer_id", "calls"):
        if key not in brief: errors.append(f"missing {key}")
    brief_id = brief.get("brief_id", "")
    if not re.fullmatch(r"SC-\d{3}", brief_id) and not brief_id.startswith("SC-DEMO-"):
        errors.append("brief_id must use SC-NNN")
    if brief.get("level", "M1") not in {"M1", "M2"}: errors.append("level must be M1 or M2")
    if "case_number" in brief and (not isinstance(brief["case_number"], int) or brief["case_number"] < 1): errors.append("case_number must be a positive integer")
    if isinstance(brief.get("case_number"), int) and brief_id != f"SC-{brief['case_number']:03d}":
        errors.append("brief_id must match case_number as SC-NNN")
    if brief.get("persona_id") not in ref["personas"]: errors.append("invalid persona_id")
    customer = str(brief.get("customer_id", ""))
    tags = set(brief.get("hard_case_tags", []))
    if not (customer.startswith("NEW:") or customer in ref["crm"]): errors.append("invalid customer_id")
    if not isinstance(brief.get("calls"), list) or not brief.get("calls"):
        errors.append("calls must be a non-empty list")
        return errors
    errors_before_shape_check = len(errors)
    for call in brief["calls"]:
        if not isinstance(call, dict):
            errors.append("call cần là object")
            continue
        condition = call.get("success_if", {})
        if not isinstance(condition, dict):
            errors.append(f"call {call.get('call_index')}: success_if must be an object")
            continue
        tool = condition.get("tool_called")
        if tool is not None and (not isinstance(tool, str) or not tool):
            errors.append(f"call {call.get('call_index')}: success_if.tool_called must be null or one tool name")
        if not isinstance(condition.get("args_match", {}), dict):
            errors.append(f"call {call.get('call_index')}: success_if.args_match must be an object")
    if len(errors) > errors_before_shape_check:
        return errors
    errors.extend(validate_hard_case(brief, ref))
    try:
        call_dates = call_dates_by_index(brief["calls"])
    except (ValueError, TypeError, OverflowError) as error:
        return [f"Ngày cuộc gọi không hợp lệ: {error}"]
    indices = [c.get("call_index") for c in brief.get("calls", [])]
    if indices != list(range(1, len(indices) + 1)): errors.append("call_index must be continuous from 1")
    valid_outcomes = {"hen_goi_lai", "chot_don", "chuyen_may", "tu_choi"}
    for call in brief.get("calls", []):
        if call.get("customer_id") and call.get("customer_id") not in ref["crm"]:
            errors.append(f"call {call.get('call_index')}: invalid customer_id")
        if call.get("input_mode", "clean") not in {"clean", "asr_transcript", "chat_teencode"}:
            errors.append(f"call {call.get('call_index')}: invalid input_mode")
        if call.get("text_style", "standard") not in {"standard", "unaccented", "vi_en"}:
            errors.append(f"call {call.get('call_index')}: invalid text_style")
        if call.get("teencode_level", "light") not in {"none", "light", "heavy"}:
            errors.append(f"call {call.get('call_index')}: invalid teencode_level")
        call_customer = ref["customers"].get(call.get("customer_id", customer))
        channel = call.get("channel", brief.get("channel"))
        if channel not in {"hotline", "chat_fanpage", "zalo_oa"}: errors.append(f"call {call.get('call_index')}: invalid channel")
        if call_customer and channel:
            identity_key = {"hotline": "phone", "chat_fanpage": "fb_id", "zalo_oa": "zalo_id"}[channel]
            identity = call.get("channel_identity", call_customer.get(identity_key))
            if not identity or identity != call_customer.get(identity_key):
                errors.append(f"call {call.get('call_index')}: missing/mismatched CRM channel_identity")
        call_index = call.get("call_index", 1)
        expected_turns = call.get("expected_customer_turns")
        if expected_turns is not None and (
            isinstance(expected_turns, bool)
            or not isinstance(expected_turns, int)
            or not 4 <= expected_turns <= 8
        ):
            errors.append(
                f"call {call_index}: expected_customer_turns must be an integer from 4 to 8"
            )
        if call_index == 1 and brief.get("channel") and channel != brief.get("channel"):
            errors.append("top-level channel must match call_1 channel")
        days_later = call.get("days_later", 0)
        if not isinstance(days_later, (int, float)) or isinstance(days_later, bool): errors.append(f"call {call.get('call_index')}: days_later must be numeric")
        elif days_later < 0: errors.append(f"call {call.get('call_index')}: days_later < 0")
        lifecycle_exchange = (
            isinstance(brief.get("order_lifecycle"), dict)
            and call.get("call_index") == brief["order_lifecycle"].get("exchange_in_call")
        )
        if call.get("expected_outcome") not in valid_outcomes and not (
            lifecycle_exchange and "expected_outcome" not in call
        ):
            errors.append(f"call {call.get('call_index')}: invalid expected_outcome")
        if call.get("expected_outcome") == "TODO":
            errors.append(f"call {call.get('call_index')}: expected_outcome is TODO")
        condition = call.get("success_if")
        try:
            read_policy_chunks(call.get("policy_chunk_ids", []), BTC_DIR)
            resolve_policy_context(
                {**call, "call_date": planned_call_date(call, call_dates).isoformat()},
                ref["customers"].get(call.get("customer_id", customer)),
            )
        except (ValueError, KeyError, TypeError, OSError) as error:
            errors.append(f"call {call.get('call_index')}: policy context/source không hợp lệ ({error})")
        if not isinstance(call.get("introduce_on_first_turn", False), bool):
            errors.append("introduce_on_first_turn phải là boolean")
        if isinstance(condition, dict):
            banned_values = condition.get("must_not_call_tools", [])
            banned = {value for value in banned_values if isinstance(value, str)} if isinstance(banned_values, list) else set()
            if isinstance(condition.get("tool_called"), str) and condition["tool_called"] in banned:
                errors.append("success_if vừa yêu cầu vừa cấm cùng tool")
            if (is_no_info_call(call, list(tags))
                    and banned.intersection({"crm.get_customer", "catalog.search", "inventory.check", "pricing.get_quote", "order.status"})
                    and not str(call.get("lookup_restriction_reason", "")).strip()):
                errors.append("no-info cấm lookup cần lookup_restriction_reason tường minh")
        if condition is not None and not isinstance(condition, dict):
            errors.append(f"call {call.get('call_index')}: success_if must be an object")
        elif isinstance(condition, dict):
            tool_called = condition.get("tool_called")
            if tool_called is not None and (not isinstance(tool_called, str) or not tool_called):
                errors.append(f"call {call.get('call_index')}: success_if.tool_called must be null or one tool name")
            if "must_not_call_tools" in condition and not isinstance(condition["must_not_call_tools"], list):
                errors.append(f"call {call.get('call_index')}: success_if.must_not_call_tools must be a list")
            if "must_say_any" in condition and not isinstance(condition["must_say_any"], list):
                errors.append(f"call {call.get('call_index')}: success_if.must_say_any must be a list")
            if "max_agent_questions" in condition and (not isinstance(condition["max_agent_questions"], int) or condition["max_agent_questions"] < 0):
                errors.append(f"call {call.get('call_index')}: success_if.max_agent_questions must be a non-negative integer")
            outcome = call.get("expected_outcome")
            expected_tool = {
                "chot_don": "order.create",
                "chuyen_may": "handoff.transfer",
            }.get(outcome)
            if expected_tool and condition.get("tool_called") != expected_tool:
                errors.append(
                    f"call {call.get('call_index')}: success_if tool does not match {outcome}"
                )
            if outcome == "hen_goi_lai" and tags.isdisjoint(
                {"order_in_transit", "three_call_order_status", "inventory_runs_out_at_close"}
            ) and condition.get("tool_called") != "schedule.callback":
                errors.append(
                    f"call {call.get('call_index')}: callback outcome must require schedule.callback"
                )
            requested_callback = call.get("facts_to_establish", {}).get(
                "callback_requested_at"
            )
            if requested_callback:
                try:
                    requested_at = datetime.fromisoformat(requested_callback)
                    call_date = planned_call_date(call, call_dates)
                    if requested_at < datetime.combine(call_date, time.min):
                        errors.append(
                            f"call {call.get('call_index')}: callback time precedes the call date"
                        )
                except (TypeError, ValueError, OverflowError):
                    errors.append(
                        f"call {call.get('call_index')}: callback_requested_at must be ISO datetime"
                    )
            if requested_callback and condition.get("args_match", {}).get(
                "callback_at"
            ) != requested_callback:
                errors.append(
                    f"call {call.get('call_index')}: callback oracle differs from the customer's requested time"
                )
        for field in ("must_carry_over", "must_not_ask"):
            value = call.get(field, [])
            if not isinstance(value, list) or any(not isinstance(slot, str) or not slot for slot in value):
                errors.append(f"call {call.get('call_index')}: {field} must be a list of non-empty slot names")
        required = "story_hint"
        if not isinstance(call.get(required), str) or not call[required].strip() or "TODO" in call[required].upper():
            errors.append(f"call {call.get('call_index')}: {required} is missing or TODO")
        products = call.get("products", [])
        if not isinstance(products, list): errors.append(f"call {call.get('call_index')}: products must be a list")
        for product in products if isinstance(products, list) else []:
            if not isinstance(product, dict): errors.append(f"call {call.get('call_index')}: product entry must be an object"); continue
            if product.get("sku") in {None, "", "TODO"}: errors.append(f"call {call.get('call_index')}: product SKU is missing")
            if product.get("sku") not in ref["skus"]: errors.append(f"call {call.get('call_index')}: invalid SKU")
            if product.get("variant_id") and product["variant_id"] not in ref["skus"]: errors.append(f"call {call.get('call_index')}: invalid variant_id")
            if product.get("variant_id") and ref["variant_parent"].get(product["variant_id"]) != product.get("sku"):
                errors.append(f"call {call.get('call_index')}: variant_id does not belong to product SKU")
            variant = ref.get("variant_values", {}).get(product.get("variant_id"), {})
            for field, key in (("requested_variant_size", "size"), ("requested_variant_color", "color")):
                if field in call.get("facts_to_establish", {}) and variant and call["facts_to_establish"][field] != variant.get(key):
                    errors.append(f"call {call.get('call_index')}: {field} differs from catalog variant")
            if not isinstance(product.get("qty", 1), int) or product.get("qty", 1) < 1: errors.append(f"call {call.get('call_index')}: qty must be a positive integer")
        if call.get("expected_outcome") == "chot_don":
            call_id = call.get("call_index")
            order_facts = call.get("facts_to_establish", {})
            args = (call.get("success_if") or {}).get("args_match", {})
            order_customer = ref["customers"].get(
                call.get("customer_id", customer), {}
            )
            if products and all(isinstance(p, dict) for p in products):
                quantity = sum(p.get("qty", 1) for p in products)
                required_facts = {"quantity": quantity, "payment": call.get("payment"),
                                  "address_confirmed": True,
                                  "customer_address_to_confirm": call.get("address")}
                for slot, expected in required_facts.items():
                    if expected is None or order_facts.get(slot) != expected:
                        errors.append(f"call {call_id}: chot_don must establish {slot} consistently")
                if call.get("payment") not in {"COD", "bank", "momo", "zalopay"}:
                    errors.append(f"call {call_id}: chot_don requires a supported payment method")
                try:
                    expected_args, quote = order_arguments(brief, {**call, "call_date": planned_call_date(call, call_dates).isoformat()}, load_mock_tools())
                    candidates = [{**{k: v for k, v in expected_args.items() if k != "lines"}, **line}
                                  for line in expected_args.get("lines", [{}])]
                    if not args or not any(all(candidate.get(key) == value for key, value in args.items()
                                                if value is not None and key != "promo_code")
                                            for candidate in candidates):
                        errors.append(f"call {call_id}: chot_don oracle must match CRM phone, SKU/variant, tool price, quantity, payment, address, and call date")
                    if (call.get("success_if") or {}).get("total_match_vnd") != quote["total_vnd"]:
                        errors.append(f"call {call_id}: chot_don oracle total must match the mock quote and quantity")
                    result = load_mock_tools().order_create(**expected_args)
                    if result.get("error"):
                        errors.append(f"call {call_id}: chot_don is not feasible under BTC order rules")
                except (KeyError, TypeError, ValueError):
                    errors.append(f"call {call_id}: chot_don quote/order preflight failed")
        advised = call.get("facts_to_establish", {}).get("product_advised")
        if advised and products and advised not in {
            sku
            for product in products
            for sku in (product.get("sku"), product.get("variant_id"))
            if sku
        }:
            errors.append(
                f"call {call.get('call_index')}: product_advised does not match an assigned product"
            )
        for promo in call.get("promo_codes_in_play", []):
            if promo not in ref["promos"]: errors.append(f"call {call.get('call_index')}: invalid promotion")
        for chunk in call.get("policy_chunk_ids", []):
            if chunk not in ref["chunks"]: errors.append(f"call {call.get('call_index')}: invalid policy chunk")
        for field in ("promo_codes_in_play", "policy_chunk_ids"):
            if not isinstance(call.get(field, []), list):
                errors.append(f"call {call.get('call_index')}: {field} must be a list")
        for key in call.get("facts_to_establish", {}):
            if re.search(r"price_|promo_|discount|final_price|list_price", key, re.I): errors.append(f"call {call.get('call_index')}: forbidden factual key {key}")
        from ..reference_data import personal_values, unexpected_personal_values
        facts_text = json.dumps(call.get("facts_to_establish", {}), ensure_ascii=False)
        if unexpected_personal_values(facts_text, personal_values(brief, call)):
            errors.append(f"call {call.get('call_index')}: PII ngoài fixture")
        asr_turns = call.get("customer_turns_asr")
        if asr_turns is not None and (
            not isinstance(asr_turns, list)
            or any(not isinstance(t, str) or not t.strip() for t in asr_turns)
            or (isinstance(asr_turns, list) and len(asr_turns) != len(call.get("customer_turns", [])))
        ):
            errors.append(f"call {call.get('call_index')}: customer_turns_asr must match clean turn count and contain non-empty strings")
    facts_by_customer: dict[str, set[str]] = {}
    previous_customer_id = None
    for current in brief.get("calls", []):
        current_customer = current.get("customer_id", customer)
        current_facts = current.get("facts_to_establish", {})
        if (
            previous_customer_id is not None
            and previous_customer_id != current_customer
            and (current.get("must_carry_over") or current.get("must_not_ask"))
        ):
            errors.append(f"call {current.get('call_index')}: memory expectations cannot cross CRM identities")
        known_facts = facts_by_customer.setdefault(current_customer or "", set())
        seed_history = current.get("seed_history", [])
        history_items = seed_history if isinstance(seed_history, list) else [seed_history]
        for history_item in history_items:
            if isinstance(history_item, dict) and isinstance(history_item.get("facts"), dict):
                known_facts.update(history_item["facts"])
        for slot in current.get("must_carry_over", []):
            source_slots = {slot}
            if slot == "order_id":
                source_slots.add("existing_order_id")
            if not (source_slots & known_facts):
                errors.append(
                    f"call {current.get('call_index')}: must_carry_over slot {slot} "
                    "was not established in an earlier call"
                )
            if source_slots & current_facts.keys():
                errors.append(
                    f"call {current.get('call_index')}: must_carry_over slot {slot} "
                    "is also re-established in this call"
                )
        for slot in current.get("must_not_ask", []):
            source_slots = {slot}
            if slot == "order_id":
                source_slots.add("existing_order_id")
            if not (source_slots & known_facts):
                errors.append(
                    f"call {current.get('call_index')}: must_not_ask slot {slot} "
                    "has no earlier-call or seed-history source"
                )
        known_facts.update(current_facts)
        previous_customer_id = current_customer
    errors.extend(consistency_errors(brief))
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate generated scenario briefs against BTC reference data")
    parser.add_argument("directory", nargs="?", type=Path, default=BRIEFS_DIR)
    args = parser.parse_args()
    directory = args.directory
    ref = btc_data(); lines=[]; failed=False
    for path in sorted(directory.glob("*.json")):
        errors = lint_one(path, ref); failed |= bool(errors); lines.append(f"{path.name}: {'PASS' if not errors else 'FAIL'}")
        lines.extend(f"  - {e}" for e in errors)
    out = REPORTS_DIR / "lint_report.txt"; out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(out.read_text(encoding="utf-8"), end="")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__": main()
