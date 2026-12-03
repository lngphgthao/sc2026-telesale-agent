"""Persist working-memory events and completed-session summaries."""

from __future__ import annotations

import ast
import json
import logging
import re
from contextvars import copy_context
from threading import Lock, Thread
from datetime import date, datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage, messages_to_dict

from vectoriis.agent.state import AgentState
from vectoriis.modules.customers.profile_store import get_profile_store
from vectoriis.modules.memory.working.postgres_store import PostgresMemoryStore, close_postgres_memory_store, get_postgres_memory_store
from vectoriis.common.identifiers import new_turn_id
from vectoriis.modules.customers.profile_keys import DURABLE_PROFILE_KEYS

logger = logging.getLogger(__name__)

_store: Optional[PostgresMemoryStore] = None


def get_working_memory_store() -> PostgresMemoryStore:
    """Return the process-wide PostgreSQL event and episode store."""
    global _store
    if _store is None:
        _store = get_postgres_memory_store()
    return _store


def close_working_memory_store() -> None:
    """Close the shared SQLAlchemy engine during application shutdown."""
    global _store
    _store = None
    close_postgres_memory_store()


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump(mode="json"))
    return str(value)


def _parse_tool_result(content: Any) -> Any:
    if isinstance(content, (dict, list)):
        return _json_safe(content)
    if not isinstance(content, str):
        return _json_safe(content)
    try:
        return _json_safe(json.loads(content))
    except json.JSONDecodeError:
        try:
            return _json_safe(ast.literal_eval(content))
        except (ValueError, SyntaxError):
            return content


def _current_turn_messages(messages: List[BaseMessage]) -> List[BaseMessage]:
    latest_user_index = next(
        (
            index
            for index in range(len(messages) - 1, -1, -1)
            if isinstance(messages[index], HumanMessage)
        ),
        0,
    )
    return messages[latest_user_index:]


def _tool_calls(messages: List[BaseMessage]) -> List[Dict[str, Any]]:
    from vectoriis.agent.tool_observer import _normalize_order_args

    calls = []
    for message in messages:
        if not isinstance(message, AIMessage):
            continue
        for call in message.tool_calls:
            args = _json_safe(call.get("args", {}))
            if isinstance(args, dict):
                _normalize_order_args(str(call.get("name") or ""), args)
            calls.append(
                {
                    "id": call.get("id"),
                    "name": call.get("name"),
                    "args": args,
                }
            )
    return calls


def _tool_results(messages: List[BaseMessage]) -> List[Dict[str, Any]]:
    return [
        {
            "name": message.name,
            "tool_call_id": message.tool_call_id,
            "result": _parse_tool_result(message.content),
        }
        for message in messages
        if isinstance(message, ToolMessage)
    ]


def _identity_snapshot(state: AgentState) -> Dict[str, Any]:
    from vectoriis.agent.addressing import stored_honorific

    customer_info = state.get("customer_info") or {}
    fields = ("phone", "name", "honorific", "channel", "zalo_id", "fb_id", "identities")
    identity = {key: customer_info[key] for key in fields if key in customer_info}
    if "honorific" in identity:
        identity["honorific"] = stored_honorific(identity["honorific"])
    identity["customer_id"] = state.get("customer_id")
    identity["identity_attempts"] = int(state.get("identity_attempts") or 0)
    identity["needs_identity"] = bool(state.get("needs_identity"))
    identity["missing_identity_fields"] = list(state.get("missing_identity_fields") or [])
    if state.get("pending_need"):
        identity["pending_need"] = state.get("pending_need")
    return _json_safe(identity)


