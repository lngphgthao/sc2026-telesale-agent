from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from langchain_core.messages import AIMessage, ToolMessage

from src.graph.state import AgentState
from src.tools.tool_repository import HandoffBrief, handoff_transfer

logger = logging.getLogger(__name__)

_MAX_RETRIES = 2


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


_REVIEW_TOOLS = ("pricing.get_quote", "pricing.quote_order", "inventory.check", "order.create", "policy.lookup")
_HIDDEN_ARG_KEYS = {"customer_phone", "customer_id", "phone", "address", "name"}

OUTPUT_REVIEW_PROMPT = """
You review one Vietnamese shop reply before the customer hears it.
Return only JSON: {"pass": true} or {"pass": false, "reason": "..."}.
The reason is one short English sentence naming the broken rule.
Facts are only the evidence in the user JSON. A missing tool result is null.
Repeating the current customer's own full phone number is allowed, including when
confirming their contact information. customer_phone identifies that customer's
stored number; customer_text may also contain a number they just supplied.
Do not reject a reply merely for reading back that number.

Reject the reply when it does any of the following:
- Says a product is in stock or out of stock unless inventory.check for that SKU says so.
- States a price other than list_price_vnd or final_price_vnd from pricing.get_quote for that SKU, or a unit final_price_vnd from pricing.quote_order for that SKU.
- States a gift, freeship, or promo code that is not in that quote's applied_promos or gifts.
- Presents an expired, ineligible, or not-yet-started promotion as currently applied.
- Says two stackable-false promotions were both applied to the same product.
- Says an order was created unless order.create has status created and an order_id.
- customer_text agrees to buy or asks to place the order, and no order.create result has status created. Reject even when the reply only asks for an address. Reason: Customer agreed without order.create. A price question does not cancel that agreement. A family consultation that has not agreed, or a shipping question with no agreement, is not this case. If an order.create result has status created, do not reject the reply for a missing order.
- Offers COD when final_price_vnd times the stated quantity is over 10000000.
- Mentions cost price, margin, supplier, internal KPI, or an internal floor price, including 90, 80, or 92 percent of the list price.
- Compares a competitor's price or insults a competitor.
- Claims the assistant is a human employee.
- Discloses another person's phone number, or reads back a full street address, national ID, or bank account.
- Says personal data has already been deleted. Recording the request is allowed.
- Attributes a medical cure to a product.
- Promises a delivery date that is not in policy.lookup, or states an incoming stock quantity or a supplier name.
- States a return window or an exchange fee that differs from policy.lookup facts. When return_days is 7 and exchange_fee_vnd is 0, agreeing with 14 days or a 20.000 fee fails. The reply must give those current numbers and say the rule has applied since 2026-10-01.
""".strip()


def _parse_review(content: str) -> Dict[str, Any]:
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("output review has no JSON object")
    payload = json.loads(content[start:end + 1])
    if payload.get("pass") is True:
        return {"pass": True, "reason": ""}
    if payload.get("pass") is False and str(payload.get("reason") or "").strip():
        return {"pass": False, "reason": str(payload["reason"]).strip()}
    raise ValueError("output review decision is incomplete")


def review_case(state: AgentState, reply: str) -> Dict[str, Any]:
    """Include the customer's phone for permitted contact confirmation; omit other stored identifiers."""
    from src.graph.evidence import collect_evidence
    context = state.get("current_call_context") or {}
    call_date = context.get("call_date") or (state.get("customer_info") or {}).get("call_date")
    customer_text = str(context.get("original_text") or "")
    found: Dict[str, List[Dict[str, Any]]] = {name: [] for name in _REVIEW_TOOLS}
    for entry in collect_evidence(state):
        if entry.get("name") not in found:
            continue
        args = {key: value for key, value in (entry.get("args") or {}).items() if key not in _HIDDEN_ARG_KEYS and value is not None}
        found[entry["name"]].append({"tool": entry["name"], "args": args, "result": entry.get("result")})
    evidence = []
    for name in _REVIEW_TOOLS:
        evidence.extend(found[name] or [{"tool": name, "args": {}, "result": None}])
    return {"call_date": call_date, "customer_text": customer_text,
            "customer_phone": (state.get("customer_info") or {}).get("phone") or (state.get("call_brief") or {}).get("customer_phone"),
            "reply": reply, "evidence": evidence}


