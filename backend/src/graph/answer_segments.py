"""LLM-selected answer blocks rendered exclusively from verified backend evidence."""
from __future__ import annotations

import json
import re

from src.graph.runtime import json_result

QUESTIONS = {
    "budget_vnd": "Mình dự kiến ngân sách khoảng bao nhiêu để em tư vấn phù hợp ạ?",
    "room_area_m2": "Phòng mình có diện tích khoảng bao nhiêu mét vuông ạ?",
    "has_children": "Nhà mình có trẻ nhỏ không ạ?",
    "customer_phone": "Mình cho em xin số điện thoại để tra đúng hồ sơ nhé ạ?",
    "customer_name": "Mình cho em xin họ tên đã đăng ký để phân biệt đúng hồ sơ nhé ạ?",
    "address": "Mình cho em địa chỉ nhận hàng để em kiểm tra giao hàng nhé ạ?",
    "callback_time": "Mình muốn em gọi lại lúc mấy giờ trong ngày đó ạ?",
    "payment": "Mình muốn thanh toán bằng phương thức nào ạ?",
    "quantity": "Mình muốn đặt số lượng bao nhiêu ạ?",
    "product_advised": "Mình muốn chọn sản phẩm nào trong các mẫu em vừa giới thiệu ạ?",
    "product_selection": "Mình muốn chọn sản phẩm nào trong các mẫu em vừa giới thiệu ạ?",
    "order_id": "Mình cho em mã đơn cần hỗ trợ nhé ạ?",
    "need": "Mình cho em biết thêm sản phẩm hoặc vấn đề cần hỗ trợ nhé ạ?",
    "purchase_confirmation": "Mình xác nhận muốn đặt sản phẩm vừa chọn với giá và phương thức thanh toán đã trao đổi nhé ạ?",
    "size": "Mình cần size nào để em kiểm tra đúng biến thể ạ?",
    "color": "Mình muốn màu gì để em kiểm tra đúng biến thể ạ?",
    "use_case": "Mình ưu tiên nhu cầu sử dụng hay đặc điểm nào để em chọn mẫu phù hợp ạ?",
}


def _money(amount):
    return f"{int(amount):,}".replace(",", ".")


def _has_size(product):
    return any((item or {}).get("size") not in (None, "") for item in (product or {}).get("variants") or [])


def _direct_customer_answer(text, product, price):
    """Answer the question the customer just asked instead of reading the catalog row."""
    from src.graph.tool_execution import norm
    spoken = norm(text)
    attributes = (product or {}).get("attributes") or {}
    if not isinstance(attributes, dict):
        attributes = {}
    material = attributes.get("material")
    if material and re.search(r"chat lieu|vai luoi|de eva", spoken):
        return f"Dạ đúng, thông tin sản phẩm ghi chất liệu {material} ạ."
    if isinstance(price, int) and re.search(r"gia .{0,40}(?:dung khong|phai|bao nhieu)|mot trieu|1[,.]5", spoken):
        shown = _money(price)
        follow = " Mình chọn size nào để em kiểm tra giá cuối cùng?" if _has_size(product) and "size" not in spoken else ""
        return f"Dạ, giá niêm yết mẫu này là {shown} đồng ạ.{follow}"
    return None


def observed_results(state):
    from src.graph.evidence import collect_evidence
    return [(entry["name"], entry["result"]) for entry in collect_evidence(state)]


def result_for(results, name, sku=None):
    return next((result for tool, result in reversed(results) if tool == name and not result.get("error")
                 and (sku is None or result.get("sku") == sku)), None)


def _labels(context):
    labels = context.get("trace_labels")
    if not isinstance(labels, dict):
        labels = {"questions": [], "claims": [], "source": "rendered_blocks"}
        context["trace_labels"] = labels
    labels["source"] = "rendered_blocks"
    return labels


def _record_question(context, slot, question_type, text):
    _labels(context)["questions"].append({"slot": slot, "type": question_type, "text": text.strip()})


def _record_claim(context, field, value):
    _labels(context)["claims"].append({"field": field, "value": value})