def persist_turn_node(state: AgentState) -> Dict[str, Any]:
    """Append this turn's transcript, tool activity, identity, and status to PostgreSQL."""
    now = datetime.now(timezone.utc).isoformat()
    session_id = state.get("session_id")
    if not session_id:
        raise ValueError("session_id must be allocated before graph execution.")
    turn_id = state.get("turn_id") or new_turn_id()
    turn_messages = _current_turn_messages(state.get("messages", []))
    results = _tool_results(turn_messages)
    from vectoriis.agent.evidence import reusable_evidence
    evidence = reusable_evidence(state)
    tool_handoff = any(item["name"] == "handoff.transfer" for item in results)

    serialized_messages = messages_to_dict(turn_messages)
    for item in serialized_messages:
        data = item.get("data", {})
        data["response_metadata"] = {}
        data["additional_kwargs"] = {}
        if isinstance(data.get("content"), list):
            data["content"] = [block for block in data["content"]
                               if not isinstance(block, dict) or block.get("type") not in {"thinking", "reasoning"}]
    payload = {
        "messages": _json_safe(serialized_messages),
        "identity": _identity_snapshot(state),
        "tool_calls": _tool_calls(turn_messages),
        "tool_results": results,
        "call_brief": _json_safe(state.get("call_brief") or {}),
        "historical_call_brief": _json_safe(state.get("historical_call_brief") or {}),
        "facts_available_for_trace": _json_safe(state.get("facts_available_for_trace") or {}),
        "current_call_context": _json_safe(state.get("current_call_context") or {}),
        "tool_evidence": _json_safe(evidence),
        "handoff_state": _json_safe(state.get("handoff_state")),
        "created_at": now,
        "status": {
            "input_valid": state.get("input_valid"),
            "output_valid": state.get("output_valid"),
            "guardrail_feedback": state.get("guardrail_feedback"),
            "intake_action": state.get("intake_action"),
            "is_handoff": bool(state.get("is_handoff") or tool_handoff),
            "handoff_reason": state.get("handoff_reason"),
            "session_ended": bool(state.get("session_ended", False)),
            "session_outcome": state.get("session_outcome"),
        },
    }
    store = get_working_memory_store()
    turn_number = store.append_turn(
        session_id=session_id,
        turn_id=turn_id,
        customer_id=state.get("customer_id"),
        created_at=now,
        payload=payload,
        channel=(state.get("customer_info") or {}).get("channel") or "web_chat",
    )
    try:
        from vectoriis.modules.knowledge.gaps.capture import record_turn
        record_turn({**state, "turn_id": turn_id, "turn_number": turn_number}, payload)
    except Exception as error:
        # Feedback storage must not invalidate a completed customer turn.
        logger.warning("knowledge gap capture failed: %s", type(error).__name__)
    return {
        "session_id": session_id,
        "session_started_at": state.get("session_started_at") or now,
        "turn_id": turn_id,
        "turn_number": turn_number,
        "is_handoff": bool(state.get("is_handoff") or tool_handoff),
    }


