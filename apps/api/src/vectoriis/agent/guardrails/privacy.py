"""Ba lớp che thông tin: vault đảo ngược được cho model và log, rút gọn SĐT cho Call Brief, mask một chiều cho trace.

Bộ regex ở đây là nguồn duy nhất. Trace export dùng cùng detector nhưng thay bằng
``[PHONE]``, ``[EMAIL]``, ``[ID]``, ``[ADDRESS]`` và ``[REDACTED]``.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

_PHONE = re.compile(r"(?<!\w)(?:\+?84|0)[ .()-]?\d(?:[ .()-]?\d){8,9}(?!\d)")
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_ID = re.compile(r"(?<!\d)\d{12}(?!\d)")
_SECRET = re.compile(r"(?i)\b(api[_-]?key|token|secret|password|authorization)\b\s*[:=]\s*\S+")
# Giữa từ khóa và dãy số có thể có chữ ("số tài khoản hoàn tiền 0123..."); dừng ở hết câu hoặc khi chuyển sang SĐT.
_BANK = re.compile(
    r"(?i)((?:số tài khoản|so tai khoan|stk|cccd|cmnd|căn cước)"
    r"(?:(?!sđt|sdt|điện thoại|dien thoai)[^\d\n.?!]){0,40}?)"
    r"(?<!\d)(\d[\d .-]{5,23}\d)"
)
# Phần thân địa chỉ: chữ thường, chấp nhận viết tắt có dấu chấm (TP., P., Q.) mà không dừng ở đó.
_ADDR_BODY = r"(?:(?<![\wÀ-ỹ])(?:TP|Tp|tp|P|p|Q|q|TX|tx|H|h|X|x)\.|[^.!?\n])"
_ADDRESS_HEAD = (
    r"(?:địa chỉ(?:\s+(?:nhận hàng|giao hàng|giao|nhận))?|dia chi|nhận hàng|nhan hang|giao hàng|giao hang|"
    r"giao về|giao ve|giao tới|giao toi|giao đến|giao den|giao tại|giao tai|ở số|o so)"
    r"(?:\s+(?:tại|tai|là|la))?"
)
_ADDRESS = re.compile(
    r"(?i)(?<![\wÀ-ỹ])(" + _ADDRESS_HEAD + r"\s*[:\-]?\s*)"
    r"((?:số\s*(?:nhà\s*)?|sn\s*|no\.?\s*)?\d{1,5}[A-Za-z]?(?:[/-]\d{1,4}[A-Za-z]?)*" + _ADDR_BODY + r"{3,160})"
)
# Địa chỉ đứng một mình, ví dụ "Số 116, đường Kiểm Thử, phường 7, TP. Hồ Chí Minh".
_ADDRESS_STREET = re.compile(
    r"(?i)\b(?:số\s*(?:nhà\s*)?|sn\s*)?\d{1,5}[A-Za-z]?(?:[/-]\d{1,4}[A-Za-z]?)*,?\s*"
    r"(?:đường|duong|phố|pho|ngõ|ngo|ngách|hẻm|hem|ấp|thôn|khu phố)\s+" + _ADDR_BODY + r"{3,160}"
)
_KEYS = {
    "phone", "customer_phone", "customer_id", "customer_name", "full_name",
    "preferred_name", "email", "address", "address_line", "delivery_address",
    "shipping_address", "zalo_id", "fb_id", "channel_identity", "cccd",
    "account_number", "stk",
}


_LOG_SECRET = re.compile(
    r"(?i)\b(api[_-]?key|apikey|token|secret|password|authorization)\b\s*[:=]\s*\S+"
)


def sanitize_log_text(text: Any, limit: int = 200) -> str:
    """Gộp khoảng trắng, che secret, và giới hạn độ dài.

    Số điện thoại giữ nguyên để ``PrivacyLogFilter`` đổi thành ``[PRIVATE_n]``.
    """
    if text is None:
        return ""
    if not isinstance(text, str):
        try:
            text = json.dumps(text, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = str(text)
    text = _LOG_SECRET.sub(r"\1=***", text)
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[:limit] + "...(cut)"
    return text


def abbreviate_phone(phone: str | None) -> str:
    """Rút gọn SĐT trên dòng log Call Brief: ``0901234567`` thành ``090***4567``."""
    digits = str(phone or "")
    if re.fullmatch(r"0\d{9}", digits) is None:
        return "none"
    return f"{digits[:3]}***{digits[-4:]}"


# Giá trị model thật sự cần che: SĐT, mã định danh kênh, CCCD, số tài khoản. Tên, địa chỉ, email
# model được thấy; log và trace vẫn che hết bằng vault đầy đủ.
_MASKED_FOR_MODEL = {
    "phone", "customer_phone", "customer_id", "zalo_id", "fb_id", "channel_identity",
    "cccd", "account_number", "stk",
}


class PrivacyVault:
    """Đảo ngược được. ``llm_view()`` dùng chung bảng token nhưng chỉ che phần model không được thấy."""

    def __init__(self, llm: bool = False, _shared=None):
        self.forward, self.reverse, self.sensitive = _shared if _shared else ({}, {}, set())
        self.llm = llm

    def llm_view(self) -> "PrivacyVault":
        return PrivacyVault(llm=True, _shared=(self.forward, self.reverse, self.sensitive))

    def ref(self, value: str, sensitive: bool = True) -> str:
        if value in self.reverse:
            return value
        if value not in self.forward:
            token = f"[PRIVATE_{len(self.forward) + 1}]"
            self.forward[value] = token
            self.reverse[token] = value
        if sensitive:
            self.sensitive.add(value)
        return self.forward[value]

    def learn(self, value):
        if isinstance(value, dict):
            if value.get("key") in _KEYS and isinstance(value.get("value"), str):
                self.ref(value["value"], value["key"] in _MASKED_FOR_MODEL)
            person = any(k in value for k in ("customer_id", "customer_phone", "phone", "honorific"))
            for key, item in value.items():
                masked = key in _MASKED_FOR_MODEL
                if key in _KEYS and isinstance(item, dict) and isinstance(item.get("value"), str):
                    self.ref(item["value"], masked)
                if (key in _KEYS or key == "name" and person) and isinstance(item, str) and len(item.strip()) >= 2:
                    self.ref(item.strip(), masked)
                self.learn(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self.learn(item)

    def text(self, value: str) -> str:
        value = _SECRET.sub(r"\1=[SECRET]", value)
        value = _BANK.sub(lambda m: m[1] + self.ref(m[2]), value)
        if not self.llm:
            value = _ADDRESS.sub(lambda m: m[1] + self.ref(m[2], False), value)
            value = _ADDRESS_STREET.sub(lambda m: self.ref(m[0], False), value)
            value = _EMAIL.sub(lambda m: self.ref(m[0], False), value)
        for regex in (_PHONE, _ID):
            value = regex.sub(lambda m: self.ref(m[0]), value)
        for original in sorted(self.forward, key=len, reverse=True):
            if self.llm and original not in self.sensitive:
                continue
            # A short bare name ("Thu", "Mai", "Sơn") is also an ordinary word ("thu hộ"): match its case exactly.
            word_like = original.isalpha() and len(original) <= 4
            value = re.sub(r"(?<!\w)" + re.escape(original) + r"(?!\w)", lambda _: self.forward[original], value,
                           flags=0 if word_like else re.I)
        return value

    def encode(self, value):
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {key: self.encode(item) for key, item in value.items() if not str(key).startswith("_internal")}
        if isinstance(value, (list, tuple)):
            return [self.encode(item) for item in value]
        return value

    def decode(self, value):
        if isinstance(value, str):
            for token, original in self.reverse.items():
                value = value.replace(token, original)
            return value
        if isinstance(value, dict):
            return {key: self.decode(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.decode(item) for item in value]
        return value

    def messages(self, messages):
        result = []
        for message in messages:
            content = message.content
            if getattr(message, "type", "") == "tool" and isinstance(content, str):
                try:
                    self.learn(json.loads(content))
                except ValueError:
                    pass
            update = {"content": self.encode(content)}
            if getattr(message, "tool_calls", None):
                # IDs and names are protocol metadata, not customer data. A UUID
                # can contain 12 digits that accidentally match the CCCD regex.
                update["tool_calls"] = [
                    {**call, "args": self.encode(call.get("args", {}))}
                    for call in message.tool_calls
                ]
            result.append(message.model_copy(update=update))
        return result


class PrivacyLogFilter(logging.Filter):
    def filter(self, record):
        from vectoriis.agent.runtime import current_turn
        runtime = current_turn.get()
        vault = runtime.vault if runtime else PrivacyVault()
        record.msg = vault.text(record.getMessage())
        record.args = ()
        return True


def ensure_privacy_filter(target) -> None:
    """Gắn bộ lọc vault một lần lên logger hoặc handler."""
    filters = getattr(target, "filters", ())
    if not any(isinstance(item, PrivacyLogFilter) for item in filters):
        target.addFilter(PrivacyLogFilter())


def install_log_filter():
    root = logging.getLogger()
    for handler in root.handlers:
        ensure_privacy_filter(handler)
    trace_logger = logging.getLogger("vectoriis.agent.trace")
    ensure_privacy_filter(trace_logger)
    for handler in trace_logger.handlers:
        ensure_privacy_filter(handler)
