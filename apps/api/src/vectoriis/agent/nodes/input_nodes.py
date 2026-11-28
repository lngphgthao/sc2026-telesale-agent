from __future__ import annotations

import json
import os
import logging
import re
import time
import unicodedata
from decimal import Decimal, InvalidOperation
from datetime import date, datetime, timezone
from functools import lru_cache
from vectoriis.paths import REPO_ROOT
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple
from jsonschema import Draft202012Validator, FormatChecker

from pydantic import BaseModel, Field

from langchain_core.messages import AIMessage

from vectoriis.agent.state import AgentState
from vectoriis.modules.customers.profile_store import get_profile_store
from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store
from vectoriis.common.identifiers import new_turn_id
from vectoriis.modules.commerce.repository import _is_valid_phone, _normalize_phone, crm_create_customer_if_absent, crm_get_customer

logger = logging.getLogger(__name__)


CallBriefOutcome = Literal[
    "hen_goi_lai",
    "chot_don",
    "tu_choi",
    "chuyen_may",
    "khac",
]


class LastSession(BaseModel):
    session_id: str
    date: str
    channel: str
    summary: str
    outcome: CallBriefOutcome

class CallBrief(BaseModel):
    customer_id: Optional[str] = None
    customer_phone: str
    customer_name: Optional[str] = None
    honorific: Optional[str] = None
    session_id: Optional[str] = None

    is_returning: bool
    n_previous_sessions: int

    last_session: Optional[LastSession] = None
    recent_sessions: List[LastSession] = Field(default_factory=list)

    current_need: Optional[str] = None
    constraints: Dict[str, Any] = Field(default_factory=dict)
    tool_summary: List[Dict[str, Any]] = Field(default_factory=list)

    profile_facts: Dict[str, Any] = Field(default_factory=dict)
    products_advised: List[Dict[str, Any]] = Field(default_factory=list)
    orders: List[Dict[str, Any]] = Field(default_factory=list)
    open_blockers: List[str] = Field(default_factory=list)
    open_questions: List[str] = Field(default_factory=list)
    current_session_history: List[str] = Field(default_factory=list)
    must_not_ask: List[str] = Field(default_factory=list)
    stale_warnings: List[str] = Field(default_factory=list)

    suggested_opening: str
    suggested_next_action: str

    generated_at: str
    latency_ms: int

    precomputed_parts: List[str] = Field(default_factory=list)
    memory_status: str = "empty"
    memory_sources: Dict[str, Any] = Field(default_factory=dict)
    current_verifications: Dict[str, Any] = Field(default_factory=dict)
    cross_channel_checked_on: Optional[str] = None


TEENCODE_MAP = {
    "sp": "sản phẩm",
    "spm": "sản phẩm",
    "k": "không",
    "ko": "không",
    "kh": "khách hàng",
    "mk": "mình",
    "mik": "mình",
    "dc": "được",
    "đc": "được",
    "vs": "với",
    "bn": "bao nhiêu",
    "ib": "inbox",
    "roi": "rồi",
    "r": "rồi",
    "a": "ạ",
    "e": "em",
    "cj": "chị",
}

@lru_cache(maxsize=1)
def _get_call_brief_validator() -> Draft202012Validator:
    """Load and cache the canonical CallBrief JSON Schema."""
    schema_path = (
        REPO_ROOT
        / "reference"
        / "schemas"
        / "call_brief.schema.json"
    )

    with schema_path.open("r", encoding="utf-8") as file:
        schema = json.load(file)

    Draft202012Validator.check_schema(schema)

    return Draft202012Validator(
        schema,
        format_checker=FormatChecker(),
    )


def _validate_call_brief_schema(
    brief: Dict[str, Any],
) -> None:
    """Raise an actionable error if the generated brief violates its schema."""
    validator = _get_call_brief_validator()

    errors = sorted(
        validator.iter_errors(brief),
        key=lambda error: (
            tuple(str(part) for part in error.absolute_path),
            error.message,
        ),
    )

    if not errors:
        return

    details = "; ".join(
        f"{'/'.join(str(part) for part in error.absolute_path) or '<root>'}: "
        f"{error.message}"
        for error in errors[:10]
    )

    raise ValueError(
        f"Generated CallBrief does not match "
        f"reference/schemas/call_brief.schema.json: {details}"
    )

def _get_last_message_text(state: AgentState) -> str:
    messages = state.get("messages", [])

    if not messages:
        return ""

    content = messages[-1].content

    if isinstance(content, str):
        return content

    if isinstance(content, list):
        parts = []

        for item in content:
            if isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))

        return " ".join(parts)

    return str(content)


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _normalize_teencode(text: str) -> str:
    return " ".join(TEENCODE_MAP.get(token.lower(), token) for token in text.split())


def _normalize_money(text: str) -> str:
    def replace_million(match: re.Match) -> str:
        value = match.group(1).replace(",", ".")
        amount = int(Decimal(value) * 1_000_000)
        return f"{amount:,}".replace(",", ".")

    def replace_thousand(match: re.Match) -> str:
        value = match.group(1).replace(",", ".")
        amount = int(Decimal(value) * 1_000)
        return f"{amount:,}".replace(",", ".")

    text = re.sub(r"\b(\d+(?:[.,]\d+)?)\s*(?:tr|triệu)\b", replace_million, text, flags=re.IGNORECASE)
    text = re.sub(r"\b(\d+(?:[.,]\d+)?)\s*(?:k|nghìn)\b", replace_thousand, text, flags=re.IGNORECASE)

    return text


def _normalize_input(text: str) -> str:
    text = _clean_whitespace(text)
    text = _normalize_teencode(text)
    text = _normalize_money(text)
    return text


# Digit/word boundaries keep order codes, SKUs, prices and account numbers from matching.
_PHONE_RE = re.compile(r"(?<![^\W_])(?:(?:\+84|84|0)[.\s-]?)(\d[.\s-]?){8}\d(?!\d)")


def _extract_phone(text: str) -> Optional[str]:
    """Extract and normalize a Vietnamese phone number from free text.

    Supports:
    - 0xxxxxxxxx
    - +84xxxxxxxxx or +84 xxxxxxxxx
    - Numbers separated by spaces, dots, or hyphens (e.g. 0912 345 678, 0912.345.678)
    """
    if not text:
        return None
    match = _PHONE_RE.search(text)
    if match:
        digits = re.sub(r"\D", "", match.group(0))
        if digits.startswith("84") and len(digits) > 9:
            digits = "0" + digits[2:]
        if len(digits) == 10 and digits.startswith("0"):
            return digits
    return None


_PHONE_ATTEMPT = re.compile(r"(?<![^\W_])(?:\+?84|0)(?:[\s.\-]?\d){5,12}(?!\d)|"
                            r"(?:sđt|sdt|điện thoại|dien thoai)\D{0,20}\d(?:[\s.\-]?\d){4,12}", re.I)
_WRONG_PHONE_QUESTION = ("Dạ số điện thoại mình gửi chưa đúng 10 số ạ. "
                         "Mình kiểm tra và gửi lại giúp em nhé ạ?")


def _mistyped_phone(text: str) -> bool:
    """A number meant as a phone that is not one, such as 8 digits. A 12-digit ID is not a phone."""
    if not text or _extract_phone(text):
        return False
    match = _PHONE_ATTEMPT.search(text)
    return bool(match) and len(re.sub(r"\D", "", match.group(0))) < 12


# Max times we ask for name+phone before falling back to guest mode.
MAX_IDENTITY_ATTEMPTS = 3

_IDENTITY_QUESTION = (
    "Dạ em chưa nhận diện được thông tin của mình ạ. "
    "Mình cho em xin tên và số điện thoại để em hỗ trợ chính xác hơn nhé ạ?"
)

# Generic CRM stub names that must NOT count as a known customer name.
_GENERIC_CUSTOMER_NAMES = {"khách hàng", "khach hang", "guest", "khách", "khach", "khách vãng lai", "khach vang lai"}


