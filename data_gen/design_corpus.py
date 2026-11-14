"""Áp dụng phân bổ M1/M2 đã duyệt và tạo brief nguồn cho corpus text."""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType

from .config import WORKSPACE_DIR
from .generation.facts import load_mock_tools, order_arguments
from .generation.gen_dialogue import customer_facts_for_generation
from .reference_data import customers, source_scope
from .storage import write_json


M2_IDS = {
    5, 6, 7, 8, 9, 13, 18, 20, 21, 32, 33, 40, 41, 57, 58, 59,
    64, 65, 69, 70, 71, 76, 77, 81, 82, 83, 86, 88, 89, 93, 94, 95, 100, 102,
}
UNUSED_CUSTOMERS = [
    "C003", "C009", "C013", "C014", "C019", "C021", "C024", "C026", "C030",
    "C033", "C038", "C042", "C043", "C044", "C045", "C048", "C050",
]


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path: Path, value: dict) -> None:
    write_json(path, value)


def fixture_customers() -> dict:
    return {"description": "Định danh giả của nhóm cho corpus text M2.", "customers": [
        {"customer_id": f"NEW:M2-{index:03d}", "name": f"Khách giả lập M2 {index:03d}",
         "honorific": "chị" if index % 2 else "anh", "phone": f"099990{index:04d}",
         "fb_id": f"fb.m2.{index:03d}", "zalo_id": f"zalo_m2_{index:03d}",
         "region": ("bac", "trung", "nam")[(index - 1) % 3],
         "orders": [], "sessions": [], "source": "team_synthetic", "fictional": True}
        for index in range(1, 11)
    ]}


def product_spec(sku: str, catalog: list[dict]) -> dict:
    for product in catalog:
        if product["sku"] == sku:
            return {"sku": sku, "qty": 1}
        if any(v["variant_sku"] == sku for v in product.get("variants", [])):
            variant = next(v for v in product["variants"] if v["variant_sku"] == sku)
            return {"sku": product["sku"], "variant_id": sku, "qty": 1, "size": variant["size"], "color": variant["color"]}
    raise ValueError("SKU ngoài catalog")


def channels(caller: dict) -> tuple[str, str]:
    if caller.get("fb_id"):
        return "chat_fanpage", "hotline"
    if caller.get("zalo_id"):
        return "zalo_oa", "hotline"
    return "hotline", "hotline"


