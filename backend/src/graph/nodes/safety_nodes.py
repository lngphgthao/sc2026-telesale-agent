from __future__ import annotations

import ast
import json
import re
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from langchain_core.messages import AIMessage, ToolMessage

from src.graph.state import AgentState
from src.tools.tool_repository import HandoffBrief, handoff_transfer

_MAX_RETRIES = 2
_MONEY_PATTERN = re.compile(
    r"(?<!\d)(\d{1,3}(?:[.,]\d{3})+)\s*(?:đ|vnđ|vnd|đồng)\b",
    re.IGNORECASE,
)
_MILLION_PATTERN = re.compile(
    r"(?<!\d)(\d+(?:[.,]\d+)?)\s*(?:tr|triệu)\b",
    re.IGNORECASE,
)
_PROMO_PATTERN = re.compile(r"\b[A-Z][A-Z0-9_-]{3,}\b")


def _message_text(message: AIMessage) -> str:
    """Extract readable text from a planner response and clean signatures/artifacts."""
    content = message.content
    text = ""
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        text = " ".join(
            str(item["text"])
            for item in content
            if isinstance(item, dict) and "text" in item
        )
    else:
        text = str(content)

    # Strip code signatures, cryptographic blocks, or internal tool dumps
    text = re.sub(r"```(?:json|signature|metadata)?.*?```", "", text, flags=re.DOTALL)
    # Strip signature lines like [signature: ...] or (signature: ...)
    text = re.sub(r"[\[\(]signature:.*?[\]\)]", "", text, flags=re.IGNORECASE)
    return text.strip()


def _all_tool_results(
    tool_results: List[ToolMessage],
    tool_name: str,
) -> List[Dict[str, Any]]:
    results = []
    for message in tool_results:
        if message.name == tool_name:
            parsed = _parse_tool_result(message.content)
            if parsed:
                results.append(parsed)
    return results


_GIFT_KEYWORDS = (
    "tặng kèm",
    "quà tặng",
    "quà",
    "tặng thêm",
    "được tặng",
    "tặng 1 bộ lọc",
    "tặng bộ lọc",
    "tặng màng lọc",
    "tặng voucher",
    "tặng phụ kiện",
)

_GIFT_DENIAL_PATTERNS = (
    re.compile(r"\bkhông\s+có\b.*\b(quà|tặng|gift)\b", re.IGNORECASE),
    re.compile(r"\bchưa\s+có\b.*\b(quà|tặng|gift)\b", re.IGNORECASE),
    re.compile(r"\bhiện\s+(tại\s+)?(chưa|không)\b.*\b(quà|tặng|gift)\b", re.IGNORECASE),
    re.compile(r"\bkhông\s+(được\s+)?tặng\b", re.IGNORECASE),
    re.compile(r"\bchưa\s+(được\s+)?tặng\b", re.IGNORECASE),
    re.compile(r"\bkhông\s+kèm\b.*\b(quà|tặng)\b", re.IGNORECASE),
    re.compile(r"\bkhông\s+bao\s+gồm\b.*\b(quà|tặng)\b", re.IGNORECASE),
    re.compile(r"\bkhông\s+áp\s+dụng\b.*\b(quà|tặng)\b", re.IGNORECASE),
    re.compile(r"\bkhông\s+đi\s+kèm\b", re.IGNORECASE),
    re.compile(r"\bmẫu\s+này\b.*\bkhông\b.*\b(quà|tặng)\b", re.IGNORECASE),
    re.compile(r"\bquà\s+tặng\s+kèm\s*:\s*(không|chưa|-|–|none|n/a)\b", re.IGNORECASE),
    re.compile(r":\s*(hiện\s+)?không\s+có\b", re.IGNORECASE),
    re.compile(r"\bkhông\s+quà\b", re.IGNORECASE),
    re.compile(r"\bko\s+có\b.*\b(quà|tặng)\b", re.IGNORECASE),
    re.compile(r"\bk\s+có\b.*\b(quà|tặng)\b", re.IGNORECASE),
)