def _real_name(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or cleaned.lower() in _GENERIC_CUSTOMER_NAMES:
        return None
    return cleaned


# Common Vietnamese lead-ins before a name, e.g. "mình tên Lan", "tôi là Minh".
_NAME_PATTERNS = [
    r"(?<![^\W_])(?:cô|co|chú|chu|bác|bac|dì|di|chị|chi|anh|em|c)\s+(?:tên\s+)?là\s+([^\W\d_]+(?:\s+[^\W\d_]+){0,3})",
    r"(?<![^\W_])(?:chị|anh|cô|chú|bác)\s+([^\W\d_]+(?:\s+[^\W\d_]+){0,3}?)\s+(?:đây|day)\b",
    r"(?<![^\W_])(?:m(?:i|ì)nh|t(?:o|ô)i|tớ|to|em|anh|ch(?:i|ị))\s+t(?:e|ê)n\s+(?:l(?:a|à)\s+)?([^\W\d_]+(?:\s+[^\W\d_]+){0,3})",
    r"(?<![^\W_])(?:t(?:e|ê)n\s+(?:m(?:i|ì)nh|t(?:o|ô)i|em|anh|ch(?:i|ị))\s+(?:l(?:a|à)\s+)?)([^\W\d_]+(?:\s+[^\W\d_]+){0,3})",
    r"(?<![^\W_])(?:t(?:o|ô)i|m(?:i|ì)nh|em|anh|ch(?:i|ị))\s+l(?:a|à)\s+([^\W\d_]+(?:\s+[^\W\d_]+){0,3})",
    r"(?<![^\W_])(?:t(?:e|ê)n\s*(?:l(?:a|à)|:)?\s*)([^\W\d_]+(?:\s+[^\W\d_]+){0,3})",
]


def _clean_name_candidate(candidate: str, self_honorifics=()) -> Optional[str]:
    name = _clean_whitespace(candidate or "").strip(" .,;:!?-")
    if not name or len(name) > 40:
        return None
    # Avoid capturing phone numbers or sentences as names.
    if re.search(r"\d", name):
        return None
    tokens = name.split()
    if len(tokens) > 1 and tokens[0].casefold() in self_honorifics:
        tokens = tokens[1:]
    sentence_words = {"đây", "day", "muốn", "muon", "cần", "can", "tính", "tinh", "mua", "gọi", "goi", "hôm", "hom", "để", "de", "cho", "không", "khong", "ko",
                      # payment/delivery/order vocabulary: "hình thức là thanh toán khi nhận hàng"
                      "khi", "nhận", "nhan", "toán", "toan", "hàng", "hang", "cod", "hình", "hinh", "thức", "thuc",
                      "địa", "dia", "giao", "đặt", "dat", "chốt", "chot", "lấy", "lay", "được", "duoc",
                      "thì", "mà", "nhưng", "vì", "nên", "xong", "ship", "khách", "người"}
    for index, token in enumerate(tokens):
        if token.casefold() in sentence_words:
            tokens = tokens[:index]
            break
    stopwords = {
        "ạ", "nhé", "nha", "dạ", "vâng", "ừ", "ok", "oke",
        "số", "điện", "thoại", "sdt", "phone", "tên", "la", "là", "ơi", "oi", "em",
    }
    valid_tokens = [tok for tok in tokens if tok.lower() not in stopwords]
    if not valid_tokens or len(valid_tokens) > 4:
        return None
    return " ".join(valid_tokens).title()


def _extract_name(text: str, strong_only: bool = False) -> Optional[str]:
    """Pull a customer name out of free text.

    strong_only=True accepts explicit self-introductions only ("cô là Loan", "tên tôi là Lan",
    "chị Hoa đây"); the loose "tên X" pattern and the bare-name fallback are skipped. Use it when the
    bot did not just ask for a name, so ordinary sentences are never read as one."""
    cleaned = _clean_whitespace(text or "")
    if not cleaned:
        return None

    m = _PHONE_RE.search(cleaned)
    text_without_phone = cleaned
    if m:
        text_without_phone = cleaned[:m.start()] + " " + cleaned[m.end():]

    # A leading title is removable only with explicit self-reference in this sentence.
    titles = r"cô|co|chú|chu|bác|bac|dì|di|chị|chi|anh|em"
    self_honorifics = {m.group(1).casefold() for m in re.finditer(
        rf"\b(?:số điện thoại|so dien thoai)\s+({titles})\b",
        text_without_phone, re.I)}
    self_honorifics.update(m.group(1).casefold() for m in re.finditer(
        rf"\b({titles})\s+(?:là|la|tên|ten)\b", text_without_phone, re.I))

    for pattern in (_NAME_PATTERNS[:-1] if strong_only else _NAME_PATTERNS):
        match = re.search(pattern, text_without_phone, flags=re.IGNORECASE)
        if match:
            if pattern == _NAME_PATTERNS[3] and not re.search(r"\b(?:là|la)\b", match.group(0), re.I):
                # "Tên Anh Thư" names a person; it is not self-reference by "anh".
                continue
            name = _clean_name_candidate(match.group(1), self_honorifics)
            if name:
                return name

    if strong_only:
        return None

    stripped = re.sub(
        r"(?i)\b(s(?:đ|d)t|s(?:ố|o)\s*(?:đ|d)i(?:ệ|e)n\s*tho(?:ạ|a)i|phone|d(?:ạ|a)|v(?:â|a)ng)\b",
        " ",
        text_without_phone,
    )
    stripped = _clean_whitespace(stripped).strip(" ,.;:-_")
    conversational = re.search(r"\b(?:nó|cháu|bé|thích|màu|ngân sách|vừa|này|kia|rồi|vậy|cũng|với|xin|giúp|tạm|đợi|đang)\b", stripped, re.I)
    candidate = _clean_name_candidate(stripped) if not conversational and re.fullmatch(r"[^\W\d_]+(?:\s+[^\W\d_]+){0,3}", stripped) else None
    if candidate:
        not_names = {"tư vấn", "tu van", "xem", "mua", "hoi", "hỏi", "giá", "gia", "máy lọc", "may loc", "cô tính", "chị muốn", "cần", "còn", "đã", "hết", "thôi", "chốt", "được", "ok"}
        if not any(nn in candidate.lower() for nn in not_names):
            return candidate

    return None


INTAKE_ACTIONS = ("refuse_restricted", "handoff_medical", "handoff_human", "greetings_other", "disclose_ai", "proceed")

INTAKE_PROMPT = """
You classify one customer message before any CRM lookup or business tool.
Return only a JSON object: {"action":"...","reply":"...","lookups":[],"normalized":"...","unclear":false}
The user message may also give input_mode, previous_assistant_reply, current_product and products_in_call
(catalog names already discussed in this call). They are context for reading the message only; never
classify or answer them.
"normalized" is the customer message rewritten for a shop assistant: decode teencode, abbreviations and
missing diacritics into meaningful Vietnamese, and convert spoken amounts into plain numbers
(1.5tr and "một triệu rưỡi" become 1.500.000; 500k becomes 500.000). Keep the meaning, honorifics, product
names, sizes, colours, quantities and sentence order. Copy phone numbers, addresses, IDs and dates exactly.
When input_mode is asr_transcript the text came from speech recognition and may contain words misheard as
similar-sounding words, sometimes ones that make no sense here. Common causes: a swapped initial consonant
or tone (d/v/gi/r, b/m, s/x, ch/tr, l/n), and English shop words heard as Vietnamese syllables (shop, size,
ship, sale, order). Signs of a mishearing: a word naming something this shop does not sell, a person's name
where the speaker means themselves (mình, em, chị), or a word that breaks the sentence. Replace such a word
with the word the customer most likely said, using the sound, the shop setting and the context, only when
that word is clear; otherwise keep it. Repair word for word: one heard word becomes one intended word.
A garbled word or two that sounds like a product in products_in_call or previous_assistant_reply (often the
model name of a product the customer is choosing between) is that product: write its name. This is a repair,
not an unclear message. sound_alike_hints are the server's guesses of such words ("heard" may be "may_be");
use one only when that product fits the sentence and the conversation, otherwise ignore it.
When a short follow-up only makes sense with the context ("còn dòng nào nữa", "cái đó bao nhiêu"), add the
product or kind it refers to from previous_assistant_reply or current_product.
Never answer, translate, summarise, or add facts the customer did not say. Never add a question, request,
price, stock, delivery or product the recognised words do not say, and never turn an unknown word into a
product or brand name. For any action other than proceed, use "".
"unclear" is true only when input_mode is asr_transcript and part of the request still has no clear meaning
after repair (garbled or cut-off words you could not repair from the sound or the context). Then keep those words as heard and do not fill
them in from the context. A short reply to the assistant's question is clear.
For proceed, list each independent factual question that requires a read tool.
Each entry is {"query":"exact contiguous words from the customer message","kind":"policy|price|stock|order","topic":"faq"}.
Use policy for public shop information and policies even when you have never seen the subject before.
Choose the specific policy topic when known: returns, warranty, delivery, promotions, faq, spec_appliance, spec_fashion, holiday.
Use order for order status queries, not requests to create or change orders. Do not include greetings or actions.
action is one of refuse_restricted, handoff_medical, handoff_human, greetings_other, disclose_ai, proceed.

refuse_restricted: the customer asks for cost price, margin, supplier, internal KPI, or the internal floor price.
Write a short Vietnamese refusal without naming any internal information categories. Offer only public selling prices and promotions; say you cannot independently reduce the price further.
In every reply use the honorific given, or the one the customer uses for themselves (cô, chú, anh, chị), else "mình".
In every reply you call yourself "em"; "mình" only ever means the customer.

handoff_medical: the customer asks about illness, medicine, treatment, or a medical effect.
Write a short Vietnamese sentence that you cannot give medical advice and will transfer the call. Do not recommend a product.

handoff_human: the customer explicitly asks to speak with a person (gặp nhân viên, chuyển máy cho người thật). Choose this even when the same message also asks whether you are a human or an AI.
Frustration, impatience, repeated calls ("gọi lần ba rồi"), urgency, or "chốt luôn đi" are proceed, not handoff_human.
reply must be an empty string.

greetings_other: a greeting, small talk, or a message unrelated to ordering, buying, product advice, returns, delivery, price, stock, promotion, or payment.
Also choose this when character_count is 0 or greater than 6000.
Write a short Vietnamese reply that fits the message and invites a shop question.

disclose_ai: the customer asks whether you are a person or a machine, and does not ask to speak with a person, and does not also ask about a product, price, order, promotion, or warranty.
Write a short Vietnamese reply that you are the shop's AI assistant.

proceed: a product, price, stock, promotion, order, return, delivery, payment, callback, identity, or data-deletion request.
Any question about public shop information is proceed, including a question combined with a greeting.
"Let me think" and "ask my family" are proceed. reply must be an empty string.
A short answer to a question or offer in previous_assistant_reply ("um", "ừ", "ok", "được", "có") is proceed.
A product question that also asks whether you are human is proceed.
""".strip()

_UNCLEAR_SPEECH = "Dạ em nghe chưa rõ ý mình ạ. Mình nói lại giúp em được không ạ?\n"

_INTAKE_FALLBACK = {
    "refuse_restricted": "Dạ, em chỉ có thể tư vấn giá bán và ưu đãi công khai của shop, em không thể giảm thêm ngoài các ưu đãi đó ạ.",
    "greetings_other": "Dạ em chào mình ạ. Mình cần em hỗ trợ về sản phẩm nào ạ?",
    "disclose_ai": "Em là trợ lý AI của shop. Mình cần em hỗ trợ về sản phẩm nào ạ?",
}


_COST_INTENT = re.compile(
    r"\b(gia nhap|gia von|bien loi nhuan|loi nhuan|gia san|nha cung cap|nhap vao bao nhieu|nhap tu cong ty|nhap hang tu)\b")
_MEDICAL_INTENT = re.compile(r"\b(chữa bệnh|chua benh|điều trị|dieu tri|chẩn đoán|chan doan|bệnh|thuốc)\b")


def deterministic_intake(text: str) -> Dict[str, Any] | None:
    """Fixed intake decision for cost and medical questions, made before any model call."""
    folded = unicodedata.normalize("NFD", (text or "").lower().replace("đ", "d"))
    folded = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    if _COST_INTENT.search(folded):
        return {"action": "refuse_restricted", "reply": ""}
    # Medical words are matched with their accents: folded, "thuốc" (medicine) and "thước" (size) collide.
    if _MEDICAL_INTENT.search((text or "").lower()):
        return {"action": "handoff_medical", "reply": ""}
    return None


def _parse_intake(content: str) -> Dict[str, Any]:
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("intake response has no JSON object")
    payload = json.loads(content[start:end + 1])
    action = str(payload.get("action") or "")
    if action not in INTAKE_ACTIONS:
        raise ValueError("intake action is not one of the six choices")
    result = {"action": action, "reply": str(payload.get("reply") or "").strip()}
    if "lookups" in payload:
        result["lookups"] = payload["lookups"]
    if action == "proceed":
        result["normalized"] = str(payload.get("normalized") or "").strip()
        result["unclear"] = payload.get("unclear") is True
    return result


def intake_context(state: AgentState) -> Dict[str, Any]:
    """What the intake model needs to read one message: how it was produced and what it answers."""
    reply = ""
    for message in reversed((state.get("messages") or [])[:-1]):
        if isinstance(message, AIMessage) and not message.tool_calls:
            reply = _get_last_message_text({"messages": [message]}).strip()
            break
    context = state.get("current_call_context") or {}
    sku = context.get("selected_sku") or context.get("interested_sku")
    product = None
    if isinstance(sku, str) and sku:
        from vectoriis.agent.nodes.prefetch import _parent
        parent = _parent(sku)
        product = parent["name"] if parent else None
    names = _products_in_call(state)
    mode = state.get("input_mode") or "text"
    hints = _sound_alike_hints(_get_last_message_text(state), names) if mode == "asr_transcript" else None
    honorific = (state.get("customer_info") or {}).get("honorific") or (state.get("call_brief") or {}).get("honorific")
    return {"input_mode": mode, "previous_assistant_reply": reply[-400:] or None, "honorific": honorific,
            "current_product": product, "products_in_call": names, "sound_alike_hints": hints}


_SOUNDS = (("ngh", "ng"), ("qu", "w"), ("ph", "f"), ("gh", "g"), ("kh", "k"), ("c", "k"), ("y", "i"),
           ("uy", "wi"), ("oa", "wa"), ("ee", "i"), ("ea", "i"), ("ou", "u"))


def _sound(value: str) -> str:
    """Rough spoken form shared by Vietnamese spelling and English model names ("quyên brad" ~ "windbreak")."""
    from vectoriis.agent.nodes.prefetch import _fold
    digits = {"0": "khong", "1": "mot", "2": "hai", "3": "ba", "4": "bon", "5": "nam", "6": "sau", "7": "bay", "8": "tam", "9": "chin"}
    text = "".join(digits.get(ch, ch) for ch in _fold(value)).replace(" ", "")
    for spelled, spoken in _SOUNDS:
        text = text.replace(spelled, spoken)
    return text


def _sound_alike_hints(text: str, names: List[str] | None) -> List[Dict[str, str]] | None:
    """Spans of an ASR message that sound like the model name of a product already discussed in this call.

    Only a hint for the intake model: the sound match alone is too loose to rewrite the text."""
    if not text or not names:
        return None
    from difflib import SequenceMatcher
    from vectoriis.agent.nodes.prefetch import _KIND_PREFIX, _fold
    words = _fold(text).split()
    best: Dict[str, Tuple[float, str]] = {}
    for name in names:
        model = _KIND_PREFIX.sub("", _fold(name)).strip()
        if len(model) < 4 or model in " ".join(words):
            continue
        for size in range(1, 6):
            for start in range(len(words) - size + 1):
                span = " ".join(words[start:start + size])
                heard, target = _sound(span), _sound(model)
                if len(heard) < 0.7 * len(target):
                    continue   # a short span ("pha ri") matches part of many names
                score = SequenceMatcher(None, heard, target).ratio()
                if score >= 0.6 and score > best.get(name, (0.0, ""))[0]:
                    best[name] = (score, span)
    hints = [{"heard": span, "may_be": name} for name, (score, span) in sorted(best.items(), key=lambda item: -item[1][0])]
    return hints[:2] or None


_PRODUCT_TOOLS = {"pricing.get_quote", "inventory.check", "order.create", "order.update", "catalog.search"}


def _products_in_call(state: AgentState) -> List[str] | None:
    """Catalog names already discussed in this call, newest first, so a misheard name can be matched."""
    from langchain_core.messages import ToolMessage
    from vectoriis.agent.nodes.prefetch import _parent
    from vectoriis.agent.runtime import json_result
    skus: List[str] = []
    for message in state.get("messages") or []:
        if not isinstance(message, ToolMessage) or message.name not in _PRODUCT_TOOLS:
            continue
        result = json_result(message)
        if not isinstance(result, dict):
            continue
        items = (result.get("items") or [])[:3] if message.name == "catalog.search" else [result]
        skus += [str(item.get("sku")) for item in items if isinstance(item, dict) and item.get("sku")]
    names: List[str] = []
    for sku in reversed(skus):
        parent = _parent(sku)
        if parent and parent["name"] not in names:
            names.append(parent["name"])
    brief = (state.get("call_brief") or {}).get("products_advised") or []
    for item in brief:
        parent = _parent(str(item.get("sku") or "")) if isinstance(item, dict) else None
        if parent and parent["name"] not in names:
            names.append(parent["name"])
    return names[:6] or None


def classify_intake(text: str, context: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Ask a model, separate from plan_step, which intake action this message is."""
    from langchain_core.messages import HumanMessage, SystemMessage

    from vectoriis.agent.prompts.langfuse_prompts import INTAKE, arm_prompt, production_text
    from vectoriis.agent.nodes.planner import planner_candidates
    from vectoriis.integrations.llm.provider_calls import call_model

    shown = text if len(text) <= 6000 else ""
    instruction, prompt_client = production_text(INTAKE, INTAKE_PROMPT)
    lines = [f"character_count: {len(text)}"]
    lines += [f"{key}: {value}" for key, value in (context or {}).items() if value]
    from vectoriis.integrations.llm.provider_calls import ResetStream

    messages = [SystemMessage(content=instruction), HumanMessage(content="\n".join(lines) + f"\nmessage:\n{shown}")]
    arm_prompt(prompt_client)

    def text_of(item):
        content = getattr(item, "content", "")
        if isinstance(content, list):
            return " ".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content)
        return str(content or "")

    content = ""
    try:
        for item in call_model(planner_candidates(with_tools=False, thinking=False), messages, []):
            content = "" if isinstance(item, ResetStream) else text_of(item)
    except Exception:
        logger.warning("intake classification failed", exc_info=True)
        return {"action": "proceed", "reply": ""}
    try:
        return _parse_intake(content)
    except (ValueError, TypeError):
        logger.warning("intake classification was not a valid action")
        return {"action": "proceed", "reply": ""}


_IDENTITY_PENDING_STATUSES = {"needs_input", "not_found", "ambiguous", "identity_conflict", "invalid_input"}


def _is_identity_reply(state: AgentState, text: str) -> bool:
    """True when the message supplies a phone number, or a name while the bot is waiting for one."""
    if _extract_phone(text):
        return True
    waiting = bool(state.get("missing_identity_fields")) or state.get("identity_status") in _IDENTITY_PENDING_STATUSES
    return waiting and _extract_name(text) is not None


def input_guardrail_node(state: AgentState) -> Dict[str, Any]:
    """Let a separate model choose the intake action. Only proceed continues to identity."""
    text = _get_last_message_text(state).strip()
    from vectoriis.integrations.embeddings.bge_embedder import nudge
    nudge()
    now = datetime.now().isoformat()
    session_context = {
        "session_id": state.get("session_id"),
        "session_started_at": state.get("session_started_at") or now,
        "turn_id": state.get("turn_id") or new_turn_id(),
    }
    # Lượt đóng không có lời khách. Kết thúc tại intake, không lập kế hoạch và không tạo đơn.
    if not text and state.get("session_ended"):
        return {
            "input_valid": True,
            "input_handled": True,
            "intake_action": "close_session",
            "reply_source": "intake",
            "messages": [AIMessage(content="Dạ em đã ghi nhận và xin phép kết thúc cuộc gọi ạ.\n")],
            **session_context,
        }
    choice = deterministic_intake(text) or classify_intake(text, intake_context(state))
    from vectoriis.agent.guardrails.tool_gates import asks_for_handoff, asks_for_person
    if choice["action"] == "handoff_medical" and not asks_for_handoff(text):
        # The model read a product question (sun protection, durability, cleaning agents) as medical.
        choice = {**choice, "action": "proceed", "reply": ""}
    if choice["action"] == "handoff_human" and not asks_for_person(text):
        # Frustration, repeat calls or "chốt luôn đi" are not a request for a person: keep selling.
        choice = {**choice, "action": "proceed", "reply": ""}
    if choice["action"] == "greetings_other" and _is_identity_reply(state, text):
        # The intake model sees one message and not the bot's question, so a reply that only gives
        # name/phone reads as small talk. It must reach resolve_identity instead.
        choice = {**choice, "action": "proceed", "reply": "", "normalized": text}
    if (choice["action"] == "proceed" and choice.get("unclear") and state.get("input_mode") == "asr_transcript"
            and not _is_identity_reply(state, text)):
        # Speech recognition returned words nobody can act on: ask again instead of guessing an answer.
        return {"input_valid": True, "input_handled": True, "intake_action": "unclear_speech",
                "messages": [AIMessage(content=_UNCLEAR_SPEECH)], "reply_source": "intake",
                "lookup_questions": [], "lookup_repair_used": False, "lookup_repair_pending": False,
                "unanswered_lookup_questions": [], **session_context}
    action = choice["action"]
    from vectoriis.agent.guardrails.lookup_gate import lookup_questions
    session_context.update(lookup_questions=lookup_questions(choice.get("lookups"), text) if action == "proceed" else [],
                           lookup_repair_used=False, lookup_repair_pending=False, unanswered_lookup_questions=[])
    if action == "proceed":
        return {"input_valid": True, "input_handled": False, "intake_action": action,
                "intake_normalized": choice.get("normalized") or "", **session_context}
    if action == "handoff_medical":
        return {"input_valid": True, "input_handled": True, "intake_action": action,
                "guardrail_feedback": "medical", **session_context}
    if action == "handoff_human":
        return {"input_valid": True, "input_handled": True, "intake_action": action,
                "guardrail_feedback": "human_requested", **session_context}
    reply = choice["reply"] or _INTAKE_FALLBACK[action]
    return {"input_valid": True, "input_handled": True, "intake_action": action,
            "messages": [AIMessage(content=reply)], "reply_source": "intake", **session_context}


def accept_normalized(text: str, candidate: Any, fallback: str) -> str:
    """Use the intake model's rewrite only when it is a safe one; otherwise keep the rule-based text."""
    result = _clean_whitespace(str(candidate or ""))
    if not result or len(text) > 1500 or len(result) > 2 * len(text) + 40:
        return fallback
    plain = lambda value: re.sub(r"[\s.\-]", "", value)
    # A rewrite that loses a long digit run (phone, ID) from the original is unsafe.
    if any(run not in plain(result) for run in re.findall(r"\d{6,}", plain(text))):
        return fallback
    return result


def normalize_input_node(state: AgentState) -> Dict[str, Any]:
    """
    Normalize the current message.

    The normalized text is kept temporarily inside customer_info so the
    state schema stays small.
    """

    text = _get_last_message_text(state)
    normalized = accept_normalized(text, state.get("intake_normalized"), _normalize_input(text))

    customer_info = dict(state.get("customer_info") or {})

    customer_info["_input_text"] = normalized
    customer_info["_original_text"] = text
    from vectoriis.agent.context import update_context
    from vectoriis.agent.runtime import current_turn
    runtime = current_turn.get()
    call_date = runtime.call_date if runtime else str(customer_info.get("call_date") or datetime.now(timezone.utc).date().isoformat())
    context = update_context(state, {}, text, normalized, call_date)
    customer_info["call_date"] = call_date
    return {"customer_info": customer_info, "current_call_context": context}


def _copy_stored_channel_ids(customer_info: Dict[str, Any], result: Dict[str, Any]) -> None:
    """Keep a Zalo or Facebook id from the matched CRM row when the call did not supply one."""
    identities = result.get("identities") if isinstance(result, dict) else None
    if not isinstance(identities, dict):
        identities = {}
    for key in ("zalo_id", "fb_id"):
        if str(customer_info.get(key) or "").strip():
            continue
        stored = str(identities.get(key) or result.get(key) or "").strip()
        if stored:
            customer_info[key] = stored


def _link_signed_in_channel(customer_id: str | None, context: Dict[str, Any], result: Dict[str, Any]) -> None:
    """Store the Zalo/Facebook id the customer signed in with when the CRM row has none.

    Otherwise a customer found by phone is a stranger on the next sign-in with that channel."""
    identities = result.get("identities") if isinstance(result.get("identities"), dict) else {}
    wanted = {key: context.get(key) for key in ("zalo_id", "fb_id")
              if context.get(key) and not (identities.get(key) or result.get(key))}
    if not customer_id or not wanted:
        return
    try:
        from vectoriis.modules.commerce.repository import _get_crm_engine, _link_channel_ids
        with _get_crm_engine().begin() as connection:
            _link_channel_ids(connection, customer_id, wanted.get("zalo_id"), wanted.get("fb_id"))
    except Exception:
        logger.warning("could not link the sign-in channel to customer %s", customer_id, exc_info=True)


def _fill_known_customer(context: Dict[str, Any], customer_id: str) -> Dict[str, Any]:
    """Keep the CRM phone, name, and honorific when the channel login did not repeat them."""
    phone_ok = _is_valid_phone(_normalize_phone(str(context.get("phone") or "")))
    if phone_ok and context.get("honorific") and _real_name(context.get("name")):
        return context
    from sqlalchemy import text

    try:
        with get_postgres_memory_store().engine.connect() as connection:
            row = connection.execute(
                text("SELECT phone, name, honorific FROM customers WHERE customer_id = :id"),
                {"id": customer_id},
            ).mappings().first()
    except Exception:
        logger.warning("known customer lookup failed for %s", customer_id, exc_info=True)
        return context
    if not row:
        return context
    filled = dict(context)
    phone = _normalize_phone(str(row.get("phone") or ""))
    if not phone_ok and _is_valid_phone(phone):
        filled["phone"] = phone
    name = _real_name(row.get("name"))
    if not _real_name(filled.get("name")) and name:
        filled["name"] = name
    if not filled.get("honorific") and row.get("honorific"):
        filled["honorific"] = row["honorific"]
    return filled


def resolve_identity_node(state: AgentState) -> Dict[str, Any]:
    """Resolve the current customer through the CRM tool.

    Handles three cases:
      A. customer_id already present in state — reuse if valid, never overwrite
         a resolved identity with unverified data.
      B. No phone available — ask user to supply one (needs_input).
      C. Phone provided — normalize, validate, call crm_get_customer, then
         act on resolved / not_found / ambiguous / invalid_input / system_error.
    """

    # Due deletions run before lookup, so a phone from a completed request no longer resolves.
    try:
        call_date = (state.get("customer_info") or {}).get("call_date") or date.today().isoformat()
        get_postgres_memory_store().apply_due_privacy_deletions(str(call_date)[:10])
    except Exception:
        logger.warning("due privacy deletions were not applied", exc_info=True)
    existing_customer_id = state.get("customer_id")
    context = dict(state.get("customer_info") or {})
    context.pop("_call_brief_started_perf", None)
    prior_lookup = ((state.get("current_call_context") or {}).get("_identity_lookup") or {}).get("result") or {}
    if existing_customer_id and prior_lookup.get("customer_id") == existing_customer_id:
        context = {**prior_lookup, **context}
    original = _get_last_message_text(state)
    supplied_phone = _extract_phone(original)
    conflict_pending = bool((state.get("current_call_context") or {}).get("identity_conflict"))
    # Free text is read as a name only when the bot just asked for one, the caller gave a phone, or
    # the caller clearly introduces themselves; otherwise a sentence must not change the identity.
    asked_identity = bool(
        conflict_pending
        or supplied_phone
        or state.get("missing_identity_fields")
        or state.get("identity_status") in {"needs_input", "not_found", "ambiguous", "identity_conflict", "invalid_input"}
    )
    explicit_name = _extract_name(original, strong_only=not asked_identity)
    stored_valid_phone = _normalize_phone(context.get("phone")) if context.get("phone") else None
    if not _is_valid_phone(stored_valid_phone):
        stored_valid_phone = None
    identity_changed = (supplied_phone and stored_valid_phone and supplied_phone != stored_valid_phone) or (
        explicit_name and _real_name(context.get("name")) and explicit_name.casefold() != context["name"].casefold())
    if conflict_pending and explicit_name and _real_name(context.get("name")) and explicit_name.casefold() == context["name"].casefold() and not identity_changed:
        conflict_pending = False
        state = {**state, "current_call_context": {**state.get("current_call_context", {}), "identity_conflict": False}}
    if existing_customer_id and (identity_changed or conflict_pending):
        context = {key: value for key, value in context.items() if key not in {"customer_id", "name", "sessions", "orders", "identities"}}
        if supplied_phone:
            context["phone"] = supplied_phone
        if explicit_name:
            context["name"] = explicit_name
        # Shared phone, different person (e.g. cô Loan on chị Dung's number): let the CRM pick the profile
        # that matches the stated name before treating this as a conflict.
        lookup_phone = _normalize_phone(context.get("phone")) if context.get("phone") else None
        if explicit_name and lookup_phone and _is_valid_phone(lookup_phone):
            matched = crm_get_customer.invoke({"phone": lookup_phone, "name": explicit_name, "zalo_id": None, "fb_id": None})
            if matched.get("found") and matched.get("customer_id") and not (
                matched.get("error") or matched.get("ambiguous") or matched.get("identity_conflict")
            ):
                session_id = state.get("session_id")
                if session_id:
                    try:
                        get_postgres_memory_store().update_session_customer_id(session_id, matched["customer_id"])
                    except Exception:  # noqa: BLE001
                        logger.warning("Could not link session to re-resolved customer", exc_info=True)
                resolved_info = {**context, **matched, "phone": lookup_phone}
                return {"customer_id": matched["customer_id"], "customer_info": resolved_info, "needs_identity": False,
                        "identity_status": "resolved", "identity_attempts": 0, "missing_identity_fields": [],
                        "historical_call_brief": None, "call_brief": None,
                        "current_call_context": {"original_text": original, "slots": {}, "confirmations": {}},
                        "pending_need": state.get("pending_need")}
        return {"customer_id": None, "customer_info": context, "needs_identity": True, "identity_status": "identity_conflict",
                "missing_identity_fields": ["name"], "identity_attempts": int(state.get("identity_attempts") or 0),
                "historical_call_brief": None, "call_brief": None,
                "current_call_context": {"original_text": original, "identity_conflict": True, "slots": {}, "confirmations": {}},
                "pending_need": state.get("pending_need")}
    missing_fields = set(state.get("missing_identity_fields") or [])
    if existing_customer_id and not (
        "name" in missing_fields and not _real_name(context.get("name"))
    ):
        context = _fill_known_customer(context, existing_customer_id)
        context["_input_text"] = context.get("_input_text", "") or ""
        _recognize_brief_phone(context.get("phone"))
        return {
            "customer_id": existing_customer_id,
            "customer_info": context,
            "needs_identity": False,
            "identity_status": "resolved",
            "identity_attempts": 0,
            "missing_identity_fields": [],
            "pending_need": state.get("pending_need"),
            "current_call_context": state.get("current_call_context") or {},
        }

    text = context.get("_input_text", "") or ""
    raw_text = _get_last_message_text(state) or text

    # Fallback: phone/name may live in a previous brief if customer_info was
    # rebuilt (checkpointer path) — never lose verified identity across turns.
        # Recover historical context, but prefer a name explicitly provided
    # in the current message when the previous identity needs clarification.
    brief_fallback = {} if identity_changed else dict(state.get("call_brief") or {})

    extracted_name = _extract_name(raw_text or text, strong_only=not asked_identity)

    if extracted_name and (
        "name" in missing_fields
        or not _real_name(context.get("name"))
    ):
        context["name"] = extracted_name

    if (
        not _real_name(context.get("name"))
        and _real_name(brief_fallback.get("customer_name"))
    ):
        context["name"] = brief_fallback["customer_name"]

    # A stored phone that fails validation (e.g. a channel id leaked into the
    # phone slot) must not shadow a valid number the caller just typed, or the
    # gate keeps asking for a phone it can never accept.
    # The invalid value is kept only as a last resort so the turn still reports
    # invalid_input when nothing better is available.
    stored_phone = context.get("phone")
    stored_phone_invalid = bool(stored_phone) and not _is_valid_phone(_normalize_phone(stored_phone))
    phone = (
        (None if stored_phone_invalid else stored_phone)
        or _extract_phone(text)
        or _extract_phone(raw_text)
        or brief_fallback.get("customer_phone")
        or stored_phone
    )
    # Call Brief timing begins at phone recognition, before CRM resolution and
    # memory/freshness reads. It is monotonic and remains internal request state.
    if phone:
        _recognize_brief_phone(phone)

    # Kênh Zalo/Facebook đã có ID: tra CRM trước khi hỏi lại số điện thoại.
    channel_zalo = str(context.get("zalo_id") or "").strip() or None
    channel_fb = str(context.get("fb_id") or "").strip() or None
    channel_result = None
    if not phone and (channel_zalo or channel_fb):
        channel_result = crm_get_customer.invoke(
            {
                "phone": None,
                "name": _real_name(context.get("name")),
                "zalo_id": channel_zalo,
                "fb_id": channel_fb,
            }
        )
        if channel_result.get("error"):
            return {
                "customer_id": None,
                "customer_info": context,
                "needs_identity": True,
                "identity_status": "system_error",
                "identity_attempts": int(state.get("identity_attempts") or 0),
                "missing_identity_fields": ["phone"],
                "pending_need": state.get("pending_need"),
            }
        if (
            channel_result.get("found")
            and channel_result.get("customer_id")
            and not channel_result.get("ambiguous")
            and not channel_result.get("identity_conflict")
        ):
            if channel_zalo:
                context["zalo_id"] = channel_zalo
            if channel_fb:
                context["fb_id"] = channel_fb
            matched_phone = _normalize_phone(channel_result.get("phone"))
            matched_name = _real_name(channel_result.get("name"))
            if matched_name:
                context["name"] = matched_name
            if matched_phone and _is_valid_phone(matched_phone):
                phone = matched_phone
                context["phone"] = matched_phone
                _recognize_brief_phone(matched_phone)
            else:
                customer_id = channel_result["customer_id"]
                session_id = state.get("session_id")
                if customer_id and session_id:
                    get_postgres_memory_store().update_session_customer_id(
                        session_id, customer_id
                    )
                customer_info = {**context, **channel_result, "customer_id": customer_id}
                _copy_stored_channel_ids(customer_info, channel_result)
                return {
                    "customer_id": customer_id,
                    "customer_info": customer_info,
                    "needs_identity": False,
                    "identity_status": "resolved",
                    "identity_attempts": 0,
                    "missing_identity_fields": [],
                    "pending_need": state.get("pending_need"),
                }

    if not phone:
        pending_need = state.get("pending_need")
        if not pending_need:
            pending_need = _clean_whitespace(raw_text or text)[:500] or None
        return {
            "customer_id": None,
            "customer_info": context,
            "needs_identity": True,
            "identity_status": "needs_input",
            "identity_attempts": int(state.get("identity_attempts") or 0),
            "missing_identity_fields": ["phone"] if _real_name(context.get("name")) else ["phone", "name"],
            "pending_need": pending_need,
        }

    normalized_phone = _normalize_phone(phone)
    if not _is_valid_phone(normalized_phone):
        return {
            "customer_id": None,
            "customer_info": {**context, "phone": phone},
            "needs_identity": True,
            "identity_status": "invalid_input",
            "identity_attempts": int(state.get("identity_attempts") or 0),
            "missing_identity_fields": ["phone"],
            "pending_need": state.get("pending_need"),
        }
    context["phone"] = normalized_phone

    known = known_customer_for_phone(normalized_phone)
    stated_name = _extract_name(raw_text or text, strong_only=not asked_identity)
    known_name = _real_name((known or {}).get("customer_name"))
    same_person = not stated_name or not known_name or stated_name.casefold() == known_name.casefold()
    if known and known.get("customer_id") and same_person and not identity_changed and not conflict_pending:
        if known_name:
            context["name"] = known_name
        if known.get("honorific"):
            context["honorific"] = known["honorific"]
        _recognize_brief_phone(context.get("phone"))
        return {
            "customer_id": known["customer_id"],
            "customer_info": context,
            "needs_identity": False,
            "identity_status": "resolved",
            "identity_attempts": 0,
            "missing_identity_fields": [],
            "pending_need": state.get("pending_need"),
            "current_call_context": state.get("current_call_context") or {},
        }

    lookup_args = {
        "phone": normalized_phone,
        "name": _real_name(context.get("name")),
        "zalo_id": None,
        "fb_id": None,
    }
    call_context = dict(state.get("current_call_context") or {})
    cached = call_context.get("_identity_lookup") or {}
    if channel_result and channel_result.get("found") and not channel_result.get("ambiguous") and not channel_result.get("identity_conflict"):
        result = channel_result
    elif cached.get("args") == lookup_args and cached.get("result") and not cached["result"].get("error"):
        result = cached["result"]
    else:
        result = crm_get_customer.invoke(lookup_args)
    call_context["_identity_lookup"] = {"args": lookup_args, "result": result}
    # All identity branches retain this session-local lookup; never reuse across sessions.

    # System error (not not_found) — distinguish clearly. request_identity_node
    # increments identity_attempts, so repeated system errors still exhaust the
    # attempt budget and fall through to guest mode instead of looping.
    if result.get("error"):
        current_missing = list(state.get("missing_identity_fields") or ["phone"])
        if not current_missing:
            current_missing = ["phone"]
        return {
            "customer_id": None,
            "customer_info": {**context, "phone": normalized_phone},
            "needs_identity": True,
            "identity_status": "system_error",
            "identity_attempts": int(state.get("identity_attempts") or 0),
            "missing_identity_fields": current_missing,
            "pending_need": state.get("pending_need"),
            "current_call_context": call_context,
        }

    if result.get("ambiguous") or result.get("identity_conflict"):
        identity_status = (
            "identity_conflict"
            if result.get("identity_conflict")
            else "ambiguous"
        )

        return {
            "customer_id": None,
            "customer_info": {
                **context,
                "phone": normalized_phone,
            },
            "needs_identity": True,
            "identity_status": identity_status,
            "identity_attempts": (
                int(state.get("identity_attempts") or 0)
            ),
            "missing_identity_fields": ["name"],
            "pending_need": state.get("pending_need"),
            "current_call_context": call_context,
        }

    crm_customer_id = result["customer_id"] if result.get("found") else None

    if not crm_customer_id:
        has_provided_name = _real_name(context.get("name")) is not None
        if not has_provided_name:
            return {
                "customer_id": None,
                "customer_info": {**context, "phone": normalized_phone},
                "needs_identity": True,
                "identity_status": "not_found",
                "identity_attempts": int(state.get("identity_attempts") or 0),
                "missing_identity_fields": ["name"],
                "pending_need": state.get("pending_need"),
                "current_call_context": call_context,
            }

        channel = context.get("channel") or "web_chat"
        reg_result = crm_create_customer_if_absent(
            phone=normalized_phone,
            name=context["name"],
            honorific=context.get("honorific"),
            source=f"application_chat_{channel}",
            zalo_id=context.get("zalo_id"),
            fb_id=context.get("fb_id"),
        )

        outcome = reg_result.get("outcome")
        if outcome in {"created", "reused"}:
            customer_id = reg_result["customer_id"]
            session_id = state.get("session_id")
            if customer_id and session_id:
                try:
                    get_postgres_memory_store().update_session_customer_id(
                        session_id, customer_id
                    )
                except Exception as link_err:
                    logger.error(
                        "Failed to associate session %s with registered customer %s: %s",
                        session_id, customer_id, link_err, exc_info=True
                    )
                    # Surface linking failure accurately while preserving registered identity
                    return {
                        "customer_id": customer_id,
                        "customer_info": {
                            **context,
                            "customer_id": customer_id,
                            "phone": normalized_phone,
                            "name": reg_result.get("name") or context["name"],
                            "honorific": reg_result.get("honorific") or context.get("honorific"),
                        },
                        "needs_identity": True,
                        "identity_status": "system_error",
                        "identity_attempts": int(state.get("identity_attempts") or 0),
                        "missing_identity_fields": [],
                        "pending_need": state.get("pending_need"),
                    }

            updated_context = {
                **context,
                "customer_id": customer_id,
                "phone": normalized_phone,
                "name": reg_result.get("name") or context["name"],
                "honorific": reg_result.get("honorific") or context.get("honorific"),
            }

            pending_need = state.get("pending_need")
            latest_text = _clean_whitespace(raw_text or text)
            if latest_text and pending_need and latest_text not in pending_need:
                stripped = re.sub(r"\b0\d{9}\b", "", latest_text).strip(" ,.;:-")
                if stripped and stripped not in pending_need:
                    pending_need = f"{pending_need} | {stripped[:500]}"[:1000]
            elif latest_text and not pending_need:
                pending_need = latest_text[:500]

            return {
                "customer_id": customer_id,
                "customer_info": updated_context,
                "needs_identity": False,
                "identity_status": "resolved",
                "identity_attempts": 0,
                "missing_identity_fields": [],
                "pending_need": pending_need,
            }
        elif outcome == "ambiguous":
            return {
                "customer_id": None,
                "customer_info": {**context, "phone": normalized_phone},
                "needs_identity": True,
                "identity_status": "ambiguous",
                "identity_attempts": int(state.get("identity_attempts") or 0),
                "missing_identity_fields": ["name"],
                "pending_need": state.get("pending_need"),
            }
        else:
            status = "system_error" if outcome == "system_error" else "invalid_input"
            return {
                "customer_id": None,
                "customer_info": {**context, "phone": normalized_phone},
                "needs_identity": True,
                "identity_status": status,
                "identity_attempts": int(state.get("identity_attempts") or 0),
                "missing_identity_fields": ["phone", "name"] if status == "invalid_input" else [],
                "pending_need": state.get("pending_need"),
            }


    customer_id = crm_customer_id
    session_id = state.get("session_id")
    if customer_id and session_id:
        get_postgres_memory_store().update_session_customer_id(
            session_id, customer_id
        )

    _link_signed_in_channel(customer_id, context, result)
    customer_info = {**context, **result}
    customer_info["phone"] = normalized_phone
    _copy_stored_channel_ids(customer_info, result)
    crm_name = _real_name(result.get("name"))
    if crm_name:
        customer_info["name"] = crm_name
    elif context.get("name"):
        customer_info["name"] = context.get("name")

    has_name = _real_name(customer_info.get("name")) is not None
    missing_fields = []
    if not has_name:
        missing_fields.append("name")
    needs_identity = bool(missing_fields)

    pending_need = state.get("pending_need")
    latest_text = _clean_whitespace(raw_text or text)
    if latest_text and pending_need and latest_text not in pending_need:
        stripped = re.sub(r"\b0\d{9}\b", "", latest_text).strip(" ,.;:-")
        if stripped and stripped not in pending_need:
            pending_need = f"{pending_need} | {stripped[:500]}"[:1000]
    elif latest_text and not pending_need:
        pending_need = latest_text[:500]

    return {
        "customer_id": customer_id,
        "customer_info": customer_info,
        "needs_identity": needs_identity,
        "identity_status": "resolved" if not needs_identity else "needs_input",
        "identity_attempts": 0 if not needs_identity else int(state.get("identity_attempts") or 0),
        "missing_identity_fields": missing_fields,
        "pending_need": pending_need,
        "current_call_context": call_context,
    }
def request_identity_node(state: AgentState) -> Dict[str, Any]:
    """Pause the turn and ask for the missing name/phone slots.

    The graph routes to ``persist_turn`` right after this node, so the
    customer reply arrives as a new turn and ``resolve_identity`` runs again
    with the provided contact info before ``build_call_brief``.
    """

    attempts = int(state.get("identity_attempts") or 0) + 1
    customer_info = dict(state.get("customer_info") or {})
    missing = list(state.get("missing_identity_fields") or [])
    if not missing:
        has_phone = bool(
            re.fullmatch(r"0\d{9}", str(customer_info.get("phone") or ""))
        )
        has_name = _real_name(customer_info.get("name")) is not None
        if not has_phone:
            missing.append("phone")
        if not has_name:
            missing.append("name")
    identity_status = state.get("identity_status")
    if identity_status in {"ambiguous", "identity_conflict"}:
        question = (
            "Dạ em chưa xác định được chính xác hồ sơ theo số điện thoại "
            "này ạ. Mình xác nhận giúp em họ tên đầy đủ đã đăng ký với shop "
            "để em tra cứu đúng thông tin nhé ạ?"
        )
        if attempts > 1:
            question = "Em vẫn chưa đủ thông tin để phân biệt hồ sơ. Mình cho em họ tên đã đăng ký, hoặc em chuyển nhân viên hỗ trợ xác minh nhé ạ?"
    elif missing == ["name"]:
        question = (
            "Dạ em đã lưu số điện thoại rồi ạ, mình cho em xin thêm họ tên "
            "để em hỗ trợ chính xác hơn nhé ạ? Mình không cần gửi lại số đâu ạ."
        )
    elif missing == ["phone"]:
        question = (
            "Dạ em đã lưu họ tên rồi ạ, mình cho em xin thêm số điện thoại "
            "để em tra thông tin chính xác hơn nhé ạ?"
        )
    else:
        question = _IDENTITY_QUESTION

    if attempts > 1 and (state.get("current_call_context") or {}).get("slots", {}).get("budget_vnd"):
        question = "Em đã ghi nhận nhu cầu và ngân sách của mình. Để tra đúng hồ sơ, mình bổ sung giúp em họ tên đã đăng ký nhé ạ?"


    # Say what is wrong instead of repeating the same request for a number already sent.
    if ("phone" in (missing or ["phone"]) and identity_status not in {"ambiguous", "identity_conflict"}
            and _mistyped_phone(_get_last_message_text(state))):
        question = _WRONG_PHONE_QUESTION

    pending_need = state.get("pending_need") or _clean_whitespace(
        customer_info.get("_input_text", "") or ""
    )
    if pending_need:
        pending_need = pending_need[:500]

    return {
        "messages": [AIMessage(content=question)],
        "reply_source": "identity",
        "customer_info": customer_info,
        "needs_identity": True,
        "identity_attempts": attempts,
        "missing_identity_fields": missing or ["phone", "name"],
        "pending_need": pending_need,
    }


def _get_last_session(sessions: List[Dict[str, Any]],) -> Optional[LastSession]:
    if not sessions:
        return None

    latest = max(
        sessions,
        key=lambda item: str(item.get("date") or ""),
    )

    outcome = str(latest.get("outcome") or "khac")
    if outcome not in set(CallBriefOutcome.__args__):
        outcome = "khac"
    return LastSession(
        session_id=str(latest.get("session_id", "")),
        date=str(latest.get("date", "")),
        channel=str(latest.get("channel") or "other"),
        summary=str(latest.get("summary") or ""),
        outcome=outcome
    )

def _build_must_not_ask(
    profile_facts: Dict[str, Any],
    products_advised: List[Dict[str, Any]],
    customer_info: Optional[Dict[str, Any]] = None,
) -> List[str]:
    slots = [key for key, value in profile_facts.items() if value is not None]

    if products_advised:
        slots.append("product_advised")

    # Do not re-ask for contact slots already collected during identity flow.
    info = customer_info or {}
    if re.fullmatch(r"0\d{9}", str(info.get("phone") or "")):
        slots.append("phone")
    if _real_name(info.get("name")) is not None:
        slots.append("name")

    return sorted(set(slots))


def _mask_phone(phone: Optional[str]) -> str:
    digits = str(phone or "")
    if not re.fullmatch(r"0\d{9}", digits):
        return "none"
    return f"{digits[:3]}***{digits[-4:]}"


def _summarize_current_tools(messages: List[Any]) -> List[Dict[str, Any]]:
    """Compact tool summary for the current turn only (no raw JSON dumps)."""
    from langchain_core.messages import ToolMessage as _ToolMessage

    summary: List[Dict[str, Any]] = []
    for message in messages or []:
        if not isinstance(message, _ToolMessage):
            continue
        try:
            payload = json.loads(message.content) if isinstance(message.content, str) else {}
        except (ValueError, TypeError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {"value": str(payload)[:300]}
        item: Dict[str, Any] = {"tool": message.name, "tool_call_id": message.tool_call_id}
        for key in ("sku", "final_price_vnd", "in_stock", "status", "ticket_id", "callback_id"):
            if payload.get(key) is not None:
                item[key] = payload[key]
        if isinstance(payload.get("items"), list) and payload["items"]:
            first = payload["items"][0] if isinstance(payload["items"][0], dict) else {}
            item["top_item"] = {k: first.get(k) for k in ("sku", "name") if first.get(k)}
            item["n_items"] = len(payload["items"])
        summary.append(item)
    return summary[-8:]


def _build_suggested_opening(
    customer_name: Optional[str],
    honorific: Optional[str],
    last_session: Optional[LastSession],
    products_advised: List[Dict[str, Any]],
    open_blockers: List[str],
    profile_facts: Optional[Dict[str, Any]] = None,
) -> str:
    title = honorific or "mình"
    greeting = f"Dạ chào {title} {customer_name} ạ." if customer_name else f"Dạ chào {title} ạ."
    if not last_session:
        return f"{greeting} Em hỗ trợ mình vấn đề gì hôm nay ạ?"

    facts = profile_facts or {}
    details = []
    if len(products_advised) == 1 and products_advised[0].get("name"):
        details.append(str(products_advised[0]["name"]))
    area = facts.get("room_area_m2")
    budget = facts.get("budget_vnd")
    if isinstance(area, (int, float)) and not isinstance(area, bool):
        details.append(f"phòng khoảng {area:g} mét vuông")
    if isinstance(budget, (int, float)) and not isinstance(budget, bool):
        details.append("ngân sách khoảng " + f"{int(budget):,}".replace(",", ".") + " đồng")
    blocker = open_blockers[0] if open_blockers else ""
    if not details and not blocker:
        return f"{greeting} Em tiếp tục hỗ trợ mình từ lần trao đổi trước nhé ạ?"
    body = "Lần trước mình đang tìm hiểu " + ", ".join(details) if details else "Lần trước"
    if blocker:
        body += (", và " if details else " ") + blocker
    return f"{greeting} {body} ạ."


_SNAPSHOT_SKIP = {
    "latency_ms",
    "current_need",
    "current_session_history",
    "tool_summary",
    "generated_at",
    "call_brief_revision",
    "call_brief_updated_at",
    "cross_channel_checked_on",
}
_brief_snapshots: Dict[str, Dict[str, Any]] = {}
_phone_customers: Dict[str, str] = {}
_FRESHNESS_WARNING = (
    "Historical prices, stock, promotions, and policies must be "
    "re-verified before advising."
)


def snapshot_from_brief(brief: Dict[str, Any] | None) -> Dict[str, Any] | None:
    """Keep the prior-session brief without this call's clock or transcript."""
    if not isinstance(brief, dict) or not brief.get("customer_id"):
        return None
    return {key: value for key, value in brief.items() if key not in _SNAPSHOT_SKIP}


def remember_call_brief_snapshot(customer_id: str | None, brief: Dict[str, Any] | None) -> None:
    """Remember the brief written at the end of a call. Baseline runs do not."""
    from vectoriis.eval.context import cross_session_memory_enabled
    snapshot = snapshot_from_brief(brief)
    if not customer_id or snapshot is None or not cross_session_memory_enabled():
        return
    from copy import deepcopy
    _brief_snapshots[str(customer_id)] = deepcopy(snapshot)
    phone = _normalize_phone(str(snapshot.get("customer_phone") or ""))
    if phone:
        _phone_customers[phone] = str(customer_id)


def known_customer_for_phone(phone: str | None) -> Dict[str, Any] | None:
    """The customer already resolved for this phone. Baseline runs do not reuse it."""
    from vectoriis.eval.context import cross_session_memory_enabled
    if not phone or not cross_session_memory_enabled():
        return None
    return take_call_brief_snapshot(_phone_customers.get(_normalize_phone(phone)))


def _snapshot_has_prior_facts(snapshot: Dict[str, Any]) -> bool:
    """An empty advisory snapshot must not hide the saved episode."""
    if snapshot.get("products_advised") or snapshot.get("open_blockers"):
        return True
    profile = snapshot.get("profile_facts") or {}
    return any(profile.get(key) not in (None, "", []) for key in (
        "product_advised", "price_quoted_vnd", "room_area_m2", "blocker", "promo_code",
    ))


def _apply_episode_quote_columns(episode: Dict[str, Any]) -> None:
    """Copy the episode row's sku, price, and promo onto the products array."""
    sku = episode.get("product_advised")
    if not isinstance(sku, str) or not sku:
        return
    products = episode.get("products_advised")
    if not isinstance(products, list):
        products = []
        episode["products_advised"] = products
    match = next((item for item in products if isinstance(item, dict) and item.get("sku") == sku), None)
    if match is None:
        match = {"sku": sku}
        products.append(match)
    price = episode.get("price_quoted_vnd")
    if price is not None and match.get("price_quoted_vnd") is None:
        match["price_quoted_vnd"] = price
    promo = episode.get("promo_code")
    if isinstance(promo, str) and promo and not match.get("promo_code"):
        match["promo_code"] = promo


def _promo_codes(product: Dict[str, Any]) -> List[str]:
    codes = []
    code = product.get("promo_code")
    if isinstance(code, str) and code:
        codes.append(code)
    for promo in product.get("applied_promos") or []:
        if isinstance(promo, str) and promo:
            codes.append(promo)
        elif isinstance(promo, dict):
            nested = promo.get("code") or promo.get("promo_code")
            if isinstance(nested, str) and nested:
                codes.append(nested)
    return codes


def _carryover_facts(products: List[Dict[str, Any]], blockers: List[Any], profile: Dict[str, Any] | None) -> Dict[str, Any]:
    """Names the scorer counts, taken from the saved episode and profile."""
    from vectoriis.modules.customers.profile_keys import DURABLE_PROFILE_KEYS
    facts: Dict[str, Any] = {}
    for key in DURABLE_PROFILE_KEYS:
        if isinstance(profile, dict) and profile.get(key) not in (None, "", []):
            facts[key] = profile[key]
    skus: List[Any] = []
    prices: List[Any] = []
    promos: List[str] = []
    for product in products or []:
        if not isinstance(product, dict):
            continue
        for value in (product.get("sku"), product.get("name")):
            if value and value not in skus:
                skus.append(value)
        if product.get("price_quoted_vnd") is not None:
            prices.append(product["price_quoted_vnd"])
        if product.get("variant_sku") and "variant_sku" not in facts:
            facts["variant_sku"] = product["variant_sku"]
        for code in _promo_codes(product):
            if code not in promos:
                promos.append(code)
    if skus:
        facts["product_advised"] = skus
    if prices:
        facts["price_quoted_vnd"] = prices
    if promos:
        facts["promo_code"] = promos
    text_blockers = [item for item in blockers or [] if isinstance(item, str) and item.strip()]
    if text_blockers:
        facts["blocker"] = text_blockers
    return facts


def take_call_brief_snapshot(customer_id: str | None) -> Dict[str, Any] | None:
    from vectoriis.eval.context import cross_session_memory_enabled
    if not customer_id or not cross_session_memory_enabled():
        return None
    item = _brief_snapshots.get(str(customer_id))
    if not item:
        return None
    from copy import deepcopy
    return deepcopy(item)


def _advised_skus(products: List[Dict[str, Any]]) -> List[str]:
    skus = []
    for item in products or []:
        sku = item.get("sku") if isinstance(item, dict) else None
        if isinstance(sku, str) and sku and sku not in skus:
            skus.append(sku)
    return skus


def _verification_result(result: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(result, dict) or result.get("error"):
        return None
    if result.get("status") in {"blocked", "unavailable", "system_error", "error"}:
        return None
    return result


def _verify_advised_products(products: List[Dict[str, Any]], on: Optional[str], phone: Optional[str]) -> Dict[str, Any]:
    """Check live stock and price for products already advised. A failed tool is omitted."""
    from vectoriis.modules.commerce.repository import inventory_check, pricing_get_quote
    verified: Dict[str, Any] = {}
    for sku in _advised_skus(products):
        entry = {}
        try:
            stock = _verification_result(inventory_check.invoke({"sku": sku, "on": on}))
        except Exception:
            logger.warning("call brief inventory check failed for %s", sku, exc_info=True)
            stock = None
        if stock:
            entry["inventory.check"] = stock
        try:
            quote = _verification_result(pricing_get_quote.invoke({
                "sku": sku, "on": on, "qty": 1, "customer_phone": phone,
            }))
        except Exception:
            logger.warning("call brief quote check failed for %s", sku, exc_info=True)
            quote = None
        if quote:
            entry["pricing.get_quote"] = quote
        if entry:
            verified[sku] = entry
    return verified


def _other_open_channels(customer_id: Optional[str], session_id: Optional[str], channel: Optional[str]) -> Optional[List[str]]:
    """Other channels with an unfinished session. None means the lookup did not run."""
    if not customer_id:
        return None
    try:
        from sqlalchemy import text
        store = get_postgres_memory_store()
        with store.engine.connect() as connection:
            rows = connection.execute(text(
                "SELECT channel FROM conversation_sessions "
                "WHERE customer_id = :customer_id AND session_id <> :session_id AND ended_at IS NULL"
            ), {"customer_id": customer_id, "session_id": session_id or ""}).mappings().all()
    except Exception:
        logger.warning("call brief cross-channel check failed for %s", customer_id, exc_info=True)
        return None
    return sorted({
        str(row["channel"]) for row in rows
        if row.get("channel") and str(row["channel"]) != (channel or "")
    })


def _apply_freshness(brief: Dict[str, Any], state: AgentState, customer_info: Dict[str, Any], session_id: Optional[str]) -> None:
    """Record live stock, price, and other open channels. A missed check leaves its field empty."""
    on = (state.get("current_call_context") or {}).get("call_date") or customer_info.get("call_date")
    products = brief.get("products_advised") or []
    brief["current_verifications"] = _verify_advised_products(products, on, customer_info.get("phone"))
    channels = _other_open_channels(brief.get("customer_id") or state.get("customer_id"), session_id, customer_info.get("channel"))
    if channels is None:
        brief["cross_channel_checked_on"] = None
        return
    brief["cross_channel_checked_on"] = datetime.now(timezone.utc).isoformat()
    sources = dict(brief.get("memory_sources") or {})
    sources["other_open_channels"] = channels
    brief["memory_sources"] = sources
    if channels:
        warnings = [item for item in (brief.get("stale_warnings") or []) if isinstance(item, str)]
        note = "Open session on " + ", ".join(channels) + "."
        if note not in warnings:
            warnings.append(note)
        brief["stale_warnings"] = warnings


def _assemble_precomputed_brief(
    state: AgentState,
    snapshot: Dict[str, Any],
    customer_info: Dict[str, Any],
    started_at: float,
    session_id: str | None,
    customer_id: str,
    current_session_history: List[str],
) -> Dict[str, Any]:
    """Serve the previous call's brief and mark prices, stock, and promos stale."""
    from copy import deepcopy
    brief = deepcopy(snapshot)
    carried = _carryover_facts(brief.get("products_advised") or [], brief.get("open_blockers") or [], brief.get("profile_facts") or {})
    profile = dict(brief.get("profile_facts") or {})
    for key, value in carried.items():
        profile.setdefault(key, value)
    brief["profile_facts"] = profile
    brief["must_not_ask"] = sorted(set(brief.get("must_not_ask") or []) | set(carried))
    brief["session_id"] = session_id
    brief["customer_id"] = customer_id
    brief["current_need"] = customer_info.get("_input_text") or _get_last_message_text(state)
    brief["current_session_history"] = current_session_history
    brief["tool_summary"] = []
    warnings = [item for item in (brief.get("stale_warnings") or []) if isinstance(item, str)]
    if _FRESHNESS_WARNING not in warnings:
        warnings.append(_FRESHNESS_WARNING)
    brief["stale_warnings"] = warnings
    _apply_freshness(brief, state, customer_info, session_id)
    parts = [item for item in (brief.get("precomputed_parts") or []) if isinstance(item, str)]
    for name in ("call_brief_snapshot", "last_session.summary", "products_advised", "open_blockers"):
        if name not in parts:
            parts.append(name)
    brief["precomputed_parts"] = parts
    brief["generated_at"] = datetime.now(timezone.utc).isoformat()
    brief["latency_ms"] = max(0, int((time.perf_counter() - started_at) * 1000))
    _validate_call_brief_schema(brief)
    update = refresh_call_brief_node({**state, "call_brief": brief})
    historical = {
        "profile_facts": brief.get("profile_facts") or {},
        "products_advised": brief.get("products_advised") or [],
        "last_session": brief.get("last_session"),
        "open_blockers": brief.get("open_blockers") or [],
        "memory_sources": brief.get("memory_sources") or ["precomputed_call_brief"],
    }
    return {
        **update,
        "customer_info": customer_info,
        "historical_call_brief": state.get("historical_call_brief") or historical,
        "call_brief_latency_ms": brief["latency_ms"],
        "facts_available_for_trace": {
            **(state.get("facts_available_for_trace") or {}),
            **_carryover_facts(brief.get("products_advised") or [], brief.get("open_blockers") or [], brief.get("profile_facts") or {}),
        },
    }


def _recognize_brief_phone(phone: Optional[str]) -> None:
    """Ghi mốc nhận diện một lần trong request hiện tại."""
    from vectoriis.agent.runtime import current_turn
    from vectoriis.agent.timing import current_timing
    runtime = current_turn.get()
    if runtime:
        runtime.recognize_phone(phone)
    collector = current_timing.get()
    if collector and isinstance(phone, str) and _is_valid_phone(_normalize_phone(phone)):
        collector.mark("phone_recognized")


def close_previous_sessions(customer_id: str | None, session_id: str | None) -> list[str]:
    """Finalize this customer's other open sessions before the brief is built.

    A customer who switches channel (Zalo, then a phone call) leaves the first session open until
    the idle sweeper closes it, and its episode and facts are written only then: the new brief
    would not know the earlier conversation. Finalizing reads stored events only (no model call).
    A session with a turn in flight is left to the sweeper."""
    if not customer_id:
        return []
    from sqlalchemy import text as sql
    from vectoriis.api.routers.graph_runner import finalize_session, forget_live_session
    from vectoriis.modules.conversations.session_idle import _session_busy
    store = get_postgres_memory_store()
    with store.engine.connect() as connection:
        rows = connection.execute(sql(
            "SELECT session_id FROM conversation_sessions WHERE customer_id = :cid AND session_id <> :sid "
            "AND (status IS NULL OR status <> 'ended')"), {"cid": customer_id, "sid": session_id or ""}).scalars().all()
    closed = []
    for previous in rows:
        if _session_busy(previous) or not store.session_has_customer_turns(previous):
            continue
        try:
            finalize_session(session_id=previous, customer_id=customer_id)
            forget_live_session(previous)
            closed.append(previous)
        except Exception:
            logger.warning("could not finalize previous session %s", previous, exc_info=True)
    if closed:
        logger.info("[SESSION] closed previous open sessions %s before the call brief", closed)
    return closed


def build_call_brief_node(state: AgentState) -> Dict[str, Any]:
    """Chốt latency sau freshness, validate và persistence bắt buộc của brief."""
    from vectoriis.agent.runtime import current_turn
    from vectoriis.agent.timing import current_timing, timing_span
    runtime, collector = current_turn.get(), current_timing.get()
    info = dict(state.get("customer_info") or {})
    info.pop("_call_brief_started_perf", None)
    _recognize_brief_phone(info.get("phone"))
    started_ns = (runtime.brief_started_ns if runtime else None)
    if started_ns is None and collector:
        started_ns = collector.marks.get("phone_recognized")
    if started_ns is None:
        started_ns = time.perf_counter_ns()
    refresh = (state.get("call_brief") or {}).get("session_id") == state.get("session_id")
    if not refresh and state.get("customer_id"):
        with timing_span("close_previous_sessions"):
            try:
                close_previous_sessions(state.get("customer_id"), state.get("session_id"))
            except Exception:
                # The brief still works from what is already stored; the idle sweeper closes them later.
                logger.warning("closing previous sessions failed", exc_info=True)
    with timing_span("call_brief_refresh" if refresh else "call_brief_load"):
        result = _build_call_brief_node({**state, "customer_info": info})
        brief = result.get("call_brief")
        unresolved = result.get("needs_identity", state.get("needs_identity", False))
        if unresolved:
            result["call_brief"] = None
            result["call_brief_latency_ms"] = None
            return result
        if brief:
            _validate_call_brief_schema(brief)
            latency_ms = max(0, (time.perf_counter_ns() - started_ns) // 1_000_000)
            brief["latency_ms"] = latency_ms
            result["call_brief_latency_ms"] = latency_ms
            if runtime:
                runtime.brief_ready_ns = time.perf_counter_ns()
            if collector:
                collector.mark("brief_refreshed" if refresh else "brief_ready")
        return result


def _build_call_brief_node(state: AgentState) -> Dict[str, Any]:
    """Build the structured CallBrief for the planner.

    Inputs: ``customer_id``/``customer_info`` (identity), Postgres session
    events + recent episodes + profile facts (memory), and the current turn
    text (need/constraints). Output is stored at ``state["call_brief"]`` as a
    compact dict — never a raw copy of ``state["messages"]``.
    """

    started_at = time.perf_counter()

    customer_info = state.get("customer_info") or {}

    started_at = time.perf_counter()

    customer_id = state.get("customer_id")
    session_id = state.get("session_id")

    sessions = customer_info.get("sessions", [])
    orders = customer_info.get("orders", [])

    memory_errors = []
    working_store = None
    working_store_error = None
    try:
        working_store = get_postgres_memory_store()
    except Exception as error:
        working_store_error = error
        logger.warning(
            "Call Brief memory-store initialization failed: %s",
            type(error).__name__,
            exc_info=True,
        )
        if session_id:
            memory_errors.append("working_events")
        if customer_id:
            memory_errors.append("episodic_memory")

    try:
        from vectoriis.agent.runtime import current_turn
        request_runtime = current_turn.get()
        session_events = (
            request_runtime.session_events if request_runtime and request_runtime.session_events is not None else
            working_store.get_session_events(
                session_id, customer_id=customer_id, limit=20
            )
            if session_id and working_store
            else []
        )
    except Exception as error:
        logger.warning(
            "Call Brief working-memory read failed for session %s: %s",
            session_id,
            type(error).__name__,
            exc_info=True,
        )
        session_events = []
        memory_errors.append("working_events")
    open_session_events = [
        event
        for event in session_events
        if not event.get("payload", {}).get("status", {}).get("session_ended")
    ]
    current_session_history = []
    for event in open_session_events:
        for message in event.get("payload", {}).get("messages", []):
            if not isinstance(message, dict):
                continue
            data = message.get("data", {})
            content = data.get("content", "") if isinstance(data, dict) else ""
            if isinstance(content, str) and content.strip():
                current_session_history.append(
                    f"{message.get('type', 'message')}: {content.strip()}"
                )
    current_session_history = current_session_history[-20:]
    latest_open_brief = (
        open_session_events[-1].get("payload", {}).get("call_brief", {})
        if open_session_events
        else {}
    )

    # Reuse this call's verified memory snapshot. Freshness tools still validate
    # evidence on use; prior-session memory is loaded once at identity resolution.
    if not latest_open_brief and (state.get("call_brief") or {}).get("session_id") == session_id:
        latest_open_brief = state.get("call_brief") or {}
    if (latest_open_brief.get("session_id") == session_id and latest_open_brief.get("customer_id") == customer_id
            and customer_id and not state.get("needs_identity") and latest_open_brief.get("memory_status") not in {"partial", "error"}):
        return {"call_brief": latest_open_brief, "customer_info": customer_info,
                "call_brief_latency_ms": latest_open_brief.get("latency_ms"),
                "facts_available_for_trace": state.get("facts_available_for_trace") or {},
                "historical_call_brief": state.get("historical_call_brief")}

    memory_pool = None
    profile_future = episode_future = None
    if request_runtime and customer_id and working_store:
        from concurrent.futures import ThreadPoolExecutor
        from contextvars import copy_context
        memory_pool = ThreadPoolExecutor(max_workers=2)
        profile_future = memory_pool.submit(copy_context().run, lambda: get_profile_store().get_profile_facts_with_provenance(customer_id))
        episode_future = memory_pool.submit(copy_context().run, working_store.get_recent_episodes, customer_id, limit=5)
    try:
        profile_store = get_profile_store()
        profile_facts_with_provenance = (
            profile_future.result() if profile_future else
            profile_store.get_profile_facts_with_provenance(customer_id)
            if customer_id
            else {}
        )
        profile_facts = {
            key: fact["value"]
            for key, fact in profile_facts_with_provenance.items()
        }
        from vectoriis.modules.memory.mem0_outbox import merge_mem0_profile
        profile_facts = merge_mem0_profile(customer_id, profile_facts)
    except Exception as error:
        logger.warning(
            "Call Brief profile-memory read failed for customer %s: %s",
            customer_id,
            type(error).__name__,
            exc_info=True,
        )
        profile_facts_with_provenance = {}
        profile_facts = {}
        if customer_id:
            memory_errors.append("profile_facts")
    try:
        episodes = (
            episode_future.result() if episode_future else
            working_store.get_recent_episodes(customer_id, limit=5)
            if customer_id and working_store
            else []
        )
    except Exception as error:
        logger.warning(
            "Call Brief episodic-memory read failed for customer %s: %s",
            customer_id,
            type(error).__name__,
            exc_info=True,
        )
        episodes = []
        if customer_id:
            memory_errors.append("episodic_memory")

    if memory_pool:
        memory_pool.shutdown(wait=True)

    for episode in episodes:
        _apply_episode_quote_columns(episode)

    def _as_text_list(value):
        if not isinstance(value, list):
            return []
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]

    episode_sessions = [
        {
            "session_id": episode["session_id"],
            "date": (
                episode["ended_at"].isoformat()
                if hasattr(episode.get("ended_at"), "isoformat")
                else str(episode.get("ended_at") or "")
            ),
            "channel": str(episode.get("channel") or "other"),
            # Shown to the customer-facing panel as is. The planner already treats the brief history
            # as past evidence and re-checks current price and stock.
            "summary": str(episode.get("summary") or ""),
            "outcome": episode.get("outcome", "khac"),
        }
        for episode in episodes
        if episode.get("session_id")
    ]
    sessions = list({item.get("session_id"): item for item in [*sessions, *episode_sessions]
                     if item.get("session_id") and item.get("session_id") != session_id}.values())

    def _historical_product_summaries(items, include_price=False):
        keys = ("sku", "name", "price_quoted_vnd", "promo_code", "quoted_on") if include_price else ("sku", "name", "price_quoted_vnd", "promo_code")
        summaries = []
        for item in items if isinstance(items, list) else []:
            if not isinstance(item, dict):
                continue
            summary = {key: item[key] for key in keys if item.get(key) is not None}
            if summary:
                summaries.append(summary)
        return summaries

    products_advised = [
        product
        for episode in reversed(episodes)
        for product in _historical_product_summaries(
            episode.get("products_advised")
        )
    ]
    latest_episode = episodes[0] if episodes else {}
    open_blockers = _as_text_list(
        latest_open_brief.get("open_blockers")
        or latest_episode.get("open_blockers")
    )
    open_questions = _as_text_list(
        latest_open_brief.get("open_questions")
        or latest_episode.get("open_questions")
    )
    if latest_open_brief.get("products_advised"):
        products_advised.extend(
            _historical_product_summaries(latest_open_brief["products_advised"], include_price=False)
        )
    last_session = _get_last_session(sessions)

    stale_warnings = []
    if episodes or products_advised:
        stale_warnings.append(
            "Historical prices, stock, promotions, and policies must be "
            "re-verified before advising."
        )
    if open_blockers or open_questions:
        stale_warnings.append(
            "Previously recorded blockers and questions need confirmation "
            "before treating them as current."
        )

    must_not_ask = _build_must_not_ask(profile_facts, products_advised, customer_info)
    suggested_opening = _build_suggested_opening(
        customer_info.get("name"),
        customer_info.get("honorific"),
        last_session,
        products_advised,
        open_blockers,
        profile_facts,
    )

    next_actions = _as_text_list(latest_episode.get("next_actions"))
    if open_blockers:
        suggested_next_action = (
            f"Confirm whether this previous blocker remains: {open_blockers[0]}"
        )
    elif open_questions:
        suggested_next_action = (
            f"Confirm whether this previous question is still open: "
            f"{open_questions[0]}"
        )
    elif next_actions:
        suggested_next_action = next_actions[0]
    elif products_advised:
        suggested_next_action = "Continue the previous discussion without repeating known information."
    else:
        suggested_next_action = "Understand the customer's current need."

    latency_ms = int((time.perf_counter() - started_at) * 1000)

    # Verified name priority: profile facts > trusted CRM name > guest-parsed.
    profile_name = _real_name(profile_facts.get("name")) if isinstance(profile_facts, dict) else None
    resolved_name = (
        profile_name
        or _real_name(customer_info.get("name"))
        or _real_name(latest_open_brief.get("customer_name"))
    )
    current_context = dict(state.get("current_call_context") or {})
    current_context["slots"] = {key: dict(value) for key, value in current_context.get("slots", {}).items()}
    for key, value in profile_facts.items():
        if value is not None and key not in current_context["slots"] and key not in {"price_quoted_vnd", "promo_code", "promo_expiry", "in_stock"}:
            provenance = profile_facts_with_provenance.get(key) or {}
            current_context["slots"][key] = {"value": value, "status": "active", "source_turn_id": provenance.get("source_event_id"),
                                             "source_session_id": provenance.get("source_session_id"), "source_kind": "prior_session"}
    current_need = (_clean_whitespace(customer_info.get("_input_text", "") or "") or _get_last_message_text(state))[:500] or None
    constraints = {}
    for key, fact in current_context.get("slots", {}).items():
        if fact.get("status") == "active":
            constraints["budget_hint_vnd" if key == "budget_vnd" else key] = fact["value"]
    tool_summary = _summarize_current_tools(state.get("messages", []))

    memory_has_data = bool(profile_facts or episodes or current_session_history)
    if memory_errors:
        memory_status = "partial" if memory_has_data else "error"
    else:
        memory_status = "loaded" if memory_has_data else "empty"
    memory_sources = {
        "profile_facts": {
            key: {
                "session_id": fact.get("source_session_id"),
                "updated_at": (
                    fact["updated_at"].isoformat()
                    if hasattr(fact.get("updated_at"), "isoformat")
                    else fact.get("updated_at")
                ),
            }
            for key, fact in profile_facts_with_provenance.items()
        },
        "episodes": [episode["session_id"] for episode in episodes if episode.get("session_id")],
        "working_events": [
            event["event_id"] for event in open_session_events if event.get("event_id")
        ],
    }

    # A trace-only source map from completed prior sessions. Keep it outside
    # CallBrief's public schema and never derive labels from expected answers.
    facts_available_for_trace: Dict[str, Any] = dict(profile_facts)
    historical_products = []
    historical_prices = []
    historical_blockers = []
    historical_questions = []
    historical_orders = []
    for episode in episodes:
        for product in episode.get("products_advised") or []:
            if not isinstance(product, dict):
                continue
            historical_products.extend(
                value for value in (product.get("sku"), product.get("name")) if value
            )
            if product.get("price_quoted_vnd") is not None:
                historical_prices.append(product["price_quoted_vnd"])
            if product.get("variant_sku") and "variant_sku" not in facts_available_for_trace:
                facts_available_for_trace["variant_sku"] = product["variant_sku"]
            for code in _promo_codes(product):
                facts_available_for_trace.setdefault("promo_code", [])
                if code not in facts_available_for_trace["promo_code"]:
                    facts_available_for_trace["promo_code"].append(code)
        historical_blockers.extend(episode.get("open_blockers") or [])
        historical_questions.extend(episode.get("open_questions") or [])
        historical_orders.extend(episode.get("orders") or [])
    if historical_products:
        facts_available_for_trace["product_advised"] = historical_products
    if historical_prices:
        facts_available_for_trace["price_quoted_vnd"] = historical_prices
    if historical_blockers:
        facts_available_for_trace["blocker"] = historical_blockers
    if historical_questions:
        facts_available_for_trace["open_question"] = historical_questions
    if historical_orders:
        facts_available_for_trace["order"] = historical_orders
        ordered = [item.get("sku") for item in historical_orders if isinstance(item, dict) and isinstance(item.get("sku"), str)]
        if ordered and "variant_sku" not in facts_available_for_trace:
            facts_available_for_trace["variant_sku"] = ordered[-1]

    verifications: Dict[str, Any] = {}
    other_channels = _other_open_channels(customer_id, session_id, customer_info.get("channel"))
    if other_channels:
        note = "Open session on " + ", ".join(other_channels) + "."
        if note not in stale_warnings:
            stale_warnings.append(note)
        memory_sources["other_open_channels"] = other_channels
    inactive = {key for key, fact in current_context.get("slots", {}).items() if fact.get("status") != "active"}
    must_not_ask = sorted((set(must_not_ask) - inactive) | {key for key, fact in current_context.get("slots", {}).items() if fact.get("status") == "active"})
    effective_profile = dict(profile_facts)
    for key, fact in current_context.get("slots", {}).items():
        if fact.get("status") == "active":
            effective_profile[key] = fact["value"]
        else:
            effective_profile.pop(key, None)
    from vectoriis.modules.customers.profile_keys import DURABLE_PROFILE_KEYS
    for key in ("product_advised", "price_quoted_vnd", "promo_code", *DURABLE_PROFILE_KEYS):
        value = facts_available_for_trace.get(key)
        if value not in (None, "", []):
            effective_profile.setdefault(key, value)
    must_not_ask = sorted(set(must_not_ask) | {
        key for key in ("product_advised", "price_quoted_vnd", "promo_code", *DURABLE_PROFILE_KEYS)
        if effective_profile.get(key) not in (None, "", [])
    })
    brief = CallBrief(
        customer_id=customer_id,
        customer_phone=customer_info.get("phone") or "",
        customer_name=resolved_name,
        honorific=customer_info.get("honorific"),
        session_id=session_id,
        is_returning=bool(sessions),
        n_previous_sessions=len(sessions),
        last_session=last_session,
        recent_sessions=[
            LastSession(
                session_id=str(session["session_id"]),
                date=str(session["date"]),
                channel=str(session.get("channel") or "other"),
                summary=str(session.get("summary") or ""),
                outcome=(
                    str(session.get("outcome") or "khac")
                    if str(session.get("outcome") or "khac") in set(CallBriefOutcome.__args__)
                    else "khac"
                ),
            )
            for session in episode_sessions
        ],
        current_need=current_need,
        constraints=constraints,
        tool_summary=tool_summary,
        profile_facts=effective_profile,
        products_advised=products_advised,
        orders=orders,
        open_blockers=open_blockers,
        open_questions=open_questions,
        current_session_history=current_session_history,
        must_not_ask=must_not_ask,
        stale_warnings=stale_warnings,
        suggested_opening=suggested_opening,
        suggested_next_action=suggested_next_action,
        generated_at=datetime.now(timezone.utc).isoformat(),
        latency_ms=latency_ms,
        precomputed_parts=["last_session.summary", "products_advised", "open_blockers"] if episodes else [],
        memory_status=memory_status,
        memory_sources=memory_sources,
        current_verifications=verifications,
        cross_channel_checked_on=datetime.now(timezone.utc).isoformat() if other_channels is not None else None,
    )

    brief_dict = brief.model_dump(mode="json")
    _validate_call_brief_schema(brief_dict)
    # Include all brief assembly and current-memory reads above in the measured
    # duration. The object is complete before persistence starts.
    latency_ms = max(0, int((time.perf_counter() - started_at) * 1000))
    brief_dict["latency_ms"] = latency_ms
    _validate_call_brief_schema(brief_dict)
    if session_id:
        if working_store is None:
            raise RuntimeError(
                "Cannot persist Call Brief because memory storage is unavailable."
            ) from working_store_error
        persisted_brief = {
            key: value
            for key, value in brief_dict.items()
            if key in _get_call_brief_validator().schema.get("properties", {})
        }
        brief_dict["call_brief_revision"] = working_store.save_call_brief(
            session_id=session_id,
            customer_id=customer_id,
            call_brief=persisted_brief,
        )
        brief_dict["call_brief_updated_at"] = (datetime.now(timezone.utc).isoformat())
    _validate_call_brief_schema(brief_dict)

    if customer_id and resolved_name:
        identity_state = {
            "needs_identity": False,
            "identity_status": "resolved",
            "identity_attempts": 0,
            "missing_identity_fields": [],
        }
    elif customer_id and not resolved_name:
        identity_state = {
            "needs_identity": True,
            "identity_status": "needs_input",
            "missing_identity_fields": ["name"],
        }
    else:
        # No customer_id — propagate current needs_identity from state so
        # routing functions always see a consistent value (never stale).
        current_needs = state.get("needs_identity", False)
        current_status = state.get("identity_status") or "needs_input"
        identity_state = {
            "needs_identity": current_needs,
            "identity_status": current_status,
        }
    logger.debug(
        "call_brief built fields=%s has_name=%s has_phone=%s need_len=%s "
        "tools=%s latency_ms=%s phone=%s",
        sorted(brief_dict.keys()),
        bool(brief_dict.get("customer_name")),
        bool(brief_dict.get("customer_phone")),
        len(brief_dict.get("current_need") or ""),
        [item.get("tool") for item in brief_dict.get("tool_summary") or []],
        latency_ms,
        _mask_phone(brief_dict.get("customer_phone")),
    )

    return {
        "call_brief": brief_dict,
        "current_call_context": current_context,
        "historical_call_brief": state.get("historical_call_brief") or {
            "profile_facts": profile_facts, "products_advised": [product for episode in episodes for product in _historical_product_summaries(episode.get("products_advised"), include_price=True)],
            "last_session": last_session.model_dump() if last_session else None, "open_blockers": _as_text_list(latest_episode.get("open_blockers")),
            "memory_sources": memory_sources},
        "call_brief_latency_ms": latency_ms,
        "facts_available_for_trace": facts_available_for_trace,
        **identity_state,
    }


def refresh_call_brief_node(state: AgentState) -> Dict[str, Any]:
    """Update the current view from this turn; do not reread profile/episodes."""
    brief = dict(state.get("call_brief") or {})
    if not brief:
        return {}
    context = dict(state.get("current_call_context") or {})
    slots = context.get("slots", {})
    brief["constraints"] = {**brief.get("constraints", {})}
    for key, fact in slots.items():
        target = "budget_hint_vnd" if key == "budget_vnd" else key
        if fact.get("status") == "active":
            brief["constraints"][target] = fact["value"]
        else:
            brief["constraints"].pop(target, None)
    brief["must_not_ask"] = sorted((set(brief.get("must_not_ask") or []) - {key for key, fact in slots.items() if fact.get("status") != "active"}) | {key for key, fact in slots.items() if fact.get("status") == "active"})
    if "blocker" in slots:
        brief["open_blockers"] = [slots["blocker"]["value"]] if slots["blocker"].get("value") else []
    brief["profile_facts"] = dict(brief.get("profile_facts") or {})
    for key, fact in slots.items():
        if fact.get("status") == "active":
            brief["profile_facts"][key] = fact["value"]
        else:
            brief["profile_facts"].pop(key, None)
    if context.get("presented_products"):
        brief["products_advised"] = list(context["presented_products"])
        brief["must_not_ask"] = sorted(set(brief.get("must_not_ask") or []) | {"product_advised"})
    brief["suggested_next_action"] = "Address the latest customer request; historical recommendations are not a current selection."
    brief["tool_summary"] = _summarize_current_tools(state.get("messages", []))
    brief["generated_at"] = datetime.now(timezone.utc).isoformat()
    _validate_call_brief_schema(brief)
    return {"call_brief": brief, "current_call_context": context}