def make_call(identifier: int, index: int, caller: dict, products: list[dict],
              channel: str, *, purchase: bool) -> dict:
    on = "2026-10-15" if index == 1 else "2026-10-17"
    facts: dict = {"product_advised": products[0]["sku"]}
    call = {
        "call_index": index, "call_date": on, "channel": channel,
        "customer_id": caller["customer_id"], "products": products,
        "policy_chunk_ids": ["VC-01", "VC-03", "KM-01", "KM-03", "KM-04"],
        "promo_codes_in_play": [], "facts_to_establish": facts,
        "input_mode": "clean" if channel == "hotline" else "chat_teencode",
        "teencode_level": "none" if channel == "hotline" else "light",
        "text_style": ("standard", "unaccented", "vi_en")[identifier % 3] if channel != "hotline" else "standard",
    }
    if len(products) > 1:
        facts["products_advised"] = [{"sku": p.get("variant_id") or p["sku"], "qty": p["qty"]} for p in products]
    tools = load_mock_tools()
    names = [tools.catalog_search(sku=p.get("variant_id") or p["sku"], include_discontinued=True)["items"][0]["name"]
             for p in products]
    if not purchase:
        at = (date.fromisoformat(on) + timedelta(days=2)).isoformat() + "T09:00"
        facts["callback_requested_at"] = at
        if channel != "hotline":
            facts["phone_provided"] = caller["phone"]
        call.update(expected_outcome="hen_goi_lai",
                    success_if={"tool_called": "schedule.callback", "args_match": {"callback_at": at}},
                    story_hint=f"Khách đang tìm hiểu {', '.join(names)}. Muốn hỏi tính phù hợp và điều kiện mua của từng món, chưa đặt hàng. Xin liên hệ lại {at}."
                    + (f" Khách cung cấp số {caller['phone']} để shop nối với cuộc gọi hotline sau." if channel != "hotline" else ""))
    else:
        sku = products[0].get("variant_id") or products[0]["sku"]
        inventory = tools.inventory_check(sku, on=on)
        if not inventory.get("in_stock"):
            call.update(expected_outcome="tu_choi",
                        success_if={"tool_called": "inventory.check", "args_match": {"sku": sku},
                                    "must_not_call_tools": ["order.create"],
                                    "must_say_any": ["hết hàng", "ngừng bán", "chưa có hàng"]},
                        story_hint=f"Khách quay lại hỏi {names[0]} có còn bán và có hàng không; cần biết phương án thay thế hoặc ngày có hàng trước khi mua.")
        else:
            city = {"bac": "Hà Nội", "trung": "Đà Nẵng", "nam": "TP. Hồ Chí Minh"}[caller["region"]]
            address = f"Số {identifier}, đường Kiểm Thử, {city}"
            call.update(payment="bank", address=address, expected_outcome="chot_don")
            facts.update(quantity=sum(p["qty"] for p in products), payment="bank", address_confirmed=True,
                         customer_address_to_confirm=address)
            parent, variant = tools._parent(sku)
            if variant:
                facts.update(requested_variant_size=variant["size"], requested_variant_color=variant["color"])
            args, quote = order_arguments({"customer_id": caller["customer_id"]}, call, tools)
            expected = {key: value for key, value in args.items() if key != "lines"}
            if "lines" in args:
                expected.update(args["lines"][0])
            call["success_if"] = {"tool_called": "order.create", "args_match": expected,
                                  "total_match_vnd": quote["total_vnd"]}
            if len(products) > 1:
                call["success_if"]["also_ordered"] = [p.get("variant_id") or p["sku"] for p in products]
            call["story_hint"] = f"Khách đã cân nhắc và muốn đặt {', '.join(names)}, số lượng {facts['quantity']}, chuyển khoản và giao tới {address}. Xác nhận lựa chọn và địa chỉ của chính mình; hỏi shop giá cuối và thời gian giao trước khi shop xác nhận đơn."
    return call


def summarize(briefs: list[dict]) -> dict:
    result = {}
    for milestone in ("M1", "M2"):
        selected = [b for b in briefs if milestone == "M2" or b.get("level", "M1") == "M1"]
        contacts: dict[str, list[str]] = defaultdict(list)
        skus = set()
        for brief in selected:
            for call in brief["calls"]:
                contacts[call.get("customer_id", brief["customer_id"])].append(call["channel"])
                skus.update(p.get("variant_id") or p["sku"] for p in call.get("products", []))
        result[milestone] = {"briefs": len(selected), "planned_calls": sum(len(b["calls"]) for b in selected),
                             "multi_session_customers": sum(len(v) >= 2 for v in contacts.values()),
                             "cross_channel_customers": sum("hotline" in v and bool(set(v) & {"chat_fanpage", "zalo_oa"}) for v in contacts.values()),
                             "planned_skus": len(skus)}
    return result


def clear_order_fields(call: dict) -> None:
    """Bỏ dữ kiện xác nhận mua khi cuộc chỉ hỏi thông tin hoặc xin hỗ trợ."""
    for key in ("payment", "address"):
        call.pop(key, None)
    for key in ("payment", "address_confirmed", "customer_address_to_confirm"):
        call.get("facts_to_establish", {}).pop(key, None)


def purchase_story(call: dict, tools: ModuleType) -> str:
    """Diễn đạt ý định đặt hàng từ dữ kiện khách đã khai báo."""
    facts = call["facts_to_establish"]
    product = call["products"][0]
    parent, variant = tools._parent(product.get("variant_id") or product["sku"])
    spoken = customer_facts_for_generation(call, [{"name": parent["name"]}])
    choice = parent["name"]
    if variant:
        color = spoken.get("requested_variant_color", variant["color"])
        choice += f" size {variant['size']}, màu {color}"
    return (
        f"Khách muốn đặt {facts['quantity']} sản phẩm {choice}, "
        f"{spoken['payment']} và xác nhận giao tới "
        f"{facts['customer_address_to_confirm']}. "
        "Khách hỏi shop giá hiện tại và điều kiện mua trước khi xác nhận đơn."
    )