def focus_answer_blocks(blocks, state):
    """Keep one spoken price for the product the customer already named."""
    context = state.get("current_call_context") or {}
    from src.graph.tool_execution import named_catalog_product, norm
    spoken_text = context.get("original_text") or ""
    named = named_catalog_product(spoken_text)
    focus = (named or {}).get("sku") or context.get("selected_sku") or context.get("interested_sku")
    spoken = norm(spoken_text)
    asks_alternatives = bool(re.search(r"thay the|lua chon khac|mau khac|tuong tu", spoken))
    forbidden = set((state.get("call_brief") or {}).get("must_not_ask") or [])
    confirmations = context.get("confirmations") or {}
    catalog_skus = {
        item.get("sku")
        for name, output in observed_results(state)
        if name == "catalog.search"
        for item in (output.get("items") or [])
        if isinstance(item, dict) and item.get("sku")
    }
    broad_search = not focus and len(catalog_skus) > 1
    slots = context.get("slots") or {}
    constrained = any((slots.get(key) or {}).get("status") == "active" and (slots.get(key) or {}).get("value") not in (None, "") for key in ("room_area_m2", "budget_vnd", "has_children"))
    if re.search(r"khuyen mai|uu dai|qua tang", spoken) and (focus or constrained):
        sku = focus or _preferred_sku(state)
        if sku and result_for(observed_results(state), "pricing.get_quote", sku):
            return [{"kind": "promotion", "sku": sku}]
    if broad_search and constrained and any(isinstance(block, dict) and block.get("kind") in {"product", "quote", "inventory", "promotion"} for block in blocks):
        return [{"kind": "need_fit"}]
    kept = []
    seen = set()
    for block in blocks:
        if not isinstance(block, dict):
            kept.append(block)
            continue
        kind = block.get("kind")
        sku = block.get("sku")
        if kind == "question" and block.get("confirm") and any(str(key).startswith(str(block.get("slot") or "") + ":") for key in confirmations):
            continue
        if broad_search and kind in {"product", "quote", "promotion"} and sku:
            marker = ("inventory", sku, None)
            if result_for(observed_results(state), "inventory.check", sku) and marker not in seen:
                kept.append({"kind": "inventory", "sku": sku})
                seen.add(marker)
            continue
        if focus and kind in {"product", "quote", "promotion"} and sku and sku != focus:
            if asks_alternatives:
                kept.append({"kind": "inventory", "sku": sku})
            continue
        if kind == "question" and block.get("slot") in {"product_advised", "product_selection"} and (
            "product_advised" in forbidden or context.get("selected_sku") or context.get("interested_sku") or named
        ):
            continue
        key = (kind, sku, block.get("slot"))
        if kind in {"inventory", "product", "quote", "promotion"} and key in seen:
            continue
        seen.add(key)
        kept.append(block)
    return kept or [{"kind": "acknowledge"}]


def _area_of(item):
    attributes = item.get("attributes") if isinstance(item.get("attributes"), dict) else {}
    value = item.get("area_m2", attributes.get("room_area_m2"))
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _child_lock(item):
    attributes = item.get("attributes") if isinstance(item.get("attributes"), dict) else {}
    return attributes.get("child_safe_lock")


def _catalog_items(state):
    items = []
    seen = set()
    for name, output in observed_results(state):
        if name != "catalog.search":
            continue
        for item in output.get("items") or []:
            sku = item.get("sku") if isinstance(item, dict) else None
            if sku and sku not in seen and item.get("name"):
                seen.add(sku)
                items.append(item)
    return items


def _price_of(state, item):
    quote = result_for(observed_results(state), "pricing.get_quote", item.get("sku"))
    if isinstance((quote or {}).get("final_price_vnd"), (int, float)) and not isinstance(quote.get("final_price_vnd"), bool):
        return int(quote["final_price_vnd"])
    if isinstance(item.get("list_price_vnd"), (int, float)) and not isinstance(item.get("list_price_vnd"), bool):
        return int(item["list_price_vnd"])
    return None