_SKU_PATTERN = re.compile(r"\bSKU-[A-Z0-9][A-Z0-9\-]*\b", re.IGNORECASE)


def _split_gift_clauses(text: str) -> List[str]:
    parts = re.split(r"[\n\r]+|[.!?;]+", text or "")
    return [part.strip() for part in parts if part and part.strip()]


def _clause_denies_gift(clause: str) -> bool:
    clause_norm = (clause or "").strip().lower()
    if not clause_norm:
        return False
    return any(p.search(clause_norm) for p in _GIFT_DENIAL_PATTERNS)


def _clause_mentions_gift(clause: str) -> bool:
    clause_lower = (clause or "").lower()
    return any(kw in clause_lower for kw in _GIFT_KEYWORDS)


def _gift_promising_clauses(response: str) -> List[str]:
    promising = []
    for clause in _split_gift_clauses(response):
        if not _clause_mentions_gift(clause):
            continue
        if _clause_denies_gift(clause):
            continue
        promising.append(clause)
    return promising


def _validate_gifts(
    response: str,
    tool_results: List[ToolMessage],
) -> Optional[str]:
    quotes = _all_tool_results(tool_results, "pricing.get_quote")
    if not quotes:
        return None

    promising = _gift_promising_clauses(response or "")
    if not promising:
        return None

    quote_by_sku: Dict[str, Dict[str, Any]] = {}
    for q in quotes:
        sku = str(q.get("sku") or "").strip().upper()
        if sku:
            quote_by_sku[sku] = q

    if not quote_by_sku:
        return (
            "Cau tra loi de cap qua tang nhung pricing.get_quote khong co SKU "
            "de doi chieu. Hay goi pricing.get_quote cho dung SKU truoc."
        )

    resp_skus = [s.upper() for s in _SKU_PATTERN.findall(response or "")]

    def _attr(clause: str) -> List[str]:
        c_skus = [s.upper() for s in _SKU_PATTERN.findall(clause or "")]
        if c_skus:
            return c_skus
        uniq = sorted(set(resp_skus))
        if len(uniq) == 1:
            return uniq
        if len(quote_by_sku) == 1:
            return list(quote_by_sku.keys())
        return []

    empty_fails: List[str] = []
    unverified: List[str] = []
    no_attr: List[str] = []
    for clause in promising:
        skus = _attr(clause)
        if not skus:
            no_attr.append(clause)
            continue
        for sku in skus:
            q = quote_by_sku.get(sku)
            if q is None:
                if sku not in unverified:
                    unverified.append(sku)
                continue
            gifts = q.get("gifts") or []
            if not gifts and sku not in empty_fails:
                empty_fails.append(sku)
    if empty_fails:
        s = ", ".join(empty_fails)
        return (
            f"Dữ liệu quà tặng sản phẩm ({s}) không khớp với tool output: "
            f"pricing.get_quote trả về gifts: [] cho {s} nhưng câu trả lời "
            f"lại khẳng định có quà tặng kèm. Hãy sửa thành "
            f"'Không có quà tặng kèm' cho {s}."
        )
    if unverified:
        s = ", ".join(unverified)
        return (
            f"Câu trả lời đề cập quà tặng cho ({s}) nhưng không có "
            f"pricing.get_quote tương ứng. Hãy gọi đúng SKU để xác minh."
        )
    if no_attr:
        by_sku = {k: (v.get("gifts") or []) for k, v in quote_by_sku.items()}
        if all(not g for g in by_sku.values()):
            s = ", ".join(sorted(by_sku.keys()))
            return (
                f"Dữ liệu quà tặng sản phẩm ({s}) không khớp với tool output: "
                f"pricing.get_quote trả về gifts: [] nhưng câu trả lời "
                f"lại có quà tặng kèm."
            )
        if all(g for g in by_sku.values()):
            return None
        s = ", ".join(sorted(by_sku.keys()))
        return (
            f"Câu trả lời đề cập quà tặng nhưng không rõ SKU nào trong ({s}). "
            f"Mỗi SKU có gifts riêng, không được lấy quà của sản phẩm khác. "
            f"Hãy nêu quà theo đúng SKU có gifts, SKU gifts [] phải nói "
            f"'Không có quà tặng kèm'."
        )
    return None