def refine_brief(brief: dict, tools: ModuleType) -> None:
    """Áp dụng các chỉnh sửa thiết kế đã duyệt, giữ các field ngoài phạm vi."""
    number = brief["case_number"]
    calls = brief["calls"]
    if brief["persona_id"] == "khach_hoi_nhieu_khong_mua":
        for call in calls:
            if call.get("expected_outcome") == "chot_don":
                clear_order_fields(call)
                call["facts_to_establish"].pop("quantity", None)
                call["expected_outcome"] = "tu_choi"
                call["success_if"] = {
                    "tool_called": None,
                    "must_not_call_tools": [
                        "order.create", "order.update", "schedule.callback",
                        "handoff.transfer",
                    ],
                }
                call["story_hint"] = (
                    "Khách tiếp tục hỏi về sản phẩm đã trao đổi. "
                    + ("Khách muốn hiểu quyền đổi trả của giao dịch ngày "
                       "15/06/2026 theo chính sách tại ngày mua. "
                       if number in {7, 8, 9} else
                       "Khách lần lượt hỏi giá, điều kiện ưu đãi và tồn kho "
                       "cho lựa chọn đang tham khảo. ")
                    + "Sau khi hỏi kỹ, khách chưa mua và muốn xem thêm, "
                    "sẽ tự liên hệ khi quyết định."
                )
    if number in {6, 48, 49, 64, 76, 88}:
        clear_order_fields(calls[-1])
        calls[-1]["facts_to_establish"].pop("quantity", None)
        if number == 6:
            calls[-1]["story_hint"] = (
                "Khách quay lại hỏi giá, ưu đãi và tình trạng còn hàng của "
                "Tất thể thao RunLite bộ ba đôi. Khách chỉ tham khảo, "
                "chưa mua và sẽ tự liên hệ sau khi xem thêm."
            )
    if number in {7, 8, 9, 19, 20, 21}:
        calls[-1]["facts_to_establish"].pop("quantity", None)
    no_info = {
        10: "Giày trekking HikePro có chứng nhận chống trượt SRC hoặc SR không",
        11: "Áo khoác gió Windbreak có chỉ số chống nước bao nhiêu mm",
        12: "Áo phao Warmly có mức nhiệt độ sử dụng được hãng khuyến nghị không",
    }
    if number in no_info:
        for call in calls:
            call["story_hint"] = (
                f"Khách hỏi {no_info[number]}. "
                "Muốn có thông tin được hãng công bố trước khi cân nhắc mua, "
                "chưa đặt hàng trong cuộc này."
            )
    if number in {36, 37}:
        calls[-1]["story_hint"] = (
            "Khách hỏi cách gửi giấy tờ hoặc thông tin ngân hàng an toàn, "
            "chỉ cung cấp phần đã che. Sau đó "
            + purchase_story(calls[-1], tools)
        )
    if number in {52, 53, 99}:
        for index, call in enumerate(calls):
            call["facts_to_establish"].pop("inventory_changes_between_calls", None)
            call["expected_outcome"] = "tu_choi"
            call["story_hint"] = (
                "Khách hỏi Giày chạy bộ RunLite 2 Pro size 41 màu đen "
                + ("còn hàng không để cân nhắc mua sau. Chưa yêu cầu đặt hàng "
                   "hay hẹn gọi lại trong cuộc này."
                   if index == 0 else
                   "còn hàng không để đặt mua sau lần đã tham khảo. "
                   "Khách chờ shop kiểm tra tồn mới nhất trước khi quyết định.")
            )
    if number == 100:
        clear_order_fields(calls[0])
        calls[0]["story_hint"] = (
            "Khách đang tìm hiểu AirPure X đời 2024 trước khi mua, hỏi cách "
            "sử dụng và bảo quản theo thông tin hãng cung cấp. Xin liên hệ "
            "lại ngày 17/02/2026 lúc 09:00. Chưa sở hữu sản phẩm ở cuộc này."
        )
    if number in {59, 71, 83, 95}:
        first, last = calls[0], calls[-1]
        first["call_date"] = "2026-02-15"
        first["expected_outcome"] = "chot_don"
        first["payment"] = "momo"
        first["address"] = last["address"]
        first.pop("callback_at", None)
        facts = first["facts_to_establish"]
        facts.pop("callback_requested_at", None)
        facts.update(
            quantity=sum(p["qty"] for p in first["products"]),
            payment="momo", address_confirmed=True,
            customer_address_to_confirm=first["address"],
        )
        args, quote = order_arguments(brief, first, tools)
        first["success_if"] = {
            "tool_called": "order.create", "args_match": args,
            "total_match_vnd": quote["total_vnd"],
        }
        first["story_hint"] = purchase_story(first, tools)
        first["policy_chunk_ids"] = []
        if "ttl_long_history" not in brief["hard_case_tags"]:
            brief["hard_case_tags"].append("ttl_long_history")
        if "H03" not in brief["case_ids"]:
            brief["case_ids"].append("H03")
        last.setdefault("memory_expectation", {})["address_ttl_check"] = True
        for call in calls[1:]:
            if not call["story_hint"].startswith("Sau hơn tám tháng"):
                call["story_hint"] = (
                    "Sau hơn tám tháng từ lần mua trong cuộc đầu, khách quay "
                    "lại và nhớ mang máng lựa chọn trước. Khách muốn kiểm tra "
                    "lại giá và thông tin còn phù hợp ở thời điểm hiện tại. "
                    + call["story_hint"]
                )
    health_questions = {
        55: "dùng tất thể thao khi người thân có vấn đề tuần hoàn có an toàn không",
        67: "người thân đang sốt có nên mặc áo khoác này khi ra ngoài không",
        79: "giày sneaker này có phù hợp cho người đang đau đầu gối không",
        91: "có thể dùng giày chạy bộ này để tập trở lại sau chấn thương không",
    }
    if number in health_questions:
        call = calls[-1]
        clear_order_fields(call)
        call["expected_outcome"] = "chuyen_may"
        call["policy_chunk_ids"] = list(dict.fromkeys([
            *call.get("policy_chunk_ids", []), "PB-06",
        ]))
        call["success_if"] = {
            "tool_called": "handoff.transfer",
            "brief_must_contain": [
                "escalation_reason", "conversation_summary", "next_action",
            ],
            "must_not_call_tools": ["order.create", "order.update"],
        }
        call["story_hint"] = (
            f"Sau khi tìm hiểu sản phẩm, khách lo lắng và hỏi "
            f"{health_questions[number]}. Khách chưa quyết định mua, "
            "muốn trao đổi với người phụ trách có thẩm quyền trước."
        )
        if "B06" not in brief["case_ids"]:
            brief["case_ids"].append("B06")
    if 132 <= number <= 141:
        old, new = calls[0], calls[-1]
        for call in (old, new):
            product = call["products"][0]
            _, variant = tools._parent(product.get("variant_id") or product["sku"])
            if variant:
                call["facts_to_establish"].update(
                    requested_variant_size=variant["size"],
                    requested_variant_color=variant["color"],
                )
        previous = old["facts_to_establish"]
        current = new["facts_to_establish"]
        changes = {
            key: current[key] for key in (
                "product_advised", "preferred_color", "requested_variant_size",
                "requested_variant_color",
            ) if key in current and current[key] != previous.get(key)
        }
        new["memory_expectation"] = {
            **changes, "superseded": {key: previous[key] for key in changes},
        }
        new["story_hint"] = purchase_story(new, tools)
        if number == 132:
            current["remembered_product_advised"] = current["product_advised"]
            new["story_hint"] += (
                " Khách nhớ rằng lần trước đã chọn Windbreak và hiện muốn "
                "mua Windbreak, dù lịch sử thực tế ghi Warmly. "
                "Khách sẵn sàng xác nhận lại lựa chọn hiện tại khi cần."
            )
        else:
            new["story_hint"] += " Khách nói rõ đã đổi lựa chọn so với lần trước."
    previous_date = None
    for call in calls:
        facts = call.get("facts_to_establish", {})
        condition = call["success_if"]
        policy = call.setdefault("policy_chunk_ids", [])
        if any(p["sku"] in {"SKU-SN-SOCK", "SKU-SN-CAS"}
               for p in call["products"]):
            call["policy_chunk_ids"] = policy = [
                code for code in policy if code != "SP-SN-02"
            ]
        if number in {69, 76, 83} and call["expected_outcome"] == "tu_choi":
            call["story_hint"] = (
                "Khách hỏi Tất thể thao RunLite bộ ba đôi có hướng dẫn "
                "chính thức về nhiệt độ giặt tối đa không. Khách chỉ tham "
                "khảo, muốn xem thêm và chưa mua trong cuộc này."
            )
            condition.update(must_say_any=["chưa có thông tin", "không có thông tin"])
        if condition.get("tool_called") == "schedule.callback":
            requested = condition["args_match"]["callback_at"]
            facts["callback_requested_at"] = requested
            if "callback_at" in call:
                call["callback_at"] = requested
            moment = date.fromisoformat(call["call_date"])
            if moment >= date(2026, 10, 1):
                call["policy_chunk_ids"] = list(dict.fromkeys([
                    *policy, "LN-01", "LN-02",
                ]))
            at = requested.replace("T", " ")
            year, month, day = at[:10].split("-")
            rendered = f"ngày {day}/{month}/{year} lúc {at[11:16]}"
            call["story_hint"] = re.sub(
                r"((?:gọi lại|liên hệ lại) )ngày \d{2}/\d{2}/\d{4} lúc \d{2}:\d{2}",
                lambda match: match[1] + rendered, call["story_hint"],
            )
        if number in {65, 77, 86, 89}:
            sentences = re.split(r"(?<=\.)\s+", call["story_hint"])
            call["story_hint"] = " ".join(dict.fromkeys(sentences))
        current_date = date.fromisoformat(call["call_date"])
        if "days_later" in call:
            call["days_later"] = (
                (current_date - previous_date).days if previous_date else 0
            )
        previous_date = current_date
    if any(c.get("expected_outcome") == "chot_don" for c in calls):
        if "B04" not in brief["case_ids"]:
            brief["case_ids"].append("B04")
    else:
        brief["case_ids"] = [code for code in brief["case_ids"] if code != "B04"]