def _session_layer_facts(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Facts accepted by memory.write during this session, working and profile."""
    found: List[Dict[str, Any]] = []
    for event in events:
        payload = event.get("payload") or {}
        calls = {call.get("id"): call for call in payload.get("tool_calls") or []}
        for result in payload.get("tool_results") or []:
            if result.get("name") != "memory.write":
                continue
            output = result.get("result") if isinstance(result.get("result"), dict) else {}
            if output.get("status") not in {"accepted", "queued_for_session_commit"}:
                continue
            call = calls.get(result.get("tool_call_id")) or {}
            args = call.get("args") or {}
            key = args.get("key") or output.get("key")
            if not isinstance(key, str) or not key.strip():
                continue
            if "value" not in args and "value" not in output:
                continue
            found.append({
                "key": key,
                "value": args["value"] if "value" in args else output.get("value"),
                "layer": output.get("layer") or args.get("layer") or "profile",
            })
    return found


def _customer_text(events: List[Dict[str, Any]]) -> str:
    parts = []
    for event in events:
        for message in (event.get("payload") or {}).get("messages") or []:
            if message.get("type") not in {"human", "user"}:
                continue
            data = message.get("data") if isinstance(message.get("data"), dict) else {}
            content = data.get("content") if data else message.get("content")
            if isinstance(content, str) and content.strip():
                parts.append(content)
    return "\n".join(parts)


def _stated_profile_facts(text: str) -> Dict[str, Any]:
    """Customer-stated area, budget, and children when the model never wrote them."""
    import re
    from vectoriis.modules.speech.build_turns import _NUMBER_WORD, _parse_vi_number
    from vectoriis.modules.speech.entity_extraction import _money_mentions, _money_role
    from vectoriis.eval.trace_extractors import _norm
    found: Dict[str, Any] = {}
    if not text.strip():
        return found
    areas = []
    for match in re.finditer(r"(\d+(?:[.,]\d+)?)\s*(?:m2|m²|mét vuông|met vuong)", text, re.I):
        areas.append(float(match.group(1).replace(",", ".")))
    spoken_area = re.compile(rf"({_NUMBER_WORD}(?:\s+{_NUMBER_WORD}){{0,8}})\s+m[eé]t vu[oô]ng", re.I)
    for match in spoken_area.finditer(text):
        value = _parse_vi_number(match.group(1))
        if value:
            areas.append(value)
    if areas:
        area = areas[-1]
        found["room_area_m2"] = int(area) if area == int(area) else area
    folded = _norm(text)
    child = r"(?:be nho|tre nho|em be|con nho)"
    if re.search(rf"\bco {child}\b", folded) and not re.search(rf"\b(?:khong|chua) co {child}\b", folded):
        found["has_children"] = True
    for start, end, value in _money_mentions(text):
        if _money_role(text, start)[0] != "budget_vnd" or not value:
            continue
        if re.match(r"\s*(?:rưỡi|ruỡi|ruoi)", text[end:end + 8], re.I) and value % 1_000_000 == 0:
            value += 500_000
        found["budget_vnd"] = int(value)
    found.update(_stated_objections(text, folded))
    from vectoriis.agent.variants import stated_variant
    found.update(stated_variant(text))
    return found


# Why the customer paused, as the codes later turns and the call brief use. The planner rarely
# calls memory.write for these, so a return call never knew the blocker (CCR blocker 0/29).
_BLOCKERS = (
    ("can_hoi_nguoi_nha", r"(?:hoi|ban|trao doi|y kien|noi)(?: lai)?(?: voi| y)?.{0,12}"
                          r"(?:chong|\bvo\b|ong xa|ba xa|anh nha|chi nha|nguoi nha|gia dinh|bo me|ba me|con)"),
    ("so_sanh_gia", r"ben (?:kia|khac)|shop khac|cho khac|so sanh gia|tham khao (?:them )?(?:gia|ben)"),
    ("can_suy_nghi", r"suy nghi|can nhac|tinh (?:them|lai)|xem (?:them|lai)|chua quyet"),
)


def _stated_objections(text: str, folded: str) -> Dict[str, Any]:
    import re
    found: Dict[str, Any] = {}
    # The most specific reason wins: family consultation, then price comparison, then "think it over".
    for code, pattern in _BLOCKERS:
        if re.search(pattern, folded):
            found["blocker"] = code
            break
    if re.search(r"\bdat (?:qua|the|hon|vay)|gia cao|re hon|chenh|ben (?:kia|khac).{0,40}(?:\d|trieu)", folded):
        found["objection"] = "dat_qua"
    from vectoriis.modules.speech.entity_extraction import _money_mentions
    covered = -1
    for start, end, value in _money_mentions(text):
        if start < covered:   # "4,5 triệu" also yields "5 triệu"; keep the longest reading
            continue
        covered = end
        before = _fold_prefix(text[max(0, start - 45):start])
        if value and re.search(r"ben (?:kia|khac)|shop khac|cho khac|doi thu|tren mang|ho (?:bao|ban|chao)", before):
            found["competitor_price_vnd"] = int(value)
    if "competitor_price_vnd" in found:
        found.setdefault("objection", "dat_qua")   # quoting a cheaper shop is a price objection
    return found


def _fold_prefix(text: str) -> str:
    from vectoriis.eval.trace_extractors import _norm
    return _norm(text)


def _successful_profile_updates(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    updates: Dict[str, Dict[str, Any]] = {}
    for event in events:
        payload = event["payload"]
        event_session = event.get("session_id")
        event_date = str((payload.get("current_call_context") or {}).get("call_date") or payload.get("created_at") or "")[:10]
        for key, fact in (payload.get("current_call_context") or {}).get("slots", {}).items():
            if key not in {"room_area_m2", "budget_vnd", "has_children", "blocker", "size", "color", "address", "payment", "product_advised"} or fact.get("source_turn_id") != event.get("event_id"):
                continue
            if fact.get("requires_delivery_confirmation"):
                continue
            updates[key] = {"key": key, "value": fact.get("value"), "op": "delete" if fact.get("status") == "deleted" else "set",
                            "source_event_id": event.get("event_id"), "source_kind": "customer_stated"}
        presented = (payload.get("current_call_context") or {}).get("presented_products") or []
        if presented and isinstance(presented[-1], dict) and presented[-1].get("sku"):
            updates["product_advised"] = {
                "key": "product_advised",
                "value": presented[-1]["sku"],
                "source_event_id": event.get("event_id"),
                "source_kind": "customer_stated",
            }
        calls = {call.get("id"): call for call in payload.get("tool_calls", [])}
        for result in payload.get("tool_results", []):
            if result.get("name") != "memory.write":
                continue
            call = calls.get(result.get("tool_call_id"))
            output = result.get("result")
            if not call or not isinstance(output, dict):
                continue
            if output.get("status") not in {"success", "queued_for_session_commit", "accepted"}:
                continue
            args = call.get("args") or {}
            layer = output.get("layer") or args.get("layer") or "profile"
            key = args.get("key")
            durable = isinstance(key, str) and key.strip() in DURABLE_PROFILE_KEYS
            if layer == "working":
                if output.get("status") != "accepted" or not durable:
                    continue
            elif layer != "profile" or (output.get("confirmation") or args.get("confirmation")) == "pending":
                continue
            if not (isinstance(key, str) and key.strip() and "value" in args):
                continue
            provenance = args.get("provenance_session_id")
            if provenance and event_session and provenance != event_session:
                continue
            on_date = args.get("on")
            if on_date and event_date and str(on_date) != event_date:
                continue
            updates[key] = {
                "key": key,
                "value": args["value"],
                "source_event_id": event.get("event_id"),
                "source_kind": "customer_stated",
            }
            if output.get("op"):
                updates[key]["op"] = output["op"]
            elif "op" in args:
                updates[key]["op"] = args["op"]
        ttl_days = {"budget_vnd": 30, "blocker": 30, "address": 90, "size": 180, "room_area_m2": 365}
        for key, fact in updates.items():
            if fact.get("source_event_id") == event.get("event_id") and key in ttl_days and event_date and fact.get("op") != "delete":
                fact["valid_until"] = (date.fromisoformat(event_date) + timedelta(days=ttl_days[key])).isoformat()
    last = events[-1] if events else {}
    last_date = str(((last.get("payload") or {}).get("current_call_context") or {}).get("call_date") or (last.get("payload") or {}).get("created_at") or "")[:10]
    ttl_days = {"budget_vnd": 30, "room_area_m2": 365, "blocker": 30, "objection": 30, "competitor_price_vnd": 30}
    for key, value in _stated_profile_facts(_customer_text(events)).items():
        if key in updates:
            continue
        fact = {"key": key, "value": value, "op": "set", "source_event_id": last.get("event_id"), "source_kind": "customer_stated"}
        if key in ttl_days and last_date:
            fact["valid_until"] = (date.fromisoformat(last_date) + timedelta(days=ttl_days[key])).isoformat()
        updates[key] = fact
    return list(updates.values())


ADVISE_PROMPT = """
You decide which catalog products the shop assistant actually recommended for purchase.
Return only JSON: {"advised_skus": ["SKU-..."]}.
Include a SKU only when it is in candidates and the reply recommends that product to buy.
Do not include a SKU when the reply only says it is in stock or out of stock.
""".strip()

SUMMARY_PROMPT = """
Bạn tóm tắt một phiên tư vấn đã kết thúc để cuộc gọi sau đọc lại.
Chỉ dùng các lượt trong transcript. Không thêm sản phẩm, giá, mã khuyến mãi, size, màu, diện tích, lý do chưa mua, lịch gọi lại hay đơn hàng nếu transcript không có.
Size và màu chỉ ghi khi chính khách nói hoặc xác nhận. Size, màu hay phụ thu do tư vấn nêu ra (ví dụ "riêng size 43 cộng thêm 50.000 đồng") là thông tin của shop, không phải lựa chọn của khách.
Viết tiếng Việt, một đến ba câu.
Nếu transcript có thì nêu tên sản phẩm, SKU, giá đã nói, mã khuyến mãi, size, màu, diện tích phòng, lý do chưa mua, thời điểm gọi lại và mã đơn.
Không chép số điện thoại, số căn cước hay địa chỉ đầy đủ.
Chỉ trả về đoạn tóm tắt. Không JSON, không tiêu đề.
""".strip()

_REFUSAL_ACTIONS = {"refuse_restricted", "handoff_medical"}


def _first_promo_code(promos) -> Optional[str]:
    for promo in promos or []:
        if isinstance(promo, str) and promo.strip():
            return promo.strip()
        if isinstance(promo, dict):
            nested = promo.get("code") or promo.get("promo_code")
            if isinstance(nested, str) and nested.strip():
                return nested.strip()
    return None


def _price_was_spoken(amount, spoken: str) -> bool:
    if not isinstance(amount, (int, float)) or isinstance(amount, bool):
        return False
    shown = f"{int(amount):,}".replace(",", ".")
    if shown in spoken or str(int(amount)) in spoken:
        return True
    # "5 triệu 200 nghìn" is the same price said aloud; missing it forgot the product on the next call.
    from vectoriis.modules.speech.entity_extraction import _money_mentions
    mentions = sorted(_money_mentions(spoken))
    if any(value == int(amount) for _, _, value in mentions):
        return True
    # Digits come back in two pieces ("5 triệu" + "200 nghìn"): join neighbours.
    return any(first + second == int(amount) and first % 1_000_000 == 0 and second < 1_000_000
               and not spoken[end:start].strip()
               for (_, end, first), (start, _, second) in zip(mentions, mentions[1:]))


def episode_quote_columns(payload: Dict[str, Any]) -> Dict[str, Any]:
    """One quoted product per episode row: sku, spoken price, promo code."""
    chosen = None
    for product in payload.get("products_advised") or []:
        if not isinstance(product, dict) or not product.get("sku"):
            continue
        if product.get("price_quoted_vnd") is not None:
            chosen = product
            break
        if chosen is None:
            chosen = product
    if chosen is None:
        return {"product_advised": None, "price_quoted_vnd": None, "promo_code": None}
    price = chosen.get("price_quoted_vnd")
    if isinstance(price, bool) or not isinstance(price, (int, float)):
        price = None
    else:
        price = int(price)
    code = chosen.get("promo_code")
    if not (isinstance(code, str) and code.strip()):
        code = _first_promo_code(chosen.get("applied_promos"))
    return {
        "product_advised": str(chosen["sku"]),
        "price_quoted_vnd": price,
        "promo_code": code,
    }


def _parse_advised(content: str, allowed: set[str]) -> set[str]:
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("advised products have no JSON object")
    payload = json.loads(content[start:end + 1])
    skus = payload.get("advised_skus")
    if not isinstance(skus, list):
        raise ValueError("advised products decision is incomplete")
    return {sku for sku in skus if isinstance(sku, str) and sku in allowed}


def advise_products(reply: str, candidates: List[Dict[str, Any]]) -> set[str]:
    """Ask the provider chain which catalog SKUs were recommended. Failure adds none."""
    allowed = {
        item["sku"]: item
        for item in candidates
        if isinstance(item, dict) and isinstance(item.get("sku"), str) and item["sku"]
    }
    if not allowed or not (reply or "").strip():
        return set()
    from langchain_core.messages import HumanMessage, SystemMessage
    from vectoriis.bootstrap import get_chat_llm
    from vectoriis.agent.prompts.langfuse_prompts import ADVISE_PRODUCTS, link_prompt, production_text
    model = get_chat_llm()
    if model is None:
        return set()
    payload = {
        "reply": reply,
        "candidates": [{"sku": sku, "name": item.get("name")} for sku, item in allowed.items()],
    }
    try:
        instruction, prompt_client = production_text(ADVISE_PRODUCTS, ADVISE_PROMPT)
        with link_prompt(prompt_client):
            response = model.invoke([
                SystemMessage(content=instruction),
                HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
            ])
    except Exception:
        logger.warning("advised-product decision failed", exc_info=True)
        return set()
    content = getattr(response, "content", "")
    if isinstance(content, list):
        content = " ".join(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in content)
    try:
        return _parse_advised(str(content or ""), set(allowed))
    except (ValueError, TypeError, json.JSONDecodeError):
        logger.warning("advised-product decision was not a SKU list")
        return set()


def _message_text(message: Dict[str, Any]) -> str:
    data = message.get("data") if isinstance(message.get("data"), dict) else message
    content = data.get("content") if isinstance(data, dict) else None
    return content if isinstance(content, str) else ""


def _session_transcript(events: List[Dict[str, Any]]) -> str:
    """Short lines for the summary model: customer, reply, sku, price, promo."""
    lines = []
    for event in events:
        payload = event.get("payload") or {}
        context = payload.get("current_call_context") or {}
        customer = context.get("original_text") or context.get("normalized_text") or ""
        if not str(customer).strip():
            for message in payload.get("messages") or []:
                if isinstance(message, dict) and message.get("type") in {"human", "user"}:
                    customer = _message_text(message)
                    if customer.strip():
                        break
        assistant = [
            _message_text(message).strip()
            for message in payload.get("messages") or []
            if isinstance(message, dict) and message.get("type") in {"ai", "assistant"} and _message_text(message).strip()
        ]
        block = [f"Lượt {event.get('turn_number') or ''}"]
        if str(customer).strip():
            block.append("Khách: " + str(customer).strip())
        if assistant:
            block.append("Tư vấn: " + " ".join(assistant))
        for result in payload.get("tool_results") or []:
            if not isinstance(result, dict):
                continue
            name = result.get("name") or ""
            output = result.get("result") if isinstance(result.get("result"), dict) else {}
            if name == "catalog.search":
                for item in (output.get("items") or [])[:8]:
                    if isinstance(item, dict) and item.get("sku"):
                        block.append(f"Tool catalog.search: {item.get('sku')}, {item.get('name') or ''}".rstrip(", "))
            elif name == "pricing.get_quote":
                code = _first_promo_code(output.get("applied_promos"))
                block.append(f"Tool pricing.get_quote: {output.get('final_price_vnd')}, mã {code or ''}".rstrip())
            elif name in {"order.create", "schedule.callback", "inventory.check"}:
                block.append(f"Tool {name}: {output.get('sku') or output.get('order_id') or ''}".rstrip())
        if len(block) > 1:
            lines.extend(block)
    return "\n".join(lines)[:8000]


_SIZE_MENTION = re.compile(r"[,;]?\s*\bsize\s+(\w+)", re.IGNORECASE)


def _drop_unchosen_sizes(summary: str, transcript: str) -> str:
    """Remove "size N" from a summary when the customer never said N.

    The assistant lists surcharges ("Riêng size 43 cộng thêm 50.000 đồng"); a model reading that line
    can record the size as the customer's choice, and the next call would then greet them with it.
    """
    from vectoriis.agent.tool_execution import norm
    said = norm(" ".join(line[len("Khách:"):] for line in transcript.splitlines() if line.startswith("Khách:")))
    return _SIZE_MENTION.sub(
        lambda match: match.group(0) if re.search(rf"\b{re.escape(norm(match.group(1)))}\b", said) else "", summary)


def summarize_session(events: List[Dict[str, Any]]) -> Optional[str]:
    """Ask the provider chain for the episode sentence. Failure returns nothing."""
    transcript = _session_transcript(events).strip()
    if not transcript:
        return None
    from langchain_core.messages import HumanMessage, SystemMessage
    from vectoriis.bootstrap import get_chat_llm
    from vectoriis.agent.guardrails.privacy import PrivacyVault
    from vectoriis.agent.prompts.langfuse_prompts import SESSION_SUMMARY, link_prompt, production_text
    model = get_chat_llm()
    if model is None:
        return None
    try:
        instruction, prompt_client = production_text(SESSION_SUMMARY, SUMMARY_PROMPT)
        # The summary model is external: it sees tokens, the stored sentence gets the values back.
        vault = PrivacyVault().llm_view()
        with link_prompt(prompt_client):
            response = model.invoke([
                SystemMessage(content=instruction),
                HumanMessage(content=vault.text(transcript)),
            ])
    except Exception:
        logger.warning("session summary failed", exc_info=True)
        return None
    content = getattr(response, "content", "")
    if isinstance(content, list):
        content = " ".join(str(item.get("text", "")) if isinstance(item, dict) else str(item) for item in content)
    text = str(content or "").strip()
    return _drop_unchosen_sizes(vault.decode(text), transcript).strip() or None


def apply_session_summary(episode: Dict[str, Any], events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Replace the template sentence when the model returns one."""
    summary = summarize_session(events)
    if summary:
        episode["summary"] = summary
    return episode


def _agent_refused(events: List[Dict[str, Any]], state: AgentState) -> bool:
    """True when input_guardrail refused the customer on this session."""
    if state.get("intake_action") in _REFUSAL_ACTIONS or state.get("guardrail_feedback") == "medical":
        return True
    for event in events:
        status = (event.get("payload") or {}).get("status") or {}
        if status.get("intake_action") in _REFUSAL_ACTIONS or status.get("guardrail_feedback") == "medical":
            return True
    return False


def _spoken_looked_up_products(events: List[Dict[str, Any]], spoken: str) -> set[str]:
    """Parent SKUs quoted in this session whose name and quoted price the agent said aloud.

    Same rule as for catalog.search candidates: a stock mention alone is not advice.
    """
    from vectoriis.agent.tool_execution import catalog_products, norm
    products = {item["sku"]: item.get("name") or "" for item in catalog_products() if item.get("sku")}
    said = norm(spoken)
    found: set[str] = set()
    for event in events:
        payload = event.get("payload") or {}
        calls = {call.get("id"): call for call in payload.get("tool_calls", [])}
        for result in payload.get("tool_results", []):
            if result.get("name") != "pricing.get_quote":
                continue
            args = (calls.get(result.get("tool_call_id")) or {}).get("args") or {}
            output = result.get("result") if isinstance(result.get("result"), dict) else {}
            sku = args.get("sku") or output.get("sku")
            if not isinstance(sku, str):
                continue
            parent = next((p for p in sorted(products, key=len, reverse=True) if sku == p or sku.startswith(p + "-")), None)
            name = products.get(parent or "", "")
            if not parent or not name:
                continue
            short = " ".join(name.split()[-2:])  # "Máy lọc không khí AirPure Y" -> "AirPure Y"
            named = norm(name) in said or (len(short) >= 4 and norm(short) in said)
            if named and _price_was_spoken(output.get("final_price_vnd"), spoken):
                found.add(parent)
    return found


def _episode_from_events(events: List[Dict[str, Any]], state: AgentState) -> Dict[str, Any]:
    products: Dict[str, Dict[str, Any]] = {}
    callbacks = []
    orders = []
    profile_updates = _successful_profile_updates(events)
    handoff = bool(state.get("is_handoff"))
    call_brief = state.get("call_brief") or {}
    presented_skus = {item.get("sku") for event in events for item in (event.get("payload", {}).get("current_call_context") or {}).get("presented_products", []) if item.get("sku")}
    spoken = " ".join(str(message.get("data", {}).get("content") or "") for event in events
                      for message in event.get("payload", {}).get("messages", []) if message.get("type") in {"ai", "assistant"})
    candidates = []
    seen = set()
    for event in events:
        for result in event.get("payload", {}).get("tool_results", []):
            if result.get("name") != "catalog.search" or not isinstance(result.get("result"), dict):
                continue
            for item in result["result"].get("items") or []:
                sku = item.get("sku") if isinstance(item, dict) else None
                if sku and sku not in seen and sku not in presented_skus:
                    seen.add(sku)
                    candidates.append({"sku": sku, "name": item.get("name")})
    advised = set(presented_skus)
    advised.update(advise_products(spoken, candidates))
    # A product the customer named goes straight to pricing.get_quote / inventory.check without a
    # catalog.search. It was advised when the agent quoted or checked it and spoke its name.
    advised.update(_spoken_looked_up_products(events, spoken))
    quotes: Dict[str, Dict[str, Any]] = {}
    for event in events:
        payload = event.get("payload") or {}
        calls = {call.get("id"): call for call in payload.get("tool_calls", [])}
        for result in payload.get("tool_results", []):
            if result.get("name") != "pricing.get_quote" or not isinstance(result.get("result"), dict):
                continue
            args = (calls.get(result.get("tool_call_id")) or {}).get("args") or {}
            sku = args.get("sku") or result["result"].get("sku")
            if sku:
                quotes[sku] = result["result"]
    for item in candidates:
        sku = item.get("sku")
        name = item.get("name") if isinstance(item.get("name"), str) else ""
        quote = quotes.get(sku) or {}
        if name and name in spoken and _price_was_spoken(quote.get("final_price_vnd"), spoken):
            advised.add(sku)

    for event in events:
        payload = event["payload"]
        calls = {call.get("id"): call for call in payload.get("tool_calls", [])}
        for result in payload.get("tool_results", []):
            name = result.get("name")
            output = result.get("result")
            if not isinstance(output, dict):
                continue
            call = calls.get(result.get("tool_call_id"), {})
            args = call.get("args") or {}

            if name == "catalog.search":
                for item in output.get("items", []):
                    if not isinstance(item, dict):
                        continue
                    sku = item.get("sku")
                    if sku and sku in advised:
                        products.setdefault(
                            sku,
                            {"sku": sku, "name": item.get("name")},
                        )
            elif name == "pricing.get_quote":
                sku = args.get("sku")
                if sku and (sku in products or sku in advised):
                    product = products.setdefault(sku, {"sku": sku})
                    if _price_was_spoken(output.get("final_price_vnd"), spoken):
                        product["price_quoted_vnd"] = output.get("final_price_vnd")
                    product["applied_promos"] = output.get("applied_promos", [])
                    code = _first_promo_code(output.get("applied_promos"))
                    if code:
                        product["promo_code"] = code
            elif name == "inventory.check":
                sku = args.get("sku") or output.get("sku")
                if sku and (sku in products or sku in presented_skus or sku in spoken):
                    products.setdefault(sku, {"sku": sku})["in_stock"] = output.get(
                        "in_stock"
                    )
            elif name == "schedule.callback":
                callbacks.append(
                    {
                        "callback_at": args.get("callback_at"),
                        "note": args.get("note"),
                        "callback_id": output.get("callback_id"),
                    }
                )
            elif name == "order.create":
                # Keep what was ordered: an exchange on a later call refers to this variant.
                orders.append({**output, "sku": args["sku"]} if isinstance(args.get("sku"), str) and "sku" not in output else output)
            elif name == "handoff.transfer":
                handoff = True

    for sku in advised:
        # Advised but never in a catalog.search or quote result (stock check only): still remembered.
        if isinstance(sku, str) and sku and sku not in products:
            from vectoriis.agent.tool_execution import catalog_products
            name = next((item.get("name") for item in catalog_products() if item.get("sku") == sku), None)
            products[sku] = {"sku": sku, "name": name} if name else {"sku": sku}

    outcome = state.get("session_outcome")

    valid_outcomes = {
        "hen_goi_lai",
        "chot_don",
        "tu_choi",
        "chuyen_may",
        "khac",
    }

    if outcome not in valid_outcomes:
        if _agent_refused(events, state):
            outcome = "tu_choi"
        elif handoff:
            outcome = "chuyen_may"
        elif orders:
            outcome = "chot_don"
        elif callbacks:
            outcome = "hen_goi_lai"
        else:
            outcome = "khac"

    blockers = []
    for fact in _session_layer_facts(events):
        if fact.get("key") != "blocker" or fact.get("value") in (None, "", []):
            continue
        text_blocker = str(fact["value"]).strip()
        if text_blocker and text_blocker not in blockers:
            blockers.append(text_blocker)
    if not blockers:
        blockers = call_brief.get("open_blockers", [])

    return {
        "current_need": call_brief.get("current_need"),
        "products_advised": list(products.values()),
        "open_blockers": blockers,
        "open_questions": call_brief.get("open_questions", []),
        "orders": orders,
        "callbacks": callbacks,
        "outcome": outcome,
        "summary": (
            "Tư vấn sản phẩm: "
            + ", ".join(product["sku"] for product in products.values())
            + "."
            if products
            else f"Phiên kết thúc với kết quả: {outcome}."
        ),
        "handoff_reason": state.get("handoff_reason"),
        "profile_facts_written": [fact["key"] for fact in profile_updates],
        "next_actions": (
            [call_brief["suggested_next_action"]]
            if call_brief.get("suggested_next_action")
            else []
        ),
        "turn_count": len(events),
        "started_at": state.get("session_started_at"),
        "precomputed_parts": ["summary", "products_advised", "open_blockers", "open_questions", "next_actions"],
    }


_session_commits: Dict[str, Thread] = {}
_session_commits_lock = Lock()


def wait_for_session_commit(session_id: str | None, timeout: float = 60) -> bool:
    """Block until the episode write for this session finishes. True when it is done."""
    if not session_id:
        return False
    with _session_commits_lock:
        thread = _session_commits.get(session_id)
    if thread is None:
        return False
    thread.join(timeout)
    return not thread.is_alive()


def schedule_session_commit(state: AgentState) -> None:
    """Write the episode after the answer clock. The brief is not saved here."""
    session_id = state.get("session_id")
    snapshot = {
        key: state.get(key)
        for key in (
            "session_ended", "session_id", "customer_id", "call_brief", "customer_info",
            "handoff_reason", "session_outcome", "session_started_at",
        )
    }
    snapshot["session_ended"] = True
    # The episode lives in the evaluation schema selected for this request.
    request_context = copy_context()

    def detached_commit():
        from vectoriis.agent.runtime import current_turn
        from vectoriis.agent.timing import current_timing, current_span
        current_turn.set(None)
        current_timing.set(None)
        current_span.set(None)
        persist_call_node(snapshot)

    def commit():
        try:
            request_context.run(detached_commit)
        except Exception:
            logger.exception("background session commit failed for %s", session_id)
        finally:
            with _session_commits_lock:
                if _session_commits.get(session_id) is thread:
                    _session_commits.pop(session_id, None)

    thread = Thread(target=commit, daemon=True, name=f"persist-{session_id}")
    if session_id:
        with _session_commits_lock:
            _session_commits[session_id] = thread
    thread.start()


def persist_call_node(state: AgentState) -> Dict[str, Any]:
    """Write completed-session episodic memory and explicit profile facts."""
    if not state.get("session_ended", False):
        return {}

    session_id = state.get("session_id")
    customer_id = state.get("customer_id")
    if not session_id:
        raise ValueError("session_id is required to persist a completed call.")

    store = get_working_memory_store()
    events = store.get_session_events(
        session_id,
        customer_id=customer_id,
        limit=1000,
        unassigned_only=not customer_id,
    )
    if not events:
        existing = store.get_episode(session_id)
        if existing is not None:
            logger.info("session %s already finalized; skip duplicate end.", session_id)
            return {"finalized": True, "already_finalized": True}
        # Phiên không có tin khách: xóa hẳn, không giữ row ended/episode trống.
        if store.session_has_customer_turns(session_id):
            logger.warning(
                "session %s has turns but no reconstructable events; keep row for recovery.",
                session_id,
            )
            return {"finalized": False, "already_finalized": False}
        deleted = store.delete_session(session_id)
        try:
            from vectoriis.api.routers.graph_runner import forget_live_session
            forget_live_session(session_id)
        except Exception:
            logger.debug("live session cleanup skipped for %s", session_id, exc_info=True)
        logger.info(
            "session %s had no customer turns; discarded (%s).",
            session_id,
            "deleted" if deleted else "already_absent",
        )
        return {
            "finalized": True,
            "already_finalized": not deleted,
            "empty_session": True,
        }

    existing = store.get_episode(session_id)
    current_event_ids = {event.get("event_id") for event in events}
    if existing is not None:
        previous_ids = set(
            (existing.get("payload") or {}).get("event_ids")
            or existing.get("event_ids")
            or []
        )
        if previous_ids == current_event_ids:
            logger.info("session %s already finalized; skip duplicate end.", session_id)
            return {"finalized": True, "already_finalized": True}

    episode = _episode_from_events(events, state)
    apply_session_summary(episode, events)
    episode["event_ids"] = sorted(current_event_ids)
    episode["channel"] = (state.get("customer_info") or {}).get("channel")
    ended_at = datetime.now(timezone.utc).isoformat()
    from vectoriis.integrations.mcp import call_mcp_tool
    from vectoriis.modules.commerce.repository import _episode_close_allowed
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    if runtime is not None:
        runtime.state = {**(runtime.state or {}), "session_ended": True}
    close_token = _episode_close_allowed.set(True)
    try:
        closed = call_mcp_tool("memory.close_episode", {
            "session_id": session_id,
            "summary": episode.get("summary") or "Session completed.",
            "outcome": episode.get("outcome"),
            "next_action": (episode.get("next_actions") or [None])[0],
        })
    except Exception:
        logger.warning("memory.close_episode was not reached for %s", session_id, exc_info=True)
        closed = None
    finally:
        _episode_close_allowed.reset(close_token)
    if isinstance(closed, dict) and closed.get("status") == "written" and closed.get("summary"):
        episode["summary"] = closed["summary"]
    store.save_episode(
        session_id=session_id,
        customer_id=customer_id,
        ended_at=ended_at,
        payload=episode,
    )
    try:
        from vectoriis.modules.knowledge.gaps.capture import record_outcome
        record_outcome(session_id, episode.get("outcome"))
    except Exception as error:
        logger.warning("knowledge gap outcome capture failed: %s", type(error).__name__)

    profile_updates = _successful_profile_updates(events)
    committed_keys: List[str] = []
    qdrant_warning: Optional[str] = None
    if customer_id and profile_updates:
        try:
            written = get_profile_store().add_profile_facts(
                customer_id=customer_id,
                facts=profile_updates,
                session_id=session_id,
            )
            committed_keys = [fact["key"] for fact in profile_updates]
            from vectoriis.modules.memory.mem0_outbox import enqueue_fact_versions, process_memory_outbox
            try:
                enqueue_fact_versions(store, written if isinstance(written, list) else [])
                process_memory_outbox(store)
            except Exception:
                logger.warning("memory outbox was not queued for session %s", session_id, exc_info=True)
        except Exception as error:
            # Postgres-first happens inside add_profile_facts; surface failure
            # so API can report persistence status honestly.
            qdrant_warning = f"{type(error).__name__}: {error}"
            logger.warning(
                "profile commit failed for session %s: %s",
                session_id,
                error,
                exc_info=True,
            )

    result: Dict[str, Any] = {
        "finalized": True,
        "already_finalized": False,
        "working_events": len(events),
        "episode_session_id": session_id,
        "episode_outcome": episode.get("outcome"),
        "profile_facts_written": committed_keys,
    }
    if qdrant_warning:
        result["persistence_warning"] = qdrant_warning
    return result