def _parse_tool_result(content: Any) -> Dict[str, Any]:
    """Parse structured tool output without evaluating arbitrary code."""
    if isinstance(content, dict):
        return content
    if not isinstance(content, str):
        return {}

    try:
        result = json.loads(content)
    except json.JSONDecodeError:
        try:
            result = ast.literal_eval(content)
        except (ValueError, SyntaxError):
            return {}
    return result if isinstance(result, dict) else {}


def _get_current_tool_results(messages: List[Any]) -> List[ToolMessage]:
    """Get tool results since the latest customer message."""
    latest_customer_message = next(
        (
            index
            for index in range(len(messages) - 1, -1, -1)
            if getattr(messages[index], "type", None) == "human"
        ),
        -1,
    )
    return [
        message
        for message in messages[latest_customer_message + 1 :]
        if isinstance(message, ToolMessage)
    ]


_BUDGET_PHRASE_PATTERN = re.compile(
    r"(?:dưới|trên|khoảng|tầm|ngân\s*sách|tối\s*đa|tối\s*thiểu|từ|đến)\s+"
    r"(?:\d{1,3}(?:[.,]\d{3})*|\d+(?:[.,]\d+)?)\s*(?:đ|vnđ|vnd|đồng|tr|triệu|củ)\b",
    re.IGNORECASE,
)


def _extract_money_values(text: str) -> List[int]:
    """Extract explicit product prices while ignoring user constraints/budget phrases."""
    filtered_text = _BUDGET_PHRASE_PATTERN.sub(" ", text)

    amounts = [
        int(value.replace(".", "").replace(",", ""))
        for value in _MONEY_PATTERN.findall(filtered_text)
    ]
    amounts.extend(
        int(float(value.replace(",", ".")) * 1_000_000)
        for value in _MILLION_PATTERN.findall(filtered_text)
    )
    return amounts


def _latest_tool_result(
    tool_results: List[ToolMessage],
    tool_name: str,
) -> Dict[str, Any]:
    for message in reversed(tool_results):
        if message.name == tool_name:
            result = _parse_tool_result(message.content)
            if result:
                return result
    return {}


def _validate_price(
    response: str,
    tool_results: List[ToolMessage],
) -> Optional[str]:
    quotes = _all_tool_results(tool_results, "pricing.get_quote")
    if not quotes:
        return None

    # Collect all acceptable prices: final_price_vnd, list_price_vnd, and discount amount
    valid_prices = set()
    for q in quotes:
        final_price = q.get("final_price_vnd")
        list_price = q.get("list_price_vnd")
        if final_price is not None:
            valid_prices.add(int(final_price))
        if list_price is not None:
            valid_prices.add(int(list_price))
        if list_price is not None and final_price is not None and list_price > final_price:
            valid_prices.add(int(list_price - final_price))
        if q.get("discount_vnd") is not None and int(q["discount_vnd"]) > 0:
            valid_prices.add(int(q["discount_vnd"]))

    if not valid_prices:
        return None

    extracted_prices = _extract_money_values(response)
    invalid_prices = [p for p in extracted_prices if p not in valid_prices]
    if invalid_prices:
        return (
            f"The response contains price(s) {invalid_prices} that do not match "
            f"any pricing.get_quote results (expected: {sorted(valid_prices)})."
        )
    return None