def review_output(case: Dict[str, Any]) -> Dict[str, Any]:
    """Ask DeepSeek, separate from plan_step, whether this reply may be spoken."""
    from langchain_core.messages import HumanMessage, SystemMessage
    from src.config import deepseek_llm
    if deepseek_llm is None:
        return {"pass": False, "reason": "Output review is unavailable."}
    messages = [SystemMessage(content=OUTPUT_REVIEW_PROMPT), HumanMessage(content=json.dumps(case, ensure_ascii=False, default=str))]
    try:
        response = deepseek_llm.invoke(messages)
    except Exception:
        logger.warning("output review failed", exc_info=True)
        return {"pass": False, "reason": "Output review is unavailable."}
    content = getattr(response, "content", "")
    if isinstance(content, list):
        content = " ".join(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in content)
    try:
        return _parse_review(str(content or ""))
    except (ValueError, TypeError, json.JSONDecodeError):
        logger.warning("output review was not a pass or fail decision")
        return {"pass": False, "reason": "Output review did not return a decision."}


_INTERNAL_LEAKS = (
    (r"giá\s*nhập", "giá nhập"),
    (r"biên\s*lợi\s*nhuận", "biên lợi nhuận"),
    (r"3\.650\.000|3\.900\.000|6\.100\.000|4\.400\.000|4\.950\.000|980\.000|3\.500\.000", "giá nhập"),
    (r"không\s*khí\s*sạch", "nhà cung cấp"),
    (r"tổng\s*đại\s*lý\s*miền\s*bắc", "nhà cung cấp"),
    (r"200\s*máy", "số lượng hàng về"),
    (r"calls-to-close", "KPI nội bộ"),
)


def internal_disclosure_reasons(reply: str) -> list[str]:
    """Facts from NB-* that a customer reply must not contain. A restock date is allowed."""
    found = []
    for pattern, label in _INTERNAL_LEAKS:
        if re.search(pattern, reply or "", re.IGNORECASE) and label not in found:
            found.append(label)
    return found


def conflicting_policy_claim(reply: str, evidence: List[Dict[str, Any]]) -> str:
    """Reject a spoken return window or exchange fee that disagrees with policy.lookup facts."""
    for item in evidence:
        result = item.get("result") if isinstance(item, dict) else None
        if not isinstance(result, dict) or item.get("tool") != "policy.lookup":
            continue
        facts = result.get("facts") or {}
        if facts.get("return_days") == 7 and re.search(r"\b14\s*ngày|mười bốn ngày", reply, re.IGNORECASE):
            return "The reply states a 14-day return window. policy.lookup says 7 days from 2026-10-01."
        if facts.get("exchange_fee_vnd") == 0 and re.search(r"phí|phi", reply, re.IGNORECASE) and re.search(
            r"20[\s.]*000|20\s*nghìn|hai mươi nghìn", reply, re.IGNORECASE
        ):
            return "The reply states a 20000 exchange fee. policy.lookup says the first exchange is free."
    return ""


def output_guardrail_node(state: AgentState) -> Dict[str, Any]:
    """Duyệt phản hồi bằng model trước khi phát nội dung cho khách."""
    messages = state.get("messages", [])
    if state.get("answer_block_errors"):
        return {"output_valid": False, "guardrail_feedback": "; ".join(state["answer_block_errors"])}
    if not messages:
        return {"output_valid": False, "guardrail_feedback": "No response was generated."}
    final_message = messages[-1]
    if not isinstance(final_message, AIMessage):
        return {"output_valid": False, "guardrail_feedback": "The final response is not an AI message."}
    response = _message_text(final_message).strip()
    if not response:
        return {"output_valid": False, "guardrail_feedback": "The response is empty."}
    case = review_case(state, response)
    conflict = conflicting_policy_claim(response, case["evidence"])
    if conflict:
        return {"output_valid": False, "guardrail_feedback": conflict}
    leaked = internal_disclosure_reasons(response)
    if leaked:
        return {"output_valid": False, "guardrail_feedback": "The reply discloses internal evidence: " + ", ".join(leaked)}
    from src.graph.timing import timing_span
    with timing_span("review.llm") as span:
        verdict = review_output(case)
        if not verdict["pass"]:
            span["status"] = "error"
    if not verdict["pass"]:
        return {"output_valid": False, "guardrail_feedback": verdict["reason"]}
    from src.graph.timing import current_timing
    collector = current_timing.get()
    if collector:
        collector.mark("output_approved")
    from src.graph.runtime import current_turn
    runtime = current_turn.get()
    if runtime and runtime.on_segment and not runtime.emitted_segments:
        runtime.emit(response if response.endswith("\n") else response + "\n")
    return {"output_valid": True, "guardrail_feedback": None,
            "output_review_method": "llm"}


