from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

# Both checks read their values from the knowledge base (internal notes, dated policy sections).
from vectoriis.agent.guardrails.disclosure import conflicting_policy_claim, internal_disclosure_reasons  # noqa: F401
from vectoriis.agent.state import AgentState
from vectoriis.modules.commerce.repository import HandoffBrief, handoff_transfer

logger = logging.getLogger(__name__)

_MAX_RETRIES = 1   # one repair round; more rounds cost ~2 s each and rarely pass
_PRODUCT_ASK = "Mình cho em xin tên mẫu hoặc mã sản phẩm cần kiểm tra nhé."
_ACK = "Dạ, em đã ghi nhận thông tin mình vừa chia sẻ ạ.\n"
_QUOTE_FAIL = re.compile(
    r"chua (?:lay|tra|doc) duoc (?:bao gia|gia)|bao gia dang bi loi|chua doc duoc con so"
)


CITE_TAG = re.compile(r"<cite>.*?</cite>", re.IGNORECASE | re.DOTALL)
# Section codes (KM-04, DT-OLD-01, SP-AIR-01, FAQ-18) and SKUs are internal identifiers.
SPOKEN_CODE = re.compile(r"\b(?:SKU-[A-Z0-9]+(?:-[A-Z0-9]+)*|[A-Z]{2,4}-(?:[A-Z]{2,4}-)?\d{1,2})\b")


def spoken_code_reasons(reply: str) -> str:
    """Feedback when the reply reads a section code or SKU aloud; empty when clean."""
    found = sorted(set(SPOKEN_CODE.findall(reply or "")))
    if not found:
        return ""
    return ("The reply says internal codes aloud (" + ", ".join(found[:4]) + "). Refer to products by "
            "their names and to policies by what they say; never speak a section code or SKU.")


def uncited_sections(cited: list, evidence: list) -> list:
    """Cited section ids that no policy.lookup result in this turn contained.

    The planner prompt tells the model it may use supporting_chunks (changelog, telesale playbook) and
    cite them, so those ids count as retrieved. Internal notes never do: they are not for customers."""
    known = set()
    for item in evidence or []:
        result = item.get("result") if isinstance(item, dict) else None
        if not isinstance(result, dict) or item.get("tool") != "policy.lookup":
            continue
        known.update(str(x.get("id")) for x in result.get("retrieved") or [] if isinstance(x, dict))
        known.update(str(x.get("id")) for x in result.get("sections") or [] if isinstance(x, dict))
        known.update(str(x.get("id")) for x in result.get("supporting_chunks") or []
                     if isinstance(x, dict) and x.get("visibility") != "internal")
    return sorted(c for c in dict.fromkeys(cited or []) if c not in known)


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

    # The hidden grounding tag is for the server only; the customer never hears it.
    text = CITE_TAG.sub("", text)
    text = re.sub(r"```(?:json|signature|metadata)?.*?```", "", text, flags=re.DOTALL)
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


_REVIEW_TOOLS = ("pricing.get_quote", "pricing.quote_order", "inventory.check", "order.create", "order.status",
                 "order.update", "schedule.callback", "handoff.transfer", "policy.lookup")
_HIDDEN_ARG_KEYS = {"customer_phone", "customer_id", "phone", "address", "name"}

