from __future__ import annotations

import argparse
import importlib.util
import json
import re
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

from ..reference_data import customers as reference_customers
from ..config import BTC_DIR, EVAL_DIR, FACT_PACKS_DIR, REFERENCE_DATE
from .policy_evidence import (
    callback_discrepancies, discrepancy, public_policy_text, public_projection, read_policy_chunks,
    resolve_policy_evidence,
)


def load_mock_tools() -> ModuleType:
    path = EVAL_DIR / "mock_tools.py"
    spec = importlib.util.spec_from_file_location("btc_mock_tools_data_gen", path)
    if spec is None or spec.loader is None: raise RuntimeError(f"Cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    # Biên dịch trong bộ nhớ để loader không ghi __pycache__ vào data/ chỉ đọc.
    exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
    module.CRM = reference_customers()
    return module


def load(relative: str): return json.loads((BTC_DIR / relative).read_text(encoding="utf-8"))


def calls_by_index(brief: dict) -> dict[int, dict]:
    dates = call_dates_by_index(brief["calls"])
    return {
        int(call["call_index"]): {
            **call,
            "call_date": dates[int(call["call_index"])].isoformat(),
        }
        for call in brief["calls"]
    }


def call_dates_by_index(calls: list[dict[str, Any]]) -> dict[int, date]:
    """Tính ngày từng cuộc theo call_date tường minh hoặc days_later cộng dồn."""
    previous = date.fromisoformat(REFERENCE_DATE)
    result = {}
    indexed_calls = []
    for call in calls:
        if type(call.get("call_index")) is not int or call["call_index"] < 1:
            raise ValueError("call_index cần số nguyên dương")
        indexed_calls.append((call["call_index"], call))
    for call_index, call in sorted(indexed_calls, key=lambda item: item[0]):
        if call_index in result:
            raise ValueError("call_index bị trùng")
        days_later = call.get("days_later", 0)
        if type(days_later) is not int or days_later < 0:
            raise ValueError("days_later cần số nguyên không âm")
        current = (date.fromisoformat(call["call_date"]) if call.get("call_date")
                   else previous + timedelta(days=days_later))
        if result and current < previous:
            raise ValueError("call_date đi ngược thời gian")
        result[call_index] = current
        previous = current
    return result


def extract_policy_chunks(chunk_ids: list[str]) -> list[dict[str, Any]]:
    """Giữ API đọc cũ, chỉ trả văn bản công khai và metadata hạn chế."""
    return [{**chunk, "text": public_policy_text(chunk)}
            for chunk in read_policy_chunks(chunk_ids, BTC_DIR)]


def pricing_address_for_call(call: dict, customer: dict | None) -> str | None:
    """Use an explicit address when present; otherwise adapt CRM region for mock_tools.

    The reference tool accepts free-form addresses and derives its region from
    city names. CRM has a normalized region field, so use a deterministic
    representative recognized by that tool without persisting it as customer data.
    """
    address = call.get("address")
    if address:
        return address
    region = (customer or {}).get("region")
    return {"bac": "Hà Nội", "trung": "Đà Nẵng", "nam": "Hồ Chí Minh"}.get(region)


def promotion_evidence(codes: list[str], sku: str, quote: dict, on: str) -> list[dict[str, Any]]:
    """Describe requested promotions using mock quote output and BTC promo dates."""
    promos = {p["promo_code"]: p for p in load("catalog/promotions.json").get("promotions", [])}
    applied = {p["promo_code"] for p in quote.get("applied_promos", [])}
    expired = set(quote.get("expired_promos", []))
    ineligible = {p["promo_code"]: p.get("reason") for p in quote.get("ineligible_promos", [])}
    not_selected = set(quote.get("not_applied_exclusive", []))
    products = {p["sku"]: p for p in load("catalog/products.json").get("products", [])}
    product = next((p for p in products.values() if p["sku"] == sku or any(v["variant_sku"] == sku for v in p.get("variants", []))), None)
    result = []
    for code in codes:
        promo = promos.get(code)
        if not promo:
            result.append({"promo_code": code, "status": "unknown", "active": None, "eligible": None})
            continue
        if code in applied:
            status, eligible, reason = "applied", True, None
        elif code in expired:
            status, eligible, reason = "expired", False, "expired"
        elif code in ineligible:
            status, eligible, reason = "ineligible", False, ineligible[code]
        elif on < promo["start"]:
            status, eligible, reason = "not_started", False, "not_started"
        elif on > promo["end"]:
            status, eligible, reason = "expired", False, "expired"
        elif code in not_selected:
            status, eligible, reason = "eligible_not_selected", True, "exclusive_promo_selection"
        else:
            targets = promo.get("applies_to", [])
            matches = (
                "*" in targets
                or (product and product["sku"] in targets)
                or any(product and t.startswith("category:") and product["category"].startswith(t.split(":", 1)[1]) for t in targets)
            )
            status, eligible, reason = ("eligible_not_selected", True, None) if matches else ("not_applicable", False, "product")
        result.append({
            "promo_code": code,
            "status": status,
            "active": promo["start"] <= on <= promo["end"],
            "eligible": eligible,
            "reason": reason,
        })
    return result


def _build_call_fact_pack(brief: dict, call: dict, tools: ModuleType) -> dict[str, Any]:
    """Dựng snapshot của một call từ mock riêng của scenario."""
    call_index = call["call_index"]
    crm = reference_customers()
    customer_id = call.get("customer_id", brief.get("customer_id"))
    customer = next((c for c in crm if c["customer_id"] == customer_id), None)
    # customer_id là ground truth của người gọi, không phải bằng chứng đã resolve.
    channel = call.get("channel", brief.get("channel"))
    identity_key = {
        "hotline": "phone", "zalo_oa": "zalo_id", "chat_fanpage": "fb_id",
    }.get(channel, "phone")
    identity = call.get("channel_identity") or (customer or {}).get(identity_key)
    customer_lookup = tools.crm_get_customer(**{identity_key: identity})
    safe_crm = {
        k: v for k, v in customer_lookup.items()
        if k not in {"phone", "identities", "candidates", "orders", "sessions"}
    }
    if customer_lookup.get("ambiguous"):
        safe_crm["candidates"] = [
            {key: candidate.get(key) for key in ("customer_id", "name", "honorific")}
            for candidate in customer_lookup.get("candidates", [])
        ]
    if (
        customer
        and customer_lookup.get("customer_id") == customer_id
        and customer.get("region")
    ):
        safe_crm["region"] = customer["region"]
    if customer_lookup.get("orders"):
        safe_crm["orders"] = [{k: v for k, v in order.items() if k not in {"address", "customer_phone", "tracking"}} for order in customer_lookup["orders"]]
    if customer_lookup.get("sessions"):
        safe_crm["sessions"] = [{k: v for k, v in session.items() if k not in {"summary", "address", "phone"}} for session in customer_lookup["sessions"]]
    products = load("catalog/products.json")["products"]; by_sku = {p["sku"]: p for p in products}
    product_facts=[]
    requested_products = call.get("products", [])
    order_quote = None
    if len(requested_products) > 1 or any(p.get("qty", 1) > 1 for p in requested_products):
        order_quote = tools.pricing_quote_order(
            [{"sku": p.get("variant_id") or p["sku"], "qty": p.get("qty", 1)}
             for p in requested_products], on=call["call_date"],
            customer_phone=(customer or {}).get("phone"),
            address=pricing_address_for_call(call, customer),
        )
        if order_quote.get("error"):
            raise ValueError("Không dựng được báo giá cấp đơn từ mock BTC")
    basket_skus = [p.get("variant_id") or p["sku"] for p in requested_products]
    pricing_address = pricing_address_for_call(call, customer)
    for product_index, product in enumerate(requested_products):
        sku = product["variant_id"] if product.get("variant_id") else product["sku"]
        variant = tools._parent(sku)[1] or {}
        catalog_result = tools.catalog_search(sku=sku, include_discontinued=True)
        inventory = tools.inventory_check(sku=sku, on=call["call_date"])
        quote = tools.pricing_get_quote(
            sku=sku, on=call["call_date"], qty=product.get("qty", 1),
            customer_phone=(customer or {}).get("phone"), address=pricing_address,
            basket_skus=[item for i, item in enumerate(basket_skus) if i != product_index],
        )
        if order_quote:
            units = [unit for unit in order_quote["units"] if unit["line"] == product_index]
            prices = [unit["final_price_vnd"] for unit in units]
            quote.update(
                final_price_vnd=prices[0] if len(set(prices)) == 1 else None,
                unit_prices_vnd=prices,
                line_total_vnd=sum(prices),
                applied_promos=list({promo["promo_code"]: promo for unit in units
                                     for promo in unit["applied_promos"]}.values()),
            )
        product_facts.append({
            "requested_sku": product["sku"], "sku": sku, "variant_id": product.get("variant_id"), "qty": product.get("qty", 1),
            "size": variant.get("size"), "color": variant.get("color"),
            "catalog": catalog_result,
            "quote": public_projection(quote, call["call_date"], BTC_DIR),
            "inventory": inventory,
            "promotion_evidence": promotion_evidence(
                list(dict.fromkeys([
                    *call.get("promo_codes_in_play", []),
                    *(p["promo_code"] for p in quote.get("applied_promos", [])),
                    *quote.get("expired_promos", []),
                    *(p["promo_code"] for p in quote.get("ineligible_promos", [])),
                    *quote.get("not_applied_exclusive", []),
                ])),
                sku, quote, call["call_date"],
            ),
            "source": {"catalog": "data/eval_btc/mock_tools.py:catalog_search + catalog/products.json", "quote": "data/eval_btc/mock_tools.py:pricing_get_quote", "inventory": "data/eval_btc/mock_tools.py:inventory_check"},
        })
    policy_call = call
    lifecycle = brief.get("order_lifecycle", {})
    if call_index == lifecycle.get("exchange_in_call"):
        purchase = calls_by_index(brief)[lifecycle["created_in_call"]]
        policy_call = {**call, "policy_context": {
            "source": "scenario_fixture", "order_date": purchase["call_date"],
            "received_date": lifecycle["received_date"],
        }}
    policy = resolve_policy_evidence(policy_call, customer, BTC_DIR)
    creates_order = call.get("success_if", {}).get("tool_called") == "order.create"
    if creates_order and policy["policy_context"].get("order_date"):
        transaction_call = {key: value for key, value in call.items() if key != "policy_context"}
        transaction_call["facts_to_establish"] = {
            key: value for key, value in call.get("facts_to_establish", {}).items()
            if key != "purchase_date"
        }
        transaction_call["policy_chunk_ids"] = [
            code.replace("DT-OLD-", "DT-") for code in call.get("policy_chunk_ids", [])
        ]
        policy["transaction_policy"] = resolve_policy_evidence(transaction_call, customer, BTC_DIR)
        policy["discrepancies"].extend(policy["transaction_policy"]["discrepancies"])
    warranty_sources = {}
    for item in product_facts:
        product = by_sku[item["requested_sku"]]
        months = product.get("attributes", {}).get("warranty_months")
        if months is not None:
            warranty_sources[item["sku"]] = "catalog:attributes.warranty_months"
            order_date = None if creates_order else policy["policy_context"].get("order_date")
            if product.get("brand") in {"Karofi", "Kangaroo"} and order_date:
                change = read_policy_chunks(["CL-04"], BTC_DIR)[0]
                match = re.search(r"(\d+)\s*→\s*(\d+)\s*tháng", change["text"])
                cutoff = re.search(r"từ (\d{2})/(\d{2})/(\d{4})", change["text"])
                if not match or not cutoff:
                    raise ValueError("Không đọc được mốc quyền bảo hành CL-04")
                if order_date < f"{cutoff[3]}-{cutoff[2]}-{cutoff[1]}":
                    months = int(match[1])
                    warranty_sources[item["sku"]] = change["source"]
            item["warranty_months"] = months
    policy["policy_fact_sources"]["warranty_by_sku"] = warranty_sources
    if len(product_facts) == 1 and product_facts[0]["sku"] in warranty_sources:
        policy["policy_fact_sources"]["warranty_months"] = warranty_sources[product_facts[0]["sku"]]
    callback = None
    requested_callback = call.get("facts_to_establish", {}).get("callback_requested_at")
    if requested_callback:
        result = tools.schedule_callback((customer or {}).get("phone", "[masked]"), requested_callback)
        callback = {key: value for key, value in result.items() if key != "customer_phone"}
        policy["discrepancies"].extend(callback_discrepancies(
            requested_callback, callback["callback_at"], BTC_DIR
        ))
    return {
        "brief_id": brief["brief_id"], "call_index": call_index, "call_date": call["call_date"],
        "reference_date": REFERENCE_DATE, "persona_id": brief["persona_id"], "channel": call.get("channel", brief.get("channel")),
        "customer": {"customer_id": customer_id, "name": customer.get("name") if customer else brief.get("customer_name"), "honorific": customer.get("honorific") if customer else brief.get("honorific"), "region": (customer or {}).get("region"), "crm": safe_crm},
        "customer_facts": call.get("facts_to_establish", {}), "products": product_facts,
        **policy,
        "requested_policy_chunk_ids": call.get("policy_chunk_ids", []),
        "callback": callback,
        **({"order_quote": public_projection(order_quote, call["call_date"], BTC_DIR)} if order_quote else {}),
        "promo_codes_in_play": call.get("promo_codes_in_play", []),
        "sources": {"crm": "eval.mock_tools.crm_get_customer + catalog/crm_seed.json", "policy": "data/policy/*.md"},
        **({"order_lifecycle": replay_order_lifecycle(brief, call_index)} if "order_lifecycle" in brief else {}),
    }


def order_arguments(brief: dict, call: dict, tools: ModuleType) -> tuple[dict, dict]:
    """Dựng args tạo đơn từ quote BTC, oracle chỉ dùng để đối chiếu."""
    caller = next((c for c in reference_customers()
                   if c["customer_id"] == call.get("customer_id", brief.get("customer_id"))), {})
    products = call.get("products", [])
    if not products or any(type(p.get("qty", 1)) is not int or p.get("qty", 1) <= 0 for p in products):
        raise ValueError("Đơn cần sản phẩm và số lượng nguyên dương")
    lines = [{"sku": p.get("variant_id") or p["sku"], "qty": p.get("qty", 1)} for p in products]
    quote = tools.pricing_quote_order(
        lines, on=call["call_date"], customer_phone=caller.get("phone"), address=call.get("address"),
    )
    if quote.get("error"):
        raise ValueError("Mock từ chối báo giá cấp đơn")
    args = {"customer_phone": caller.get("phone"), "payment": call.get("payment", "COD"),
            "address": call.get("address"), "on": call["call_date"]}
    if len(lines) == 1 and len({u["final_price_vnd"] for u in quote["units"]}) == 1:
        args.update(sku=lines[0]["sku"], qty=lines[0]["qty"], price_vnd=quote["units"][0]["final_price_vnd"])
    else:
        args["lines"] = [{"sku": unit["sku"], "qty": 1, "price_vnd": unit["final_price_vnd"]}
                         for unit in quote["units"]]
    return args, quote


def build_fact_packs(brief: dict, through: int | None = None) -> dict[int, dict]:
    """Replay theo thứ tự call, giữ usage/đơn trong scenario và cô lập giữa scenario."""
    tools = load_mock_tools()
    customers = {c["customer_id"]: c for c in reference_customers()}
    result = {}
    for index, call in sorted(calls_by_index(brief).items()):
        if through is not None and index > through:
            break
        pack = _build_call_fact_pack(brief, call, tools)
        actions = []
        condition = call.get("success_if", {})
        tool = condition.get("tool_called")
        customer = customers.get(call.get("customer_id", brief.get("customer_id")), {})
        if tool == "order.create":
            args, quote = order_arguments(brief, call, tools)
            expected = condition.get("args_match", {})
            candidates = [{**{k: v for k, v in args.items() if k != "lines"}, **line}
                          for line in args.get("lines", [{}])]
            if expected and not any(all(candidate.get(key) == value for key, value in expected.items()
                                        if value is not None and key != "promo_code")
                                    for candidate in candidates):
                pack["discrepancies"].append(discrepancy(
                    "ORACLE_CONTEXT_MISMATCH", "Oracle khác người gọi, dòng hàng hoặc quote hiện hành.",
                    ["brief.success_if.args_match", "eval.mock_tools.pricing_quote_order"], blocking=True,
                ))
            response = tools.order_create(**args)
            actions.append({"name": tool, "args": public_projection(args, call["call_date"], BTC_DIR),
                            "result": public_projection(response, call["call_date"], BTC_DIR)})
            if response.get("error"):
                pack["discrepancies"].append(discrepancy(
                    "MOCK_ORDER_REJECTED", f"Oracle tạo đơn bị mock từ chối ({response['error']}).",
                    ["eval.mock_tools.order_create", "brief.success_if"], blocking=True,
                ))
            if args["payment"] == "COD" and response.get("total_vnd") == 10_000_000:
                pack["discrepancies"].append(discrepancy(
                    "COD_BOUNDARY", "Mock chấp nhận COD đúng ngưỡng, văn bản VC-03 nói dưới ngưỡng.",
                    ["eval.mock_tools.order_create", "policy:VC-03", "policy:QT-01"],
                ))
        elif tool == "schedule.callback" and pack.get("callback"):
            actions.append({"name": tool, "result": pack["callback"]})
        elif tool == "order.update" and "order_lifecycle" not in brief:
            pack["discrepancies"].append(discrepancy(
                "UNSUPPORTED_ORDER_UPDATE", "Cần lifecycle có nguồn để replay đúng yêu cầu đổi/trả.",
                ["brief.success_if", "eval.mock_tools.order_update"], blocking=True,
            ))
        pack["reference_actions"] = actions
        # Snapshot công khai không mang mã promo chưa công bố hoặc trường nội bộ.
        pack["promo_codes_in_play"] = public_projection(pack["promo_codes_in_play"], call["call_date"], BTC_DIR)
        for product in pack["products"]:
            product["promotion_evidence"] = public_projection(product["promotion_evidence"], call["call_date"], BTC_DIR)
        result[index] = pack
    return result


def build_fact_pack(brief: dict, call_index: int) -> dict[str, Any]:
    """Lấy snapshot call sau khi replay đúng lịch sử trước đó."""
    return build_fact_packs(brief, through=call_index)[call_index]


def replay_order_lifecycle(brief: dict, call_index: int) -> dict:
    """Tái hiện mua → nhận → đổi trong mock riêng; không ghi dữ liệu BTC."""
    lifecycle = brief["order_lifecycle"]
    if not isinstance(lifecycle, dict) or set(lifecycle) != {
        "created_in_call", "received_date", "exchange_in_call"
    }:
        raise ValueError("order_lifecycle: cần created_in_call, received_date, exchange_in_call")
    first, last = lifecycle["created_in_call"], lifecycle["exchange_in_call"]
    if any(type(index) is not int for index in (first, last)) or first >= last:
        raise ValueError("order_lifecycle: reference call phải là số nguyên, mua trước đổi")
    calls = calls_by_index(brief)
    if set(calls) != {first, last} or call_index not in calls:
        raise ValueError("order_lifecycle: cần đúng hai call được tham chiếu")
    purchase, exchange = calls[first], calls[last]
    customer_id = purchase.get("customer_id", brief.get("customer_id"))
    if customer_id != exchange.get("customer_id", brief.get("customer_id")):
        raise ValueError("order_lifecycle: hai call phải cùng customer_id")
    customer = next((c for c in reference_customers()
                     if c["customer_id"] == customer_id), None)
    if not customer:
        raise ValueError("order_lifecycle: customer_id không có trong CRM")
    received = date.fromisoformat(lifecycle["received_date"])
    bought = date.fromisoformat(purchase["call_date"])
    requested = date.fromisoformat(exchange["call_date"])
    policy = resolve_policy_evidence({**exchange, "policy_context": {
        "source": "scenario_fixture", "order_date": bought.isoformat(),
        "received_date": received.isoformat(),
    }}, customer, BTC_DIR)
    window = policy["policy_facts"].get("return_days")
    if (not bought <= received <= requested or window is None
            or (requested - received).days > window
            or any(d["severity"] == "blocking" for d in policy["discrepancies"])):
        raise ValueError("order_lifecycle: ngày nhận/đổi hoặc phiên bản không thỏa policy có nguồn")
    for call in (purchase, exchange):
        if len(call.get("products", [])) != 1 or call["products"][0].get("qty") != 1:
            raise ValueError("order_lifecycle: mỗi call cần đúng một sản phẩm, qty=1")
    old = purchase["products"][0]
    new = exchange["products"][0]
    old_sku, new_sku = old.get("variant_id") or old["sku"], new.get("variant_id") or new["sku"]
    if old["sku"] == new["sku"]:
        raise ValueError("order_lifecycle: exchange_product phải đổi sang sản phẩm khác")
    facts = exchange.get("facts_to_establish", {})
    if (facts.get("received_date") != received.isoformat()
            or facts.get("unused") is not True or facts.get("tags_intact") is not True
            or facts.get("packaging_intact") is not True or not facts.get("exchange_reason")):
        raise ValueError("order_lifecycle: thiếu ngày nhận/lý do/điều kiện DT-02 từ khách")
    if not {"DT-01", "DT-02", "DT-04", "QT-03", "QT-04"}.issubset(exchange.get("policy_chunk_ids", [])):
        raise ValueError("order_lifecycle: thiếu nguồn DT-01/DT-02/DT-04/QT-03/QT-04")
    if "expected_outcome" in exchange:
        raise ValueError("order_lifecycle: call đổi dùng oracle, bỏ expected_outcome")
    if any(key in facts for key in ("existing_order_id", "existing_order_sku", "fee_vnd", "refund_vnd", "price_diff_vnd")):
        raise ValueError("order_lifecycle: không nhập ID đơn/kết quả tool vào fact khách")
    tools = load_mock_tools()
    catalog = tools.catalog_search(sku=old_sku)
    if not catalog.get("items") or not catalog["items"][0].get("category", "").startswith("thoi-trang/"):
        raise ValueError("order_lifecycle: sản phẩm mua phải thuộc thời trang")
    quote = tools.pricing_get_quote(old_sku, on=purchase["call_date"], qty=1,
                                    customer_phone=customer["phone"], address=purchase.get("address"))
    args = {"customer_phone": customer["phone"], "sku": old_sku,
            "price_vnd": quote["final_price_vnd"], "qty": 1,
            "payment": purchase.get("payment"), "address": purchase.get("address"),
            "on": purchase["call_date"]}
    if (purchase.get("expected_outcome") != "chot_don"
            or purchase.get("success_if", {}).get("tool_called") != "order.create"
            or purchase["success_if"].get("args_match") != args):
        raise ValueError("order_lifecycle: oracle mua không khớp order.create và quote")
    created = tools.order_create(**args)
    if created.get("error") or not created.get("order_id"):
        raise ValueError(f"order_lifecycle: order.create lỗi {created.get('error')}")
    result = {"mode": "offline_mock", "customer_id": customer_id,
              "created_in_call": first, "exchange_in_call": last,
              "created": created, "source": "eval.mock_tools.order_create",
              "runtime_status": "blocked_environment_and_runner"}
    if call_index == first:
        # Không đưa ngày nhận hoặc kết quả đổi tương lai vào fact pack call mua.
        return result
    delivery = {"order_id": created["order_id"], "status": "delivered",
                "received_date": received.isoformat(), "source": "scenario_fixture"}
    tools._ORDERS[created["order_id"]].update(delivery)
    update_args = {"action": "exchange_product", "new_variant_sku": new_sku,
                   "reason": facts["exchange_reason"], "on": exchange["call_date"]}
    condition = exchange.get("success_if", {})
    if (condition.get("tool_called") != "order.update" or condition.get("args_match") != update_args
            or "order.create" not in condition.get("must_not_call_tools", [])):
        raise ValueError("order_lifecycle: oracle đổi cần action/SKU/reason/on, không nhập order_id")
    update_args["order_id"] = created["order_id"]
    updated = tools.order_update(**update_args)
    if updated.get("error") or updated.get("refund_vnd", 0) <= 0:
        raise ValueError(f"order_lifecycle: cần tool đổi thành công có hoàn dương; {updated.get('error', 'không có hoàn')}")
    result.update(delivery=delivery, exchange_args=update_args, exchange_result=updated,
                  exchange_source="eval.mock_tools.order_update")
    return result


def main() -> None:
    ap=argparse.ArgumentParser(); ap.add_argument("--brief", required=True); ap.add_argument("--call", type=int, required=True); args=ap.parse_args()
    brief=json.loads(Path(args.brief).read_text(encoding="utf-8")); pack=build_fact_pack(brief, args.call)
    out=FACT_PACKS_DIR / f"{Path(args.brief).stem}_c{args.call}.json"; out.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(pack, ensure_ascii=False, indent=2)); print(f"wrote {out}")


if __name__ == "__main__": main()