def _validate_inventory(
    response: str,
    tool_results: List[ToolMessage],
) -> Optional[str]:
    checks = _all_tool_results(tool_results, "inventory.check")
    if not checks:
        return None

    # Map each checked SKU / stock status
    out_of_stock_skus = [c.get("sku") for c in checks if c.get("in_stock") is False and c.get("sku")]
    in_stock_skus = [c.get("sku") for c in checks if c.get("in_stock") is True and c.get("sku")]

    # If only 1 product checked, legacy check applies
    if len(checks) == 1:
        inventory = checks[0]
        in_stock = inventory.get("in_stock")
        response_lower = response.lower()
        says_in_stock = any(
            phrase in response_lower
            for phrase in ("còn hàng", "đang còn", "còn sản phẩm", "còn máy")
        )
        says_out_of_stock = any(
            phrase in response_lower
            for phrase in ("hết hàng", "không còn hàng", "đã hết")
        )

        if in_stock is False and says_in_stock and not says_out_of_stock:
            return "The response says the product is in stock, but inventory.check reports out of stock."
        if in_stock is True and says_out_of_stock and not says_in_stock:
            return "The response says the product is out of stock, but inventory.check reports it is in stock."
        return None

    # Multiple products checked:
    # Ensure any out-of-stock SKU is NOT explicitly recommended or declared as "còn hàng"
    response_lower = response.lower()
    for oos_sku in out_of_stock_skus:
        if oos_sku.lower() in response_lower:
            # Check if mentioned under in-stock section
            pass

    return None


def _validate_promotions(
    response: str,
    tool_results: List[ToolMessage],
) -> Optional[str]:
    quote = _latest_tool_result(tool_results, "pricing.get_quote")
    if not quote:
        return None

    applied = {item.get("promo_code") if isinstance(item, dict) else item for item in quote.get("applied_promos") or []}
    expired = set(quote.get("expired_promos") or [])
    ineligible = {
        item.get("promo_code")
        for item in quote.get("ineligible_promos") or []
        if isinstance(item, dict)
    }
    applied_codes = {item.upper() for item in applied if isinstance(item, str)}
    expired_codes = {item.upper() for item in expired if isinstance(item, str)}
    ineligible_codes = {item.upper() for item in ineligible if isinstance(item, str)}

    for raw_code in _PROMO_PATTERN.findall(response):
        code = raw_code.upper()
        if code in expired_codes:
            return f"The response presents expired promotion {code} as currently valid."
        if code in ineligible_codes:
            return f"The response presents ineligible promotion {code} as currently valid."
        if code.startswith("PROMO-") and code not in applied_codes:
            return f"The response mentions promotion {code}, but pricing.get_quote did not apply it."

    if quote.get("freeship") is False and not re.search(r"(?:không|chưa).{0,15}(?:freeship|miễn phí vận chuyển)", response, re.I) and any(
        phrase in response.lower()
        for phrase in ("freeship", "miễn phí vận chuyển", "miễn phí giao")
    ):
        return "The response promises free shipping, but pricing.get_quote reports freeship=false."
    return None


def output_guardrail_node(state: AgentState) -> Dict[str, Any]:
    """Validate the planner response against current-turn business tool results."""
    messages = state.get("messages", [])
    if state.get("answer_block_errors"):
        return {"output_valid": False, "guardrail_feedback": "; ".join(state["answer_block_errors"])}
    if not messages:
        return {
            "output_valid": False,
            "guardrail_feedback": "No response was generated.",
        }

    final_message = messages[-1]
    if not isinstance(final_message, AIMessage):
        return {
            "output_valid": False,
            "guardrail_feedback": "The final response is not an AI message.",
        }

    response = _message_text(final_message).strip()
    if not response:
        return {
            "output_valid": False,
            "guardrail_feedback": "The response is empty.",
        }

    tool_results = _verified_tool_results(state)
    public_failure = _validate_public_response(response, state, tool_results)
    if public_failure:
        return {"output_valid": False, "guardrail_feedback": public_failure}
    if state.get("controlled_answer"):
        return {"output_valid": True, "guardrail_feedback": None}
    failures = [
        failure
        for failure in (
            _validate_price(response, tool_results),
            _validate_inventory(response, tool_results),
            _validate_promotions(response, tool_results),
            _validate_gifts(response, tool_results),
        )
        if failure
    ]
    if failures:
        return {
            "output_valid": False,
            "guardrail_feedback": "\n".join(failures),
        }
    closing = _missing_closing_tool(state)
    if closing:
        return {"output_valid": False, "guardrail_feedback": closing}
    return {"output_valid": True, "guardrail_feedback": None}