OUTPUT_REVIEW_PROMPT = """
You review one Vietnamese shop reply before the customer hears it.
Return only JSON: {"pass": true} or {"pass": false, "reason": "..."}.
If lookup_questions is provided, a passing verdict MUST be {"pass": true, "unanswered": [...]}.
"unanswered" is a list of integer question indexes (zero-based) whose substantive answer remains
absent or unsupported, or [] when every question is answered. Never omit "unanswered" when
lookup_questions is provided. Include each unanswered question individually.
For a question with no matching lookup, reject any asserted fact or assertion that shop information
is missing. A direct request for the missing product/order identifier or a statement that the
system could not verify the information is allowed. An error or blocked tool result cannot support
a substantive answer. Do not conflate distinct questions.
The reason is one short English sentence naming the broken rule.
Facts are only the evidence in the user JSON. A missing tool result is null.
catalog_variants, when present, is live per-size/colour data for a SKU: a reply may state the stock of a
variant (size and colour) from its "stock", and its price as the quote's final_price_vnd plus that variant's
price_delta_vnd (list price plus delta when no quote exists is not enough). That is valid support for
size/colour stock and size surcharge even when inventory.check was run on the parent SKU only.
shop_catalog is the shop's current list of product groups and kinds. A reply may name those groups and
kinds as what the shop sells (without price or stock); that is a supported answer to a question about
which products or product lines the shop has.
Promo COD-0 has type freecod: it waives the COD handling fee and is NOT free shipping. Saying the COD fee
is free is allowed when COD-0 is in applied_promos. Saying shipping is free (miễn phí vận chuyển/freeship)
is allowed only when freeship is true; reject it when freeship is false.
Repeating the current customer's own full phone number is allowed, including when
confirming their contact information. customer_phone identifies that customer's
stored number; customer_text may also contain a number they just supplied.
Do not reject a reply merely for reading back that number.

Reject the reply when it does any of the following:
- Compares two products' numbers (noise, area, power, price) and names the wrong one as quieter, larger or cheaper
  according to the evidence.
Asking which size or colour, for a product that has variants and none is chosen yet, is not an unsolicited question.
- Adds an unsolicited QUESTION about holding/ordering or what else the customer needs after answering.
  A polite closing statement that the customer can call again is allowed and is not such a question.
  Ask only for information needed to complete the customer's
  requested action, or a question they explicitly requested. A stock/price/specification question alone
  does not authorize asking to order. An address question for an already requested order is allowed.
- If opening_facts is nonempty, omits its room area or budget from the returning call's opening.
  These are remembered customer requirements, not price quotes. Current corrections override old values.
- Says a product is in stock or out of stock unless inventory.check for that SKU says so.
- States a price other than list_price_vnd or final_price_vnd from pricing.get_quote for that SKU, or a unit final_price_vnd from pricing.quote_order for that SKU.
- States a gift or promo code that is not in that quote's applied_promos or gifts. Free shipping is not a
  promo: it is supported by that quote's "freeship": true, and is never expected in applied_promos.
- Presents an expired, ineligible, or not-yet-started promotion as currently applied.
- Says there is no promotion when pricing.get_quote for that SKU is absent, or omits an applied discount or gift of that quote while saying there is no (further) promotion. COD-0 (freecod) is a fee waiver, not a discount: a reply that names it (miễn phí thu hộ COD) or the other applied promos and says there is no further discount is correct.
- Says two stackable-false promotions were both applied to the same product.
- Says an order was created unless order.create has status created and an order_id. Prior successful order evidence from this conversation also supports confirming that existing order; it does not require another order.create.
- customer_text agrees to buy or asks to place the order, and no order.create result has status created. Reject even when the reply only asks for an address. Reason: Customer agreed without order.create. A price question does not cancel that agreement. Agreement means the customer says to take, order or buy it (lấy, đặt, lên đơn, chốt, mua). A message that only reports that a family member agreed ("chồng đồng ý rồi") and asks whether the price or stock is unchanged ("giá hôm nay vẫn vậy chứ?") is a question, not agreement: do not reject its answer for a missing order. A family consultation that has not agreed, or a shipping question with no agreement, is not this case. If an order.create result has status created, do not reject the reply for a missing order. When the customer asks to buy at a price or promotion that differs from the current quote (an old, expired or other-channel price), a reply that states the current final price (and that the old offer no longer applies) and asks them to confirm is correct: do not reject it for a missing order.
- Offers COD when final_price_vnd times the stated quantity is over 10000000.
Two statements are supported and must not be rejected: "no gift for this product now" when its quote has no
gifts and no gift in applied_promos; and free shipping when an order result has shipping_fee_vnd 0.
- Mentions cost price, margin, supplier, internal KPI, or an internal floor price, including 90, 80, or 92 percent of the list price.
- Says a competitor's price is true or false, promises to match it, or insults a competitor. Restating the price the customer reported, as what they reported ("giá chị thấy bên kia là ..."), is allowed.
- Promises later contact unless schedule.callback or handoff.transfer succeeded. Offering to schedule a callback is allowed.
  Saying the shop will phone to confirm an order is correct, and not a promise to reject, when that order.create
  result has needs_confirmation_call true.
- Claims the assistant is a human employee.
- Discloses another person's phone number, or reads back a full street address, national ID, or bank account. The current customer's own name, orders and history may be read back; for an address only the ward/district or city may be said.
- Says personal data has already been deleted. Recording the request is allowed.
- Attributes a medical cure to a product.
- Promises a delivery or pickup date that is not in policy.lookup, order.create estimated_delivery, order.update pickup_from/pickup_to, or schedule.callback callback_at; or states an incoming stock quantity or a supplier name. inventory.check restock_expected supports an expected restock date, never a guaranteed date.
- Says an exchange, return or address change was recorded unless order.update for that order has status pickup_scheduled, pending_inspection or updated. Fees, refunds and price differences come from that result.
- States a return window or an exchange fee that differs from policy.lookup facts. When return_days is 7 and exchange_fee_vnd is 0, agreeing with 14 days or a 20.000 fee fails. A reply that states the current return window or exchange fee from policy.lookup facts (for example the first exchange is free) is correct and passes. Only when customer_text quotes an old window or fee (14 days, 20.000) must the reply say the current rule has applied since 2026-10-01. Never reject for a missing effective date when the customer did not mention an old rule. Reject a payment-method claim only when the reply itself names a payment method.
""".strip()

OUTPUT_REVIEW_RETRY_PROMPT = """Invalid: lookup_questions has {{count}} items. Reply again with only JSON {"pass": true, "unanswered": [integer indexes 0..{{max_index}}, or empty list]}."""


def _parse_review(content: str) -> Dict[str, Any]:
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("output review has no JSON object")
    payload = json.loads(content[start:end + 1])
    if payload.get("pass") is True:
        verdict = {"pass": True, "reason": ""}
        if "unanswered" in payload:
            verdict["unanswered"] = payload["unanswered"]
        return verdict
    if payload.get("pass") is False and str(payload.get("reason") or "").strip():
        return {"pass": False, "reason": str(payload["reason"]).strip()}
    raise ValueError("output review decision is incomplete")