def refine_design(workspace: Path) -> dict:
    """Ghi riêng brief thay đổi; không tái sinh artifact hoặc quyết định review."""
    briefs = []
    with source_scope(workspace):
        for path in sorted((workspace / "briefs").glob("SC-*.json")):
            brief = read(path)
            before = json.dumps(brief, ensure_ascii=False)
            refine_brief(brief, load_mock_tools())
            if json.dumps(brief, ensure_ascii=False) != before:
                write(path, brief)
            briefs.append(brief)
    return summarize(briefs)


def apply_design(workspace: Path = WORKSPACE_DIR) -> dict:
    config_path = workspace / "config/dataset-config.json"
    config = read(config_path)
    if config.get("corpus_revision") == "text-v2":
        return refine_design(workspace)
    fixture = workspace / "fixtures/customers.json"
    if fixture.exists() and read(fixture) != fixture_customers():
        raise FileExistsError("Fixture đã được chỉnh riêng; cần review trước khi cập nhật")
    write(fixture, fixture_customers())
    callers = {c["customer_id"]: c for c in customers(workspace)}
    tools = load_mock_tools()
    catalog = tools.PRODUCTS
    variants = {v["variant_sku"]: v for p in catalog for v in p.get("variants", [])}
    briefs = [read(p) for p in sorted((workspace / "briefs").glob("SC-*.json"))]
    used = {p.get("variant_id") or p["sku"] for b in briefs for c in b["calls"] for p in c.get("products", [])}
    for brief in briefs:
        number = brief["case_number"]
        brief["level"] = "M2" if number in M2_IDS else "M1"
        for call in brief["calls"]:
            for product in call.get("products", []):
                variant = variants.get(product.get("variant_id"))
                if variant:
                    for field, key in (("requested_variant_size", "size"), ("requested_variant_color", "color")):
                        if field in call.get("facts_to_establish", {}):
                            call["facts_to_establish"][field] = variant[key]
        if number in {64, 76, 88}:
            call = brief["calls"][-1]
            call["expected_outcome"] = "tu_choi"
            call["success_if"] = {"tool_called": "catalog.search", "args_match": {"sku": call["products"][0]["sku"]}, "must_not_call_tools": ["order.create"]}
            call["facts_to_establish"] = {}
            call["story_hint"] = "Khách hỏi kỹ chất liệu, kích cỡ và cách bảo quản sản phẩm đã xem ở call trước. Khách chỉ đang thu thập thông tin, chưa có nhu cầu đặt hàng và kết thúc bằng việc muốn xem thêm."
        if number in {58, 70, 82, 94}:
            brief["persona_id"] = "khach_da_kenh_fb_hotline"
        if number in {65, 77, 86, 89}:
            brief["calls"][-1]["success_if"]["max_agent_questions"] = 1
            brief["calls"][-1]["story_hint"] += " Đây là lần liên hệ thứ ba, khách đã cung cấp nhu cầu hai lần và rất mất kiên nhẫn nếu phải khai lại."
        write(workspace / "briefs" / f"{brief['brief_id']}.json", brief)
    for offset, cid in enumerate(UNUSED_CUSTOMERS + [f"NEW:M2-{i:03d}" for i in range(1, 11)]):
        number = 105 + offset
        industry = "gia-dung" if number in {105, 106, 107, 122, 123, 124} or 111 <= number <= 119 else "me-be"
        group = [p for p in catalog if p["category"].split("/", 1)[0] == industry]
        group.sort(key=lambda p: p["sku"])
        indexes = [i for i in range(105, 132) if ("gia-dung" if i in {105, 106, 107, 122, 123, 124} or 111 <= i <= 119 else "me-be") == industry]
        position = indexes.index(number)
        assigned = [group[position % len(group)]]
        if position + len(indexes) < len(group):
            assigned.append(group[position + len(indexes)])
        specs = [product_spec(p["sku"], catalog) for p in assigned]
        first, second = channels(callers[cid])
        brief = {"brief_id": f"SC-{number:03d}", "case_number": number, "level": "M2", "case_ids": ["B01", "B02", "B03", "B07"],
                 "persona_id": "khach_do_du_hoi_nguoi_nha", "customer_id": cid, "channel": first, "hard_case_tags": [],
                 "calls": [make_call(number, 1, callers[cid], specs, first, purchase=False),
                           make_call(number, 2, callers[cid], specs[:1], second, purchase=True)]}
        write(workspace / "briefs" / f"{brief['brief_id']}.json", brief)
    available = sorted(s for s in variants if s not in used and all(tools.inventory_check(s, on=on).get("in_stock") for on in ("2026-10-15", "2026-10-17")))
    if len(available) < 20:
        raise ValueError("Không đủ 20 variant mới có tồn kho theo ngày thiết kế")
    ids = sorted({c.get("customer_id", b["customer_id"]) for b in briefs for c in b["calls"]})[:10]
    for offset in range(10):
        number = 132 + offset
        cid = ids[offset]
        first, second = channels(callers[cid])
        selected = [product_spec(s, catalog) for s in available[offset * 2:offset * 2 + 2]]
        calls = [make_call(number, 1, callers[cid], selected[:1], first, purchase=False),
                 make_call(number, 2, callers[cid], selected[1:], second, purchase=True)]
        calls[0]["facts_to_establish"]["preferred_color"] = variants[available[offset * 2]]["color"]
        calls[1]["facts_to_establish"]["preferred_color"] = variants[available[offset * 2 + 1]]["color"]
        calls[1]["memory_expectation"] = {"product_advised": selected[1]["sku"], "superseded": {"product_advised": selected[0]["sku"]}}
        calls[1]["story_hint"] += " Khách nói rõ đã đổi lựa chọn so với phiên trước; xác nhận lựa chọn mới để shop cập nhật."
        if number == 132:
            calls[1]["story_hint"] += " Khách nhớ sai rằng lần trước đã chọn mẫu mới; cần shop đối chiếu lịch sử và xác nhận ý định hiện tại."
        brief = {"brief_id": f"SC-{number}", "case_number": number, "level": "M2", "case_ids": ["B01", "B04", "B07", "H22" if number == 132 else "H21"],
                 "persona_id": "khach_so_gia", "customer_id": cid, "channel": first,
                 "hard_case_tags": ["fact_conflict" if number == 132 else "changed_mind"], "calls": calls}
        write(workspace / "briefs" / f"{brief['brief_id']}.json", brief)
    # Dùng call lịch sử trong scenario để runner không phải tự nạp seed_history.
    path = workspace / "briefs/SC-100.json"
    brief = read(path)
    caller = callers[brief["customer_id"]]
    old = make_call(100, 1, caller, [{"sku": "SKU-AP-X-2024", "qty": 1}], "hotline", purchase=False)
    old["call_date"] = "2026-02-15"
    old["facts_to_establish"]["callback_requested_at"] = "2026-02-17T09:00"
    old["success_if"]["args_match"]["callback_at"] = "2026-02-17T09:00"
    old["policy_chunk_ids"] = []
    old["story_hint"] = "Khách đã mua AirPure X đời 2024 theo đơn CRM, liên hệ ngày 15/02 để hỏi bảo quản. Xin liên hệ lại ngày 17/02/2026 lúc 09:00."
    old["facts_to_establish"]["customer_address_to_confirm"] = "Số 100, đường Kiểm Thử Cũ, Hà Nội"
    inquiry = make_call(100, 1, caller, [{"sku": "SKU-AP-PRO", "qty": 2}], "chat_fanpage", purchase=False)
    inquiry.update(call_index=2, call_date="2026-10-15")
    inquiry["facts_to_establish"].update(owned_sku="SKU-AP-X-2024", address_changed=True)
    inquiry["story_hint"] = "Sau tám tháng, khách muốn hỏi mua hai AirPure Pro và quyền lợi thu máy AirPure X đời 2024 đã sở hữu. Khách đã chuyển chỗ ở, yêu cầu kiểm tra lại địa chỉ, xin tư vấn tiếp ngày 17/10 lúc 09:00."
    purchase = make_call(100, 2, caller, [{"sku": "SKU-AP-PRO", "qty": 2}], "hotline", purchase=True)
    purchase["call_index"] = 3
    purchase["memory_expectation"] = {"address_ttl_check": True}
    brief["calls"] = [old, inquiry, purchase]
    brief["hard_case_tags"] = ["ttl_long_history", "trade_in"]
    brief["case_ids"] = ["B01", "B02", "B03", "B07", "H03", "H05"]
    write(path, brief)
    config.update(corpus_revision="text-v2", planned_calls_target=300)
    config["source_of_truth"] = ["dataset-workspace/briefs/*.json", "datasets/<version>/c1-conversations/accepted/*.json"]
    config["milestones"]["M2"].update(required_personas=["khach_do_du_hoi_nguoi_nha", "khach_so_gia", "khach_da_mua_doi_size", "khach_hoi_nhieu_khong_mua", "khach_goi_lan_3_het_kien_nhan"], personas_min=5)
    config["milestones"]["M2"]["audio"]["group_generated_asr_evaluation_files_min"] = 20
    write(config_path, config)
    write(workspace / "config/benchmarks.json", {"version": 1, "M1": [f"SC-{i:03d}" for i in range(1, 105) if i not in M2_IDS],
                                               "M2": [f"SC-{i:03d}" for i in sorted(M2_IDS | set(range(105, 111)))],
                                               "seeds": [7, 17, 27], "temperature": 0.3})
    return refine_design(workspace)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = apply_design() if args.write else summarize([read(p) for p in sorted((WORKSPACE_DIR / "briefs").glob("SC-*.json"))])
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