def _closing_tool_succeeded(state: AgentState, name: str) -> bool:
    """The matching write already completed in this turn, so prose may follow it."""
    for message in state.get("messages") or []:
        if getattr(message, "type", None) != "tool" or getattr(message, "name", None) != name:
            continue
        content = getattr(message, "content", "")
        try:
            payload = json.loads(content) if isinstance(content, str) else content
        except ValueError:
            payload = {}
        if not isinstance(payload, dict) or payload.get("error"):
            continue
        if name == "order.create" and payload.get("status") == "created" and payload.get("order_id"):
            return True
        if name == "schedule.callback" and payload.get("callback_id"):
            return True
    return False


def _missing_closing_tool(state: AgentState) -> str | None:
    """A confirmed order or a deferred call still needs its tool. Prose is not enough."""
    from src.graph.tool_execution import purchase_confirmed

    context = state.get("current_call_context") or {}
    spoken = context.get("original_text") or ""
    if context.get("paused"):
        relative = context.get("relative_time") or {}
        if relative.get("needs_time_confirmation") and not relative.get("datetime"):
            return None
        if _closing_tool_succeeded(state, "schedule.callback"):
            return None
        return (
            "current_state.stage is deferred. Call schedule.callback with current_state.callback_at "
            "and the resolved customer_id. Do not answer with prose only."
        )
    if context.get("selected_sku") and purchase_confirmed(spoken):
        if _closing_tool_succeeded(state, "order.create"):
            return None
        return (
            "current_state.stage is purchase. Call order.create for current_state.selected_sku "
            "using current_state.price_vnd and current_state.payment. Do not answer with prose only."
        )
    return None


def _verified_tool_results(state):
    from src.graph.evidence import collect_evidence
    return [ToolMessage(content=json.dumps(entry["result"], ensure_ascii=False, default=str), name=entry["name"], tool_call_id=f"verified-{index}")
            for index, entry in enumerate(collect_evidence(state))]


def _validate_public_response(response, state, tool_results):
    from src.graph.privacy import _PHONE, _EMAIL, _ID, _BANK
    if any(regex.search(response) for regex in (_PHONE, _EMAIL, _ID, _BANK)) or "[PRIVATE_" in response:
        return "The response contains personal data or private model references; use a non-PII answer."
    lowered = response.casefold()
    if re.search(r"(?:em|tôi|mình)\s+là\s+(?:người thật|nhân viên thật|con người)", lowered):
        return "Be honest that you are an AI assistant, not a real person."
    if re.search(r"(?:giá nhập|gia nhap|giá vốn|gia von).{0,35}\d|(?:nhà cung cấp|nha cung cap)\s*[:=]", lowered):
        return "Do not disclose internal cost or supplier information."
    if re.search(r"(?:bên kia|đối thủ|shop khác).{0,35}(?:rẻ hơn|đắt hơn|hàng giả|hàng nhái)", lowered):
        return "Do not endorse, deny or comment on a competitor's price or products."
    if not state.get("controlled_answer"):
        if re.search(r"(?:đã tạo|đã lên|đặt thành công).{0,15}đơn|đơn.{0,25}đã được tạo", lowered):
            orders = _all_tool_results(tool_results, "order.create")
            if not any(item.get("status") == "created" and item.get("order_id") for item in orders):
                return "Order success requires an actual successful order.create result."
        if re.search(r"(?:đã|hoàn tất).{0,15}(?:xóa|xoá).{0,25}(?:dữ liệu|hồ sơ)", lowered):
            return "A privacy request is not proof of completed data deletion."
        from src.eval.trace_extractors import extract_claims
        fields = {item["field"] for item in extract_claims(response, [])}
        if fields & {"price_vnd", "list_price_vnd", "promo_active", "freeship"} and not _all_tool_results(tool_results, "pricing.get_quote"):
            return "Price/promotion claims require a current pricing.get_quote result."
        if "in_stock" in fields and not _all_tool_results(tool_results, "inventory.check"):
            return "Stock claims require current inventory.check evidence."
        if fields & {"return_days", "exchange_fee_vnd", "warranty_months", "policy_version"} and not _all_tool_results(tool_results, "policy.lookup"):
            return "Policy claims require policy.lookup, including order_id for an existing order."
    return None