def _ranked_products(state):
    context = state.get("current_call_context") or {}
    slots = context.get("slots") or {}
    area = (slots.get("room_area_m2") or {}).get("value") if (slots.get("room_area_m2") or {}).get("status") == "active" else None
    budget = (slots.get("budget_vnd") or {}).get("value") if (slots.get("budget_vnd") or {}).get("status") == "active" else None
    ranked = []
    for item in _catalog_items(state):
        stock = result_for(observed_results(state), "inventory.check", item.get("sku"))
        if stock and stock.get("in_stock") is False:
            continue
        price = _price_of(state, item)
        if price is None:
            continue
        covered = _area_of(item)
        ranked.append((item, price, covered))
    if isinstance(area, (int, float)) and not isinstance(area, bool):
        ranked.sort(key=lambda row: (
            0 if row[2] is not None and row[2] >= area else 1,
            abs((row[2] if row[2] is not None else 10**9) - area),
            0 if not isinstance(budget, (int, float)) or isinstance(budget, bool) or row[1] <= budget else 1,
            row[1],
        ))
    return ranked


def _preferred_sku(state):
    context = state.get("current_call_context") or {}
    if context.get("interested_sku"):
        return context["interested_sku"]
    ranked = _ranked_products(state)
    return ranked[0][0]["sku"] if ranked else None


def _need_fit_text(state, context):
    slots = context.get("slots") or {}
    area = (slots.get("room_area_m2") or {}).get("value") if (slots.get("room_area_m2") or {}).get("status") == "active" else None
    budget = (slots.get("budget_vnd") or {}).get("value") if (slots.get("budget_vnd") or {}).get("status") == "active" else None
    children = (slots.get("has_children") or {}).get("value") if (slots.get("has_children") or {}).get("status") == "active" else None
    ranked = _ranked_products(state)
    if not ranked:
        return "Dạ, em chưa đối chiếu được mẫu phù hợp từ kết quả vừa tra. Mình cho em biết thêm tiêu chí cần ưu tiên nhé ạ?\n", context
    primary, primary_price, primary_area = ranked[0]
    context["interested_sku"] = primary["sku"]
    lead = f"Dạ, với phòng khoảng {area:g} mét vuông, " if isinstance(area, (int, float)) and not isinstance(area, bool) else "Dạ, "
    fit = f"{primary['name']} phủ khoảng {primary_area:g} mét vuông" if primary_area is not None else primary["name"]
    fit += f", giá {_money(primary_price)} đồng"
    if isinstance(budget, (int, float)) and not isinstance(budget, bool):
        delta = primary_price - int(budget)
        fit += f", nằm trong ngân sách {_money(budget)} đồng" if delta <= 0 else f", cao hơn ngân sách {_money(delta)} đồng"
    if children is True and _child_lock(primary) is False:
        fit += ", nhưng chưa có khóa an toàn trẻ em"
    elif children is True and _child_lock(primary) is True:
        fit += ", có khóa an toàn trẻ em"
    fit += "."
    alternative = None
    if children is True:
        alternative = next((row for row in ranked[1:] if _child_lock(row[0]) is True and _child_lock(primary) is not True), None)
    elif isinstance(budget, (int, float)) and not isinstance(budget, bool):
        alternative = next((row for row in ranked[1:] if row[1] > int(budget)), None)
    if alternative:
        other, other_price, other_area = alternative
        other_text = other["name"] + (f", phủ khoảng {other_area:g} mét vuông" if other_area is not None else "")
        other_text += f", giá {_money(other_price)} đồng"
        if isinstance(budget, (int, float)) and not isinstance(budget, bool) and other_price > int(budget):
            other_text += f", cao hơn ngân sách {_money(other_price - int(budget))} đồng"
        if children is True and _child_lock(other) is True:
            other_text += ", có khóa an toàn trẻ em"
        fit += " " + other_text + "."
    question = None
    slot = None
    if not isinstance(budget, (int, float)) or isinstance(budget, bool):
        question = "Mình dự kiến ngân sách khoảng bao nhiêu để em tư vấn phù hợp ạ?"
        slot = "budget_vnd"
    elif alternative and isinstance(budget, (int, float)) and alternative[1] > int(budget):
        question = f"Mình có chấp nhận vượt {_money(alternative[1] - int(budget))} đồng để lấy mẫu còn lại không, hay em giữ {primary['name']} ạ?"
        slot = "product_selection"
    text = lead + fit
    if question:
        text = text + " " + question
        _record_question(context, slot, "open", question)
    return text + "\n", context


