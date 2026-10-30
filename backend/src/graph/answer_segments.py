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
    "order_id": "Mình cho em mã đơn cần hỗ trợ nhé ạ?",
    "need": "Mình cho em biết thêm sản phẩm hoặc vấn đề cần hỗ trợ nhé ạ?",
    "purchase_confirmation": "Mình xác nhận muốn đặt sản phẩm vừa chọn với giá và phương thức thanh toán đã trao đổi nhé ạ?",
}


def observed_results(state):
    from src.graph.evidence import collect_evidence
    return [(entry["name"], entry["result"]) for entry in collect_evidence(state)]


def result_for(results, name, sku=None):
    return next((result for tool, result in reversed(results) if tool == name and not result.get("error")
                 and (sku is None or result.get("sku") == sku)), None)


def render_block(block, state):
    if not isinstance(block, dict):
        raise ValueError("Answer block must be an object")
    kind = block.get("kind")
    results = observed_results(state)
    context = dict(state.get("current_call_context") or {})
    if kind == "acknowledge":
        return "Dạ, em hỗ trợ mình ạ.\n", context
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
        if slot not in QUESTIONS:
            raise ValueError("Unsupported question slot")
        known = context.get("slots", {}).get(slot)
        if slot in (state.get("call_brief") or {}).get("must_not_ask", []) and not block.get("confirm"):
            raise ValueError("Cannot ask an open question for a known valid slot")
        if block.get("confirm"):
            if not known or known.get("status") != "active":
                raise ValueError("No active fact to confirm")
            key = slot + ":" + json.dumps(known["value"], ensure_ascii=False, sort_keys=True)
            confirmations = dict(context.get("confirmations") or {})
            if key in confirmations:
                raise ValueError("This slot version was already confirmed/asked in this session")
            confirmations[key] = state.get("turn_id")
            context["confirmations"] = confirmations
            value = known["value"]
            if slot == "budget_vnd":
                return f"Ngân sách mình vẫn là {int(value):,} đồng đúng không ạ?\n".replace(",", "."), context
            if slot == "room_area_m2":
                return f"Diện tích phòng mình vẫn khoảng {value:g} mét vuông đúng không ạ?\n", context
            raise ValueError("Use a targeted open question or a supported non-PII confirmation")
        return QUESTIONS[slot] + "\n", context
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
        if kind == "inventory":
            if stock.get("discontinued"):
                text = f"{sku} đã ngừng bán."
                if stock.get("successor_sku"):
                    text += f" Sản phẩm thay thế được hệ thống ghi nhận là {stock['successor_sku']}; em cần kiểm tra giá và kho trước khi tư vấn tiếp."
            else:
                text = f"{sku} hiện {'còn hàng' if stock.get('in_stock') else 'hết hàng'}."
                if not stock.get("in_stock") and stock.get("restock_expected"):
                    text += f" Lịch hàng về dự kiến: {stock['restock_expected']}."
            return text + "\n", context
        if kind == "promotion":
            applied = quote.get("applied_promos") or []
            gifts = quote.get("gifts") or []
            text = f"{sku}: " + ("Ưu đãi đang áp dụng: " + ", ".join(str(item.get("promo_code")) if isinstance(item, dict) else str(item) for item in applied) + "." if applied else "Hiện không có chương trình khuyến mãi được áp dụng trong báo giá này.")
            text += " Quà tặng: " + ", ".join(str(item.get("name") or item.get("sku")) if isinstance(item, dict) else str(item) for item in gifts) + "." if gifts else " Không có quà tặng kèm."
            return text + "\n", context
        price = quote.get("final_price_vnd")
        if not isinstance(price, (int, float)):
            raise ValueError("Pricing result does not contain a final price")
        text = f"{product.get('name') if product else sku} ({sku}): giá {int(price):,} đồng".replace(",", ".")
        if kind == "product":
            text += ", " + ("còn hàng" if stock.get("in_stock") and not stock.get("discontinued") else "hiện chưa thể đặt hàng")
            if product and product.get("features"):
                text += ". Thông số: " + str(product["features"])
            presented = list(context.get("presented_products") or []) if context.get("presentation_turn_id") == state.get("turn_id") else []
            context["presentation_turn_id"] = state.get("turn_id")
            entry = {"sku": sku, "name": product.get("name") if product else sku, "price_quoted_vnd": int(price), "quoted_on": context.get("call_date")}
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