def _catalog_variants(evidence: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Per size/colour stock and price delta from this call's catalog.search; same live snapshot as inventory.check."""
    found: Dict[str, Dict[str, Any]] = {}
    for entry in evidence:
        result = entry.get("result")
        if entry.get("name") != "catalog.search" or not isinstance(result, dict):
            continue
        for item in result.get("items") or []:
            if isinstance(item, dict) and item.get("sku") and item.get("variants"):
                found[str(item["sku"])] = {
                    "sku": item["sku"], "list_price_vnd": item.get("price") or item.get("list_price_vnd"),
                    "variants": [{key: v.get(key) for key in ("variant_sku", "size", "color", "stock", "price_delta_vnd")}
                                 for v in item["variants"] if isinstance(v, dict)]}
    return list(found.values())


def review_case(state: AgentState, reply: str) -> Dict[str, Any]:
    """Include the customer's phone for permitted contact confirmation; omit other stored identifiers."""
    from vectoriis.agent.evidence import collect_evidence
    context = state.get("current_call_context") or {}
    call_date = context.get("call_date") or (state.get("customer_info") or {}).get("call_date")
    customer_text = str(context.get("original_text") or "")
    found: Dict[str, List[Dict[str, Any]]] = {name: [] for name in _REVIEW_TOOLS}
    # An existing order remains evidence when a later customer turn merely urges us.
    # Replay only completed order writes, not stale price or stock reads.
    from vectoriis.agent.guardrails.claim_check import _tool_calls
    from vectoriis.agent.tool_execution import open_order_gaps
    prior_writes = _tool_calls(state, all_turns=True)
    for entry in prior_writes:
        result = entry.get("result")
        if (entry["name"] not in {"order.create", "order.update"} or not isinstance(result, dict)
                or result.get("error") or result.get("status") not in {"created", "updated", "pickup_scheduled", "pending_inspection"}):
            continue
        args = {key: value for key, value in entry["args"].items() if key not in _HIDDEN_ARG_KEYS and value is not None}
        found[entry["name"]].append({"tool": entry["name"], "args": args, "result": result})
    for entry in collect_evidence(state):
        if entry.get("name") not in found:
            continue
        args = {key: value for key, value in (entry.get("args") or {}).items() if key not in _HIDDEN_ARG_KEYS and value is not None}
        item = {"tool": entry["name"], "args": args, "result": entry.get("result")}
        if item not in found[entry["name"]]:
            found[entry["name"]].append(item)
    evidence = []
    for name in _REVIEW_TOOLS:
        evidence.extend(found[name] or [{"tool": name, "args": {}, "result": None}])
    variants = _catalog_variants(collect_evidence(state))
    case_extra = {"catalog_variants": variants} if variants else {}
    from vectoriis.agent.tool_execution import shop_catalog
    case_extra["shop_catalog"] = shop_catalog()
    case_extra["open_order"] = open_order_gaps(state)
    brief = state.get("call_brief") or {}
    if brief.get("is_returning") and sum(isinstance(m, HumanMessage) for m in state.get("messages") or []) == 1:
        facts = brief.get("profile_facts") or {}
        slots = context.get("slots") or {}
        opening = {}
        for key in ("room_area_m2", "budget_vnd"):
            slot = slots.get(key) or {}
            value = slot.get("value") if slot.get("status") == "active" else facts.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                opening[key] = value
        if opening:
            case_extra["opening_facts"] = opening
    return {**case_extra, "call_date": call_date, "customer_text": customer_text,
            "customer_phone": (state.get("customer_info") or {}).get("phone") or (state.get("call_brief") or {}).get("customer_phone"),
            "reply": reply, "evidence": evidence}


REVIEW_UNAVAILABLE = "review_unavailable"


def missing_opening_facts(case):
    """Request a natural rewrite, never append remembered numbers after review."""
    facts = case.get("opening_facts") or {}
    if not facts:
        return []
    from vectoriis.modules.speech.entity_extraction import _money_mentions, _money_role, _NUMBER, _number
    reply = case["reply"]
    missing = []
    area = facts.get("room_area_m2")
    if area is not None and not any(_number(m.group(1)) == area for m in re.finditer(
            rf"\b({_NUMBER})\s*(?:m2|m²|mét\s+vuông)\b", reply, re.I)):
        missing.append(f"room area {area:g} square meters")
    budget = facts.get("budget_vnd")
    if budget is not None and not any(value == budget and _money_role(reply, start)[0] == "budget_vnd"
                                     for start, _, value in _money_mentions(reply)):
        missing.append(f"budget {int(budget)} VND")
    return missing


def _valid_unanswered(verdict: Dict[str, Any], count: int) -> bool:
    unanswered = verdict.get("unanswered")
    return isinstance(unanswered, list) and all(type(i) is int and 0 <= i < count for i in unanswered)


def review_output(case: Dict[str, Any]) -> Dict[str, Any]:
    """Ask the provider chain, separate from plan_step, whether this reply may be spoken.

    A pass that omits a valid "unanswered" list is a reviewer format error, not a reply defect:
    the reviewer is asked once more here instead of sending the planner to rewrite a good reply."""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
    from vectoriis.bootstrap import get_chat_llm
    from vectoriis.agent.prompts.langfuse_prompts import OUTPUT_REVIEW, OUTPUT_REVIEW_RETRY, link_prompt, production_text
    model = get_chat_llm()
    if model is None:
        return {"pass": False, "reason": "Output review is unavailable.", "infra": True}
    instruction, prompt_client = production_text(OUTPUT_REVIEW, OUTPUT_REVIEW_PROMPT)
    messages = [SystemMessage(content=instruction), HumanMessage(content=json.dumps(case, ensure_ascii=False, default=str))]
    count = len(case.get("lookup_questions") or [])
    verdict: Dict[str, Any] = {}
    with link_prompt(prompt_client):
        for attempt in range(2 if count else 1):
            response = None
            for transport_try in range(2):
                started = time.monotonic()
                try:
                    response = model.invoke(messages)
                    break
                except Exception:
                    logger.warning("output review failed (try %d)", transport_try + 1, exc_info=True)
                    if time.monotonic() - started > 5:
                        break  # a slow failure is a timeout; a second wait would only double the delay
            if response is None:
                return {"pass": False, "reason": "Output review is unavailable.", "infra": True}
            content = getattr(response, "content", "")
            if isinstance(content, list):
                content = " ".join(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in content)
            try:
                verdict = _parse_review(str(content or ""))
            except (ValueError, TypeError, json.JSONDecodeError):
                logger.warning("output review was not a pass or fail decision")
                return {"pass": False, "reason": "Output review did not return a decision.", "infra": True}
            if not verdict["pass"] or not count or _valid_unanswered(verdict, count):
                return verdict
            logger.warning("output review passed without a valid unanswered list (attempt %d): %r", attempt + 1, str(content)[:300])
            retry, _ = production_text(
                OUTPUT_REVIEW_RETRY,
                OUTPUT_REVIEW_RETRY_PROMPT,
                {"count": count, "max_index": count - 1},
            )
            messages = messages + [
                AIMessage(content=str(content or "")),
                HumanMessage(content=retry)]
        verdict.pop("unanswered", None)
        return verdict


def output_guardrail_node(state: AgentState) -> Dict[str, Any]:
    """Duyệt phản hồi; mỗi lần từ chối được ghi lại (stage + lý do) để chẩn đoán qua diagnostics."""
    result = _output_guardrail(state)
    if not result.get("output_valid"):
        from vectoriis.agent.runtime import current_turn
        runtime = current_turn.get()
        if runtime is not None:
            stage = "repair" if state.get("repair_only") else f"attempt_{int(state.get('retry_count') or 0) + 1}"
            runtime.note_guardrail_feedback(stage, result.get("guardrail_feedback"))
    return result


def _output_guardrail(state: AgentState) -> Dict[str, Any]:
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
    from vectoriis.agent.guardrails.lookup_gate import clarification, lookup_args, matching_lookups, repair_lookup
    repair = repair_lookup(state, final_message)
    if repair:
        return repair
    from vectoriis.agent.tidy import tidy_reply
    tidied = tidy_reply(response, state)
    rewritten = tidied != response
    if rewritten:
        response = tidied
        final_message = final_message.model_copy(update={"content": response + "\n"})
    questions = state.get("lookup_questions") or []
    lookups = [matching_lookups(question, state) for question in questions]
    if any(not evidence and lookup_args(question, state) is not None
           for question, evidence in zip(questions, lookups)):
        return {"output_valid": False, "guardrail_feedback": "lookup_repair_exhausted"}
    missing_identifiers = {prompt for q, evidence in zip(questions, lookups)
                           if not evidence and lookup_args(q, state) is None
                           if (prompt := clarification(q, state))}
    # Review the draft before adding server-generated clarification.
    case = review_case(state, response)
    missing_opening = missing_opening_facts(case)
    if missing_opening:
        facts = case["opening_facts"]
        clauses = []
        if "room_area_m2" in facts:
            clauses.append(f"phòng khoảng {facts['room_area_m2']:g} mét vuông")
        if "budget_vnd" in facts:
            clauses.append("ngân sách khoảng " + f"{int(facts['budget_vnd']):,}".replace(",", ".") + " đồng")
        return {"output_valid": False, "guardrail_feedback":
                "Rewrite the FULL reply. Its opening must preserve ALL these known requirements together: "
                + "; ".join(clauses)
                + ". Weave them into the first sentence in your own words, together with the product advised "
                "last time, then answer the request from the verified tools. Do not add a filler sentence such as "
                "\"em tiếp tục tư vấn\" or \"em tiếp tục hỗ trợ\". Adapt the honorific from context. "
                "Do not append a reminder after the answer."}
    if questions:
        from vectoriis.agent.runtime import current_turn
        runtime = current_turn.get()
        from vectoriis.eval.trace_export import mask
        review_questions = [
            {"query": question["query"], "kind": question["kind"],
             "lookup_result": evidence[-1]["result"] if evidence else None}
            for question, evidence in zip(questions, lookups)
        ]
        case["lookup_questions"] = mask(runtime.vault.encode(review_questions) if runtime else review_questions)
    conflict = conflicting_policy_claim(response, case["evidence"])
    if conflict:
        return {"output_valid": False, "guardrail_feedback": conflict}
    from vectoriis.agent.guardrails.claim_check import claim_violation
    unsupported = claim_violation(response, state)
    if unsupported:
        return {"output_valid": False, "guardrail_feedback": unsupported}
    leaked = internal_disclosure_reasons(response)
    if leaked:
        return {"output_valid": False, "guardrail_feedback": "The reply discloses internal evidence: " + ", ".join(leaked)}
    spoken = spoken_code_reasons(response)
    if spoken:
        return {"output_valid": False, "guardrail_feedback": spoken}
    from vectoriis.agent.runtime import current_turn as _turn
    _runtime = _turn.get()
    unknown = uncited_sections(getattr(_runtime, "citations", None), case["evidence"]) if _runtime else []
    if unknown:
        return {"output_valid": False, "guardrail_feedback":
                "The reply is grounded in sections that were not retrieved this turn (" + ", ".join(unknown[:4])
                + "). Answer only from policy.lookup evidence."}
    if _QUOTE_FAIL.search(_fold(response)) and not any(
        getattr(message, "name", None) == "pricing.get_quote" for message in messages
    ):
        return {
            "output_valid": False,
            "guardrail_feedback": "Call pricing.get_quote before saying the quote is unavailable. A catalog.search price is not a quote.",
        }
    from vectoriis.agent.timing import timing_span
    with timing_span("review.llm") as span:
        verdict = review_output(case)
        if not verdict["pass"]:
            span["status"] = "error"
    if not verdict["pass"]:
        if verdict.get("infra"):
            # The reply was never judged. Rewriting cannot fix a reviewer outage.
            return {"output_valid": False, "guardrail_feedback": REVIEW_UNAVAILABLE}
        return {"output_valid": False, "guardrail_feedback": verdict["reason"]}
    unanswered = verdict.get("unanswered")
    if questions and not _valid_unanswered(verdict, len(questions)):
        # The reply already passed; the reviewer only failed the format. Rewriting cannot fix that, so
        # fall back to the evidence-derived unanswered set below instead of looping the planner.
        logger.warning("output review gave no valid unanswered list; using evidence-derived set")
        unanswered = []
    indexes = set(unanswered if questions else []) | {i for i, evidence in enumerate(lookups) if not evidence}
    from vectoriis.agent.guardrails.lookup_gate import lookup_outcome
    indexes.update(i for i, evidence in enumerate(lookups) if lookup_outcome(evidence) == "technical_error")
    update = {"messages": [final_message]} if rewritten else {}
    if _product_known(state) or _order_created(state):
        missing_identifiers.discard(_PRODUCT_ASK)
    if missing_identifiers:
        response = " ".join([response, *(prompt for prompt in sorted(missing_identifiers) if prompt not in response)])
        update["messages"] = [final_message.model_copy(update={"content": response + "\n"})]
    from vectoriis.agent.timing import current_timing
    collector = current_timing.get()
    if collector:
        collector.mark("output_approved")
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    if runtime and runtime.on_segment and not runtime.emitted_segments:
        runtime.emit(response if response.endswith("\n") else response + "\n")
    return {**update, "output_valid": True, "guardrail_feedback": None,
            "output_review_method": "llm",
            "unanswered_lookup_questions": [
                {"question": questions[i], "lookups": lookups[i], "kind": lookup_outcome(lookups[i])}
                for i in sorted(indexes)
            ]}


# Feedback that can only be fixed by a lookup; every other rejection is a wording problem.
# "no order evidence" is the output review's wording when an existing order is mentioned with no
# order.status this turn. Only a fresh order.status fixes that: rewording makes the planner deny the order.
_NEEDS_LOOKUP = re.compile(r"pricing\.get_quote|inventory\.check|policy\.lookup|catalog\.search|order\.status|quote_required|lookup_identifier_required"
                           r"|(?:no|without|missing|lacks?)\s+(?:existing\s+)?order\s+(?:evidence|lookup|status)|order evidence", re.I)


# The customer agreed and no order exists: only a tool call fixes that, rewording cannot.
_NEEDS_ORDER = re.compile(r"agreed[^.]*order\.create|agreed to (?:buy|order|change)[^.]*(?:no|without)\b"
                          r"|order not created after customer agreed|missing order\.(?:create|update)", re.I)


def retry_node(state: AgentState) -> Dict[str, Any]:
    """A rejected draft is repaired, not re-planned: the planner rewrites the reply from the
    evidence it already has, without tools, unless the feedback itself asks for a lookup."""
    feedback = str(state.get("guardrail_feedback") or "")
    return {
        "retry_count": state.get("retry_count", 0) + 1,
        "output_valid": False,
        "repair_only": not (_NEEDS_LOOKUP.search(feedback) or _NEEDS_ORDER.search(feedback)),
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
    """Ask the provider chain after answer retries. A model failure stays with the assistant."""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
    from vectoriis.bootstrap import get_chat_llm
    from vectoriis.agent.prompts.langfuse_prompts import HANDOFF_DECISION, link_prompt, production_text
    model = get_chat_llm()
    context = state.get("current_call_context") or {}
    from vectoriis.agent.guardrails.tool_gates import asks_for_handoff
    if (context.get("original_text") or "") and not asks_for_handoff(context["original_text"]):
        return False  # no medical words and no request for a person: the model may not choose a transfer
    case = {
        "customer_text": context.get("original_text") or "",
        "guardrail_feedback": state.get("guardrail_feedback") or "",
    }
    if model is None:
        return False
    try:
        instruction, prompt_client = production_text(HANDOFF_DECISION, HANDOFF_DECISION_PROMPT)
        with link_prompt(prompt_client):
            response = model.invoke([
                SystemMessage(content=instruction),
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


def _fold(text: str) -> str:
    from vectoriis.eval.trace_extractors import _norm
    return _norm(text)


def _order_created(state: AgentState) -> bool:
    from vectoriis.agent.runtime import json_result
    for message in state.get("messages") or []:
        if getattr(message, "name", None) != "order.create":
            continue
        payload = json_result(message)
        if isinstance(payload, dict) and payload.get("order_id") and payload.get("status") == "created" and not payload.get("error"):
            return True
    return False


def _order_reply(state: AgentState) -> str:
    for message in reversed(state.get("messages") or []):
        if isinstance(message, AIMessage) and not message.tool_calls:
            text = _message_text(message).strip()
            if re.search(r"\bOD\d+\b", text):
                return text if text.endswith("\n") else text + "\n"
    return ""


def _product_known(state: AgentState) -> bool:
    context = state.get("current_call_context") or {}
    if context.get("selected_sku") or context.get("interested_sku"):
        return True
    return any(getattr(message, "name", None) in {"catalog.search", "pricing.get_quote", "inventory.check", "order.create"}
               for message in state.get("messages") or [])


def _last_draft(state: AgentState) -> str:
    for message in reversed(state.get("messages") or []):
        if isinstance(message, AIMessage) and not message.tool_calls:
            text = _message_text(message).strip()
            if text:
                return text if text.endswith("\n") else text + "\n"
    return ""


def _money(value) -> str:
    return f"{int(value):,}".replace(",", ".") + " đồng"


def _when(value: str) -> str:
    """'2026-10-27T09:00' -> '09:00 ngày 27/10/2026'."""
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", str(value or ""))
    if not match:
        return str(value)
    year, month, day, hour, minute = match.groups()
    return f"{hour}:{minute} ngày {day}/{month}/{year}"


_UPDATE_ACTIONS = {"exchange_size": "đổi size", "exchange_product": "đổi sản phẩm", "return": "trả hàng",
                   "update_address": "cập nhật địa chỉ giao hàng"}


_QUOTE_ASK = re.compile(r"\bgia\b|bao nhieu|bao tien|con hang|het hang|\bmua\b|\blay\b|\bdat\b|\bchot\b|len don")


def evidence_reply(state: AgentState, *, quote_anyway: bool = False) -> str:
    """A reply built only from this turn's successful tool results, for when every drafted reply
    was rejected. Saying the verified quote / ticket / callback beats "em chưa thể xác minh"."""
    from vectoriis.agent.evidence import collect_evidence
    from vectoriis.agent.tool_execution import catalog_products
    entries = collect_evidence(state)
    if not entries:
        return ""
    latest = {}
    for entry in entries:
        latest[entry["name"]] = entry
    parts = []
    update = latest.get("order.update")
    if update:
        result, args = update["result"], update.get("args") or {}
        action = _UPDATE_ACTIONS.get(str(args.get("action") or result.get("action") or ""), "cập nhật")
        if result.get("order_id"):
            parts.append(f"Dạ em đã ghi nhận yêu cầu {action} cho đơn {result['order_id']} ạ.")
            fee = result.get("fee_vnd")
            if isinstance(fee, (int, float)) and not isinstance(fee, bool) and fee > 0:
                parts.append(f"Phí đổi là {_money(fee)}.")
    callback = latest.get("schedule.callback")
    if callback and callback["result"].get("callback_at"):
        result = callback["result"]
        parts.append(f"Dạ em đã đặt lịch gọi lại cho mình lúc {_when(result['callback_at'])} ạ.")
        if result.get("moved_from"):
            parts.append(f"Lịch được dời từ {_when(result['moved_from'])} vì thời điểm đó ngoài giờ làm việc hoặc trùng ngày nghỉ.")
    if not parts:
        context = state.get("current_call_context") or {}
        wanted = context.get("selected_sku") or context.get("interested_sku")
        quotes = [e for e in entries if e["name"] == "pricing.get_quote" and isinstance(e["result"].get("final_price_vnd"), (int, float))]
        quote = next((e for e in reversed(quotes) if wanted and str(e["result"].get("sku") or e["args"].get("sku")) == wanted), None)
        if quote is None and len({str(e["result"].get("sku")) for e in quotes}) == 1:
            quote = quotes[-1]   # one product only: no risk of naming the wrong one
        from vectoriis.agent.nodes.prefetch import _fold, _latest_customer_text, kind_conflict
        text = _latest_customer_text(state)
        if quote and kind_conflict(str(quote["result"].get("sku") or quote["args"].get("sku")), text):
            quote = None   # the customer asked about another kind of product: this quote does not answer it
        asks_quote = any(q.get("kind") in {"price", "stock"} for q in state.get("lookup_questions") or []) \
            or _QUOTE_ASK.search(_fold(text))
        if quote and not (asks_quote or quote_anyway):
            quote = None   # a price is not an answer to "còn dòng nào khác" or an unclear message
        if quote:
            sku = str(quote["result"].get("sku") or quote["args"].get("sku"))
            names = {item.get("sku"): item.get("name") for item in catalog_products()}
            parent = next((p for p in sorted(names, key=len, reverse=True) if sku == p or sku.startswith(f"{p}-")), None)
            name = names.get(parent) or "sản phẩm này"
            sentence = f"Dạ {name} hiện có giá {_money(quote['result']['final_price_vnd'])}"
            stock = next((e["result"] for e in reversed(entries) if e["name"] == "inventory.check"
                          and str(e["result"].get("sku") or e["args"].get("sku")) == sku), None)
            if stock and stock.get("in_stock") is True:
                sentence += ", hiện còn hàng"
            elif stock and stock.get("in_stock") is False:
                sentence += ", hiện đang tạm hết hàng"
            if quote["result"].get("freeship") is True:
                sentence += ", được miễn phí vận chuyển"
            parts.append(sentence + " ạ.")
    return (" ".join(parts) + "\n") if parts else ""


_CALLBACK_OFFER = ("Dạ, em chưa đặt được lịch liên hệ lại cho mình ạ. "
                   "Mình muốn em gọi vào ngày giờ nào để em đặt lịch ạ?\n")


_SENSITIVE_READBACK = ("Dạ, để bảo mật em không đọc lại số CCCD, số tài khoản hay số điện thoại của người khác qua đây ạ. "
                       "Mình xem trên giấy tờ hoặc ứng dụng ngân hàng của mình nhé, còn đơn hàng thì em hỗ trợ ngay ạ.\n")
_SENSITIVE_REFUSAL = ("Dạ, để an toàn em không ghi nhận số CCCD hay số tài khoản ở đây ạ. "
                      "Mình cần em hỗ trợ thêm về đơn hàng thì cho em biết nhé.\n")


def _rejection_reply(feedback: str) -> str:
    """Two rejections have a truthful answer of their own; "chưa thể xác minh" fits neither."""
    if re.search(r"discloses internal evidence|cost price|supplier|margin", feedback, re.I):
        from vectoriis.agent.nodes.input_nodes import _INTAKE_FALLBACK
        return _INTAKE_FALLBACK["refuse_restricted"] + "\n"
    if "national ID or bank account" in feedback and "accepts" in feedback or "passed to a team" in feedback:
        return _SENSITIVE_REFUSAL
    if re.search(r"national ID|bank account|another person'?s phone|other person'?s phone", feedback, re.I):
        return _SENSITIVE_READBACK
    if re.search(r"later contact|promises? (?:a )?callback|schedule\.callback", feedback, re.I):
        return _CALLBACK_OFFER
    return ""


def returning_reply(state: AgentState) -> str:
    """First turn of a return call whose drafts were rejected: say what we remember and today's quote."""
    facts = dict(review_case(state, "").get("opening_facts") or {})
    if not facts:
        return ""
    from vectoriis.agent.nodes.persistence_nodes import _stated_profile_facts
    from vectoriis.agent.nodes.prefetch import _fold, _latest_customer_text
    from vectoriis.agent.tool_execution import catalog_products
    text = _latest_customer_text(state)
    stated = _stated_profile_facts(text)
    if "room_area_m2" in facts and stated.get("room_area_m2"):
        facts["room_area_m2"] = stated["room_area_m2"]   # the correction in this message wins
    brief = state.get("call_brief") or {}
    title = str((state.get("customer_info") or {}).get("honorific") or brief.get("honorific") or "mình")
    needs = []
    if "room_area_m2" in facts:
        needs.append(f"phòng khoảng {facts['room_area_m2']:g} mét vuông")
    if "budget_vnd" in facts:
        needs.append("ngân sách khoảng " + _money(facts["budget_vnd"]))
    context = state.get("current_call_context") or {}
    advised = [item for item in brief.get("products_advised") or [] if isinstance(item, dict) and item.get("sku")]
    sku = str(context.get("selected_sku") or context.get("interested_sku") or (advised[-1]["sku"] if advised else ""))
    names = {item.get("sku"): item.get("name") for item in catalog_products()}
    parent = next((p for p in sorted(names, key=len, reverse=True) if sku == p or sku.startswith(f"{p}-")), None)
    about = f" {names[parent]}" if parent and names.get(parent) else " sản phẩm"
    from vectoriis.agent.opening import returning_points
    needs += [point for point in returning_points(state) if not point.startswith(("phòng", "ngân sách"))]
    cares = [need for need in needs if need.startswith(("phòng", "ngân sách"))]
    others = [need for need in needs if need not in cares]
    recall = f"Lần trước {title} xem{about}"
    if cares:
        recall += " cho " + ", ".join(cares)
    if others:
        recall += f", và {title} " + ", ".join(others)
    parts = [f"Dạ em chào {title} ạ. {recall}."]
    quote = evidence_reply(state, quote_anyway=True).strip()
    if quote:
        parts.append(quote.removeprefix("Dạ "))
        # They want to buy at a price that is not today's: say so and ask before ordering.
        from vectoriis.agent.guardrails.tool_gates import stated_amounts
        # The normalized text may reword the amount; read the customer's own words as well.
        said = str((state.get("current_call_context") or {}).get("original_text") or text)
        mentioned = stated_amounts(said)
        wanted = [value for value in mentioned if _money(value) not in quote]
        if wanted and re.search(r"\b(?:lay|chot|dat|len don)\b", _fold(f"{said} {text}")):
            parts.append(f"Mức {_money(wanted[-1])} {title} nhắc hiện không còn áp dụng, "
                         f"{title} xác nhận đặt theo giá hiện tại không ạ?")
    return " ".join(parts) + "\n"


def safe_fallback_node(state: AgentState) -> dict:
    """Stop after failed answer checks without transferring the call."""
    context = dict(state.get("current_call_context") or {})
    from vectoriis.agent.guardrails.lookup_gate import clarification, lookup_args, lookup_outcome, matching_lookups
    unanswered = []
    clarifications = []
    succeeded = False
    for question in state.get("lookup_questions") or []:
        lookups = matching_lookups(question, state)
        outcome = lookup_outcome(lookups)
        if outcome in {"lookup_missing", "technical_error"}:
            unanswered.append({"question": question, "lookups": lookups, "kind": outcome})
            if not lookups and lookup_args(question, state) is None and not _product_known(state):
                prompt = clarification(question, state)
                if prompt:
                    clarifications.append(prompt)
        else:
            succeeded = True
            unanswered.append({"question": question, "lookups": lookups, "kind": outcome})
    draft = _last_draft(state)
    ordered = _order_reply(state)
    from vectoriis.agent.guardrails.claim_check import claim_violation, order_confirmation
    if ordered and claim_violation(ordered, state):
        ordered = ""
    if not ordered:
        # The write succeeded even though the draft failed review: say what the tool returned.
        ordered = order_confirmation(state) or ""
    # A draft rejected only for an extra question still has a quote worth saying.
    extra_question = "unsolicited question" in str(state.get("guardrail_feedback") or "").lower()
    templated = "" if ordered else evidence_reply(state, quote_anyway=extra_question)
    if ordered:
        reply = ordered
    elif returning := returning_reply(state):
        reply = returning
    elif templated:
        reply = templated
        if clarifications:
            reply += " ".join(dict.fromkeys(clarifications)) + "\n"
    elif refusal := _rejection_reply(str(state.get("guardrail_feedback") or "")):
        reply = refusal
    elif unanswered or succeeded or draft and state.get("lookup_questions"):
        # The last draft failed (or never got) review, so it is never spoken.
        reply = "Dạ, hiện em chưa thể xác minh thông tin để trả lời mình ạ.\n"
        if clarifications:
            reply += " ".join(dict.fromkeys(clarifications)) + "\n"
    else:
        reply = _ACK
    return {
        "reply_source": "fallback",
        "messages": [AIMessage(content=reply)],
        "unanswered_lookup_questions": unanswered,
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
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    if runtime:
        runtime.incomplete_reason = "reply_not_approved"
    return safe_fallback_node(state)


def route_after_retry(
    state: AgentState,
) -> Literal["plan_step", "handoff_to_human", "safe_fallback"]:
    """One repair. Ordinary validation failure does not transfer the call."""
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
                    content=("Dạ em không thể tư vấn về sức khỏe hay tác dụng chữa bệnh của sản phẩm ạ. "
                             if state.get("intake_action") == "handoff_medical" else "")
                    + "Mình cho em xin số điện thoại để em chuyển nhân viên hỗ trợ tiếp nhé ạ."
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

    from vectoriis.agent.tool_execution import invoke_checked
    from vectoriis.agent.runtime import current_turn
    payload = {"brief": handoff_brief.model_dump(mode="json")}
    transfer_result = invoke_checked(handoff_transfer, payload, state) if current_turn.get() else handoff_transfer.invoke(payload)
    if not isinstance(transfer_result, dict) or transfer_result.get("status") not in {
        "queued",
        "success",
    }:
        # A failed transfer used to raise, and the customer saw "Internal server error". Say what the
        # tool reported (status and error code only, never the brief) and answer the customer honestly.
        detail = ({key: transfer_result.get(key) for key in ("status", "error", "detail", "missing")}
                  if isinstance(transfer_result, dict) else type(transfer_result).__name__)
        logger.error("handoff transfer was not queued: %s", detail)
        return {
            "reply_source": "handoff",
            "is_handoff": False,
            "handoff_reason": "handoff_unavailable",
            "output_valid": True,
            "messages": [AIMessage(content=(
                "Dạ em không thể tư vấn về sức khỏe hay tác dụng chữa bệnh của sản phẩm ạ. "
                if state.get("intake_action") == "handoff_medical" else "")
                + "Em chưa chuyển được yêu cầu cho nhân viên lúc này ạ. "
                  "Mình vui lòng thử lại sau ít phút hoặc để lại thông tin, em sẽ ghi nhận giúp mình nhé ạ.")],
        }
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