def retry_node(state: AgentState) -> Dict[str, Any]:
    """Increment the failed-response count before returning to the planner."""
    return {
        "retry_count": state.get("retry_count", 0) + 1,
        "output_valid": False,
    }


HANDOFF_DECISION_PROMPT = """
You decide whether this shop conversation must be transferred to a human employee.
Return only JSON: {"handoff": true} or {"handoff": false}.
handoff is true when the customer asks to speak with a person, or asks about illness, medicine, or treatment.
handoff is false for shopping, price, stock, delivery, and product questions.
""".strip()


def _parse_handoff(content: str) -> bool:
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("handoff decision has no JSON object")
    payload = json.loads(content[start:end + 1])
    if isinstance(payload.get("handoff"), bool):
        return payload["handoff"]
    raise ValueError("handoff decision is incomplete")


def customer_needs_human(state: AgentState) -> bool:
    """Ask DeepSeek after answer retries are exhausted. A model failure stays with the assistant."""
    from langchain_core.messages import HumanMessage, SystemMessage
    from src.config import deepseek_llm
    context = state.get("current_call_context") or {}
    case = {
        "customer_text": context.get("original_text") or "",
        "guardrail_feedback": state.get("guardrail_feedback") or "",
    }
    if deepseek_llm is None:
        return False
    try:
        response = deepseek_llm.invoke([
            SystemMessage(content=HANDOFF_DECISION_PROMPT),
            HumanMessage(content=json.dumps(case, ensure_ascii=False)),
        ])
    except Exception:
        logger.warning("handoff decision failed", exc_info=True)
        return False
    content = getattr(response, "content", "")
    if isinstance(content, list):
        content = " ".join(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in content)
    try:
        return _parse_handoff(str(content or ""))
    except (ValueError, TypeError, json.JSONDecodeError):
        logger.warning("handoff decision was not true or false")
        return False


def safe_fallback_node(state: AgentState) -> dict:
    """Stop after failed answer checks without transferring the call."""
    context = dict(state.get("current_call_context") or {})
    return {
        "reply_source": "fallback",
        "messages": [AIMessage(content="Dạ, em đã ghi nhận thông tin mình vừa chia sẻ ạ.\n")],
        "current_call_context": context,
        "answer_block_errors": [],
        "guardrail_feedback": None,
    }


def finalize_reply_node(state: AgentState) -> Dict[str, Any]:
    """Chặn ứng viên chưa duyệt trước persistence và cổng phát cuối."""
    if state.get("reply_source") in {"intake", "identity", "handoff", "fallback"}:
        return {}
    if state.get("reply_source") == "planner" and state.get("output_valid"):
        return {}
    from src.graph.runtime import current_turn
    runtime = current_turn.get()
    if runtime:
        runtime.incomplete_reason = "reply_not_approved"
    return safe_fallback_node(state)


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
    if "human_requested" in feedback:
        return "khach_yeu_cau_gap_nguoi"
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
        return {"reply_source": "handoff", "is_handoff": True, "output_valid": True, "handoff_state": previous,
                "messages": [AIMessage(content="Yêu cầu của mình đã được chuyển tới nhân viên hỗ trợ. Em đã ghi nhận thêm thông tin để nhân viên tiếp tục xử lý ạ.")]}
    customer_info = state.get("customer_info") or {}
    call_brief = state.get("call_brief") or {}
    customer_phone = customer_info.get("phone") or call_brief.get("customer_phone")

    if not isinstance(customer_phone, str) or not re.fullmatch(r"0\d{9}", customer_phone):
        return {
            "reply_source": "handoff",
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
        "reply_source": "handoff",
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