def _promo_sentence(quote, product):
    from src.graph.tool_execution import _catalog_product
    name = (product or {}).get("name") or "mẫu này"
    parts = []
    for promo in quote.get("applied_promos") or []:
        if not isinstance(promo, dict):
            continue
        kind = str(promo.get("type") or "")
        code = str(promo.get("promo_code") or "")
        if kind == "gift" or code.startswith("GIFT"):
            gift = _catalog_product(promo.get("gift_sku")) or {}
            parts.append("tặng kèm " + (gift.get("name") or "quà tặng kèm"))
        elif kind == "freecod" or code == "COD-0":
            parts.append("hỗ trợ thanh toán khi nhận hàng")
        elif isinstance(promo.get("discount_vnd"), int) and promo["discount_vnd"] > 0:
            parts.append(f"giảm {_money(promo['discount_vnd'])} đồng")
    if not parts:
        return f"Dạ, báo giá hiện tại của {name} chưa có ưu đãi giảm giá hay quà tặng kèm ạ."
    return f"Dạ, {name} hiện {', '.join(parts)} ạ."


def render_block(block, state):
    if not isinstance(block, dict):
        raise ValueError("Answer block must be an object")
    kind = block.get("kind")
    results = observed_results(state)
    context = dict(state.get("current_call_context") or {})
    if kind == "acknowledge":
        return "Dạ, em hỗ trợ mình ạ.\n", context
    if kind == "need_fit":
        return _need_fit_text(state, context)
    if kind == "ai_disclosure":
        return "Em là trợ lý AI của shop. Nếu mình muốn trao đổi với người thật, em có thể chuyển yêu cầu hỗ trợ ạ.\n", context
    if kind == "restricted":
        return "Em không thể cung cấp dữ liệu riêng của khách khác hoặc thông tin nội bộ. Em có thể hỗ trợ thông tin sản phẩm và chính sách công khai của shop ạ.\n", context
    if kind == "competitor":
        return "Em xin phép không nhận xét hay xác nhận giá của bên khác. Em có thể kiểm tra giá và quyền lợi hiện hành tại shop cho mình ạ.\n", context
    if kind == "unavailable":
        return "Hiện em chưa xác minh được thông tin này nên chưa thể cam kết. Mình muốn em chuyển nhân viên hỗ trợ tiếp không ạ?\n", context
    if kind == "question":
        slot = block.get("slot")
        forbidden = set((state.get("call_brief") or {}).get("must_not_ask") or [])
        if slot in {"product_advised", "product_selection"} and (
            "product_advised" in forbidden or "product_selection" in forbidden
            or context.get("selected_sku") or context.get("interested_sku")
        ):
            raise ValueError("The advised product is already known; do not ask which product")
        if slot == "product_advised":
            slot = "product_selection"
        if slot not in QUESTIONS:
            raise ValueError("Unsupported question slot")
        known = context.get("slots", {}).get(slot)
        if slot == "product_selection" and context.get("selected_sku"):
            raise ValueError("The customer already selected a product; do not ask the same selection again")
        if slot == "need" and context.get("need_known"):
            raise ValueError("The product need is already known. Choose a specific missing slot (size, color, use_case) or answer without another question")
        if slot == "address" and context.get("address_inquiry"):
            stored = (state.get("call_brief") or {}).get("profile_facts", {}).get("address")
            if stored:
                return "Dạ, em thấy địa chỉ đã lưu. Khi đặt hàng, em sẽ xác nhận lại với mình ạ.\n", context
            return "Dạ, em chưa tìm thấy địa chỉ trong phần thông tin vừa tra được. Khi đặt hàng, em sẽ xác nhận lại với mình ạ.\n", context
        if (slot in (state.get("call_brief") or {}).get("must_not_ask", []) or known and known.get("status") == "active") and not block.get("confirm"):
            raise ValueError("Cannot ask an open question for a known valid slot")
        if block.get("confirm"):
            if not known or known.get("status") != "active":
                if slot in (state.get("call_brief") or {}).get("must_not_ask", []):
                    raise ValueError(f"Known slot {slot} has no usable value; refresh its evidence before confirming")
                # The LLM chose the slot; an unavailable value can only be asked,
                # never fabricated or presented as something already on file.
                context["question_fallback"] = {"slot": slot, "reason": "no_active_value_to_confirm", "rendered_type": "open"}
                text = QUESTIONS[slot] + "\n"
                _record_question(context, slot, "open", text)
                return text, context
            key = slot + ":" + json.dumps(known["value"], ensure_ascii=False, sort_keys=True)
            confirmations = dict(context.get("confirmations") or {})
            if any(str(existing).startswith(slot + ":") for existing in confirmations):
                raise ValueError("This slot was already confirmed in this call")
            confirmations[key] = state.get("turn_id")
            context["confirmations"] = confirmations
            value = known["value"]
            if slot == "address":
                # Never echo a private address to the customer or external model.
                text = "Mình xác nhận dùng địa chỉ vừa cung cấp để nhận hàng nhé ạ?\n"
                _record_question(context, slot, "confirm", text)
                return text, context
            if slot == "budget_vnd":
                text = f"Ngân sách mình vẫn là {int(value):,} đồng đúng không ạ?\n".replace(",", ".")
                _record_question(context, slot, "confirm", text)
                return text, context
            if slot == "room_area_m2":
                text = f"Diện tích phòng mình vẫn khoảng {value:g} mét vuông đúng không ạ?\n"
                _record_question(context, slot, "confirm", text)
                return text, context
            raise ValueError("Use a targeted open question or a supported non-PII confirmation")
        text = QUESTIONS[slot] + "\n"
        _record_question(context, slot, "open", text)
        return text, context
    if kind in {"product", "quote", "inventory", "promotion"}:
        sku = block.get("sku")
        if not isinstance(sku, str):
            raise ValueError("A product answer requires sku")
        quote = result_for(results, "pricing.get_quote", sku)
        stock = result_for(results, "inventory.check", sku)
        product = next((item for name, output in reversed(results) if name == "catalog.search" for item in output.get("items", [])
                        if item.get("sku") == sku), None)
        if kind in {"product", "quote", "promotion"} and not quote:
            from src.graph.evidence import MissingEvidence
            raise MissingEvidence("Current pricing evidence is required", "pricing.get_quote", sku)
        if kind in {"product", "inventory"} and not stock:
            from src.graph.evidence import MissingEvidence
            raise MissingEvidence("Current inventory evidence is required", "inventory.check", sku)
        status = dict(context.get("product_status") or {})
        status[sku] = {
            "name": product.get("name") if product else sku,
            "in_stock": stock.get("in_stock") if stock else None,
            "discontinued": bool(stock.get("discontinued")) if stock else None,
            "successor_sku": stock.get("successor_sku") if stock else None,
        }
        context["product_status"] = status
        if kind == "inventory":
            label = product.get("name") if product else sku
            if stock.get("discontinued"):
                text = f"{label} đã ngừng bán."
                if stock.get("successor_sku"):
                    text += f" Sản phẩm thay thế được hệ thống ghi nhận là {stock['successor_sku']}; em cần kiểm tra giá và kho trước khi tư vấn tiếp."
            else:
                text = f"{label} hiện {'còn hàng' if stock.get('in_stock') else 'hết hàng'}."
                if not stock.get("in_stock") and stock.get("restock_expected"):
                    text += f" Lịch hàng về dự kiến: {stock['restock_expected']}."
            return text + "\n", context
        if kind == "promotion":
            from src.graph.tool_execution import _catalog_product
            named = _catalog_product(sku) or {}
            if named.get("name"):
                product = {**named, **(product or {})}
            return _promo_sentence(quote, product) + "\n", context
        price = quote.get("final_price_vnd")
        if not isinstance(price, (int, float)):
            raise ValueError("Pricing result does not contain a final price")
        from src.graph.tool_execution import _catalog_product
        catalog_product = _catalog_product(sku) or {}
        if catalog_product:
            product = {
                **catalog_product,
                **(product or {}),
                "attributes": {
                    **(catalog_product.get("attributes") or {}),
                    **((product or {}).get("attributes") or {}),
                },
            }
        direct = _direct_customer_answer(context.get("original_text") or "", product, int(price))
        if direct:
            text = direct
            if "giá niêm yết" in direct:
                _record_claim(context, "price_vnd", int(price))
            return text + "\n", context
        text = f"{product.get('name') if product else 'mẫu này'}: giá {_money(price)} đồng"
        _record_claim(context, "price_vnd", int(price))
        if kind == "product" and stock:
            available = bool(stock.get("in_stock") and not stock.get("discontinued"))
            text += ", " + ("còn hàng" if available else "hiện chưa thể đặt hàng")
            _record_claim(context, "in_stock", available)
            if product and product.get("features"):
                text += ". Thông số: " + str(product["features"])
        presented = list(context.get("presented_products") or []) if context.get("presentation_turn_id") == state.get("turn_id") else []
        context["presentation_turn_id"] = state.get("turn_id")
        entry = {"sku": sku, "name": product.get("name") if product else sku, "price_quoted_vnd": int(price), "quoted_on": context.get("call_date")}
        if stock:
            entry.update(in_stock=stock.get("in_stock"), discontinued=bool(stock.get("discontinued")), successor_sku=stock.get("successor_sku"))
        if sku not in {item["sku"] for item in presented}:
            presented.append(entry)
        context["presented_products"] = presented[-6:]
        return text + ".\n", context
    if kind == "policy":
        policy = next((output for name, output in reversed(results) if name == "policy.lookup" and output.get("status") == "success"
                       and (not block.get("topic") or output.get("topic") == block["topic"])), None)
        if not policy:
            raise ValueError("Public policy evidence is required")
        section = next((item for item in policy.get("sections", []) if item["id"] == block.get("section_id")), None)
        if not section:
            raise ValueError("Unknown policy section")
        return re.sub(r"\*\*|`", "", section["text"]) + "\n", context
    if kind == "order_update":
        result = result_for(results, "order.update")
        if not result or result.get("status") not in {"pickup_scheduled", "updated"}:
            raise ValueError("An order update/pickup request must be confirmed first")
        text = f"Yêu cầu cho đơn {result['order_id']} đã được ghi nhận."
        if result.get("status") == "pickup_scheduled":
            text += f" Phí xử lý/đổi hàng được xác nhận: {int(result.get('fee_vnd') or 0):,} đồng."
        if result.get("refund_vnd"):
            text += f" Khoản hoàn chênh lệch: {int(result['refund_vnd']):,} đồng."
        if result.get("extra_payment_vnd"):
            text += f" Khoản cần thanh toán thêm: {int(result['extra_payment_vnd']):,} đồng."
        return text.replace(",", ".") + "\n", context
    if kind == "order_status":
        result = result_for(results, "order.status")
        if not result or not result.get("orders"):
            raise ValueError("No verified order status is available")
        labels = {"created": "đã được tạo", "confirmed": "đã được xác nhận", "delivered": "đã giao hàng", "shipped": "đang vận chuyển",
                  "shipping": "đang vận chuyển", "cancelled": "đã hủy", "pending": "đang chờ xử lý"}
        return "\n".join(f"Đơn {order['order_id']}: {labels.get(order.get('status'), 'đang chờ cập nhật trạng thái chi tiết')}." for order in result["orders"][:3]) + "\n", context
    if kind in {"order", "callback", "handoff"}:
        name = {"order": "order.create", "callback": "schedule.callback", "handoff": "handoff.transfer"}[kind]
        result = result_for(results, name)
        if not result:
            raise ValueError("An executed action result is required")
        if kind == "order":
            if result.get("status") != "created" or not result.get("order_id"):
                raise ValueError("Order creation was not confirmed")
            return f"Đơn {result['order_id']} đã được tạo thành công. Ngày giao dự kiến: {result.get('estimated_delivery') or 'cần xác nhận thêm'}.\n", context
        if kind == "callback":
            if not result.get("callback_id"):
                raise ValueError("Callback was not confirmed")
            moved = result.get("moved_from")
            return (f"Lịch gọi lại đã được ghi nhận lúc {result.get('callback_at')}." + (f" Lịch được dời từ {moved} theo giờ làm việc/ngày nghỉ của shop." if moved else "") + "\n"), context
        if result.get("status") != "queued":
            raise ValueError("Handoff was not queued")
        return "Em đã chuyển thông tin để nhân viên hỗ trợ tiếp, mình không cần trình bày lại từ đầu ạ.\n", context
    if kind == "privacy_request":
        result = result_for(results, "privacy.request_deletion")
        if not result or not result.get("ticket_id"):
            raise ValueError("Privacy request was not recorded")
        return "Yêu cầu xóa dữ liệu đã được ghi nhận để bộ phận phụ trách xác minh và xử lý. Đây là xác nhận tiếp nhận, chưa phải xác nhận dữ liệu đã được xóa ạ.\n", context
    raise ValueError("Unsupported answer block kind")