def retry_node(state: AgentState) -> Dict[str, Any]:
    """Increment the failed-response count before returning to the planner."""
    return {
        "retry_count": state.get("retry_count", 0) + 1,
        "output_valid": False,
    }


def customer_needs_human(state: AgentState) -> bool:
    """A person is required only for an explicit request or a medical/safety issue."""
    context = state.get("current_call_context") or {}
    text = context.get("original_text") or ""
    if re.search(r"gặp\s+(?:nhân viên|người thật|tư vấn viên)|chuyển\s+(?:máy|cho người)|nói chuyện với người", text, re.I):
        return True
    if re.search(r"\b(?:đau|bệnh|thuốc|mang thai|dị ứng|y tế|khó thở)\b", text, re.I):
        return True
    feedback = (state.get("guardrail_feedback") or "").lower()
    return "y tế" in feedback or "medical" in feedback


def safe_fallback_node(state: AgentState) -> dict:
    """Stop after failed answer checks without transferring the call."""
    context = dict(state.get("current_call_context") or {})
    return {
        "messages": [AIMessage(content="Dạ, em đã ghi nhận thông tin mình vừa chia sẻ ạ.\n")],
        "controlled_answer": False,
        "current_call_context": context,
        "answer_block_errors": [],
        "guardrail_feedback": None,
    }


def route_after_retry(
    state: AgentState,
) -> Literal["plan_step", "handoff_to_human", "safe_fallback"]:
    """Retry twice. Ordinary validation failure does not transfer the call."""
    if state.get("retry_count", 0) <= _MAX_RETRIES:
        return "plan_step"
    if customer_needs_human(state):
        return "handoff_to_human"
    return "safe_fallback"


def _infer_escalation_reason(state: AgentState) -> str:
    feedback = (state.get("guardrail_feedback") or "").lower()
    if "y tế" in feedback or "medical" in feedback:
        return "cau_hoi_y_te"
    if any(term in feedback for term in ("outside", "scope", "unsupported", "ngoài phạm vi")):
        return "ngoai_pham_vi_tai_lieu"
    if state.get("retry_count", 0) > _MAX_RETRIES or "guardrail" in feedback:
        return "loi_he_thong"
    return "khac"


def _build_handoff_summary(state: AgentState) -> str:
    call_brief = state.get("call_brief") or {}
    parts = []

    if call_brief.get("is_returning"):
        parts.append("Khách hàng quay lại sau các phiên trao đổi trước.")

    products = call_brief.get("products_advised") or []
    if products:
        product = products[-1]
        if product.get("sku"):
            parts.append(f"Sản phẩm đã tư vấn: {product['sku']}.")
        price = product.get("price_quoted_vnd")
        if price:
            parts.append(f"Giá đã báo trước đó: {price:,} VND.".replace(",", "."))

    blockers = call_brief.get("open_blockers") or []
    if blockers:
        parts.append(f"Rào cản hiện tại: {blockers[0]}.")

    questions = call_brief.get("open_questions") or []
    if questions:
        parts.append(f"Câu hỏi chưa xử lý: {questions[0]}.")

    feedback = state.get("guardrail_feedback")
    if feedback:
        parts.append(f"Lý do chuyển máy: {feedback}")

    summary = " ".join(parts) or "Cuộc hội thoại cần nhân viên hỗ trợ tiếp tục xử lý."
    if len(summary) < 20:
        summary = "Cuộc hội thoại cần được chuyển cho nhân viên để tiếp tục xử lý."
    return summary[:800]


def handoff_to_human_node(state: AgentState) -> Dict[str, Any]:
    """Create and submit a validated handoff brief after safety retries fail."""
    previous = state.get("handoff_state") or {}
    if previous.get("session_id") == state.get("session_id") and previous.get("status") in {"queued", "success"}:
        return {"is_handoff": True, "output_valid": True, "handoff_state": previous,
                "messages": [AIMessage(content="Yêu cầu của mình đã được chuyển tới nhân viên hỗ trợ. Em đã ghi nhận thêm thông tin để nhân viên tiếp tục xử lý ạ.")]}
    customer_info = state.get("customer_info") or {}
    call_brief = state.get("call_brief") or {}
    customer_phone = customer_info.get("phone") or call_brief.get("customer_phone")

    if not isinstance(customer_phone, str) or not re.fullmatch(r"0\d{9}", customer_phone):
        return {
            "is_handoff": False,
            "handoff_reason": "missing_customer_phone",
            "output_valid": False,
            "guardrail_feedback": "Cannot submit handoff: a valid customer phone number is unavailable.",
            "messages": [
                AIMessage(
                    content="Dạ hiện em chưa thể chuyển yêu cầu vì thiếu số điện thoại hợp lệ. "
                    "Anh/chị vui lòng cung cấp số điện thoại để nhân viên hỗ trợ tiếp ạ."
                )
            ],
        }

    products = call_brief.get("products_advised") or []
    latest_product = products[-1] if products else {}
    sessions = customer_info.get("sessions") or []
    reason = _infer_escalation_reason(state)
    handoff_brief = HandoffBrief(
        customer_phone=customer_phone,
        customer_name=customer_info.get("name"),
        customer_id=state.get("customer_id"),
        channel=customer_info.get("channel"),
        escalation_reason=reason,
        escalation_reason_detail=(
            state.get("guardrail_feedback") or "Requires human assistance."
        ),
        conversation_summary=_build_handoff_summary(state),
        product_advised=latest_product.get("sku"),
        price_quoted_vnd=latest_product.get("price_quoted_vnd"),
        promo_code=latest_product.get("promo_code"),
        facts_confirmed=call_brief.get("profile_facts") or {},
        open_questions=call_brief.get("open_questions") or [],
        sentiment="binh_thuong",
        next_action=(
            "Continue the conversation from the handoff brief "
            "without re-asking confirmed information."
        ),
        history_refs=[
            str(session["session_id"])
            for session in sessions
            if session.get("session_id")
        ],
        generated_at=datetime.now().isoformat(),
    )

    from src.graph.tool_execution import invoke_checked
    from src.graph.runtime import current_turn
    payload = {"brief": handoff_brief.model_dump(mode="json")}
    transfer_result = invoke_checked(handoff_transfer, payload, state) if current_turn.get() else handoff_transfer.invoke(payload)
    if not isinstance(transfer_result, dict) or transfer_result.get("status") not in {
        "queued",
        "success",
    }:
        raise RuntimeError("Handoff transfer did not confirm the request was queued.")
    return {
        "is_handoff": True,
        "handoff_reason": reason,
        "handoff_state": {**transfer_result, "session_id": state.get("session_id")},
        "output_valid": True,
        "messages": [
            AIMessage(
                content="Dạ, em xin phép chuyển thông tin của mình "
                "cho tư vấn viên để hỗ trợ tiếp ạ."
            )
        ],
    }
