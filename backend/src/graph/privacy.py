"""Reversible request-local references for external inference, not fake CRM IDs."""
from __future__ import annotations

import json
import logging
import re

_PHONE = re.compile(r"(?<!\w)(?:\+?84|0)[ .()-]?\d(?:[ .()-]?\d){8,9}(?!\d)")
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_ID = re.compile(r"(?<!\d)\d{12}(?!\d)")
_SECRET = re.compile(r"(?i)\b(api[_-]?key|token|secret|password|authorization)\b\s*[:=]\s*\S+")
_BANK = re.compile(r"(?i)((?:số tài khoản|so tai khoan|stk|cccd|cmnd)\s*[:\-]?\s*)(\d[\d .-]{5,23}\d)")
_ADDRESS = re.compile(r"(?i)((?:địa chỉ|dia chi|giao về|giao ve|giao tới|ở số)\s*[:\-]?\s*)(\d{1,5}[^.!?\n]{3,160})")
_KEYS = {"phone", "customer_phone", "customer_id", "customer_name", "full_name", "preferred_name", "email", "address", "address_line", "delivery_address", "shipping_address", "zalo_id", "fb_id", "cccd", "account_number", "stk"}


class PrivacyVault:
    def __init__(self):
        self.forward: dict[str, str] = {}
        self.reverse: dict[str, str] = {}

    def ref(self, value: str) -> str:
        if value in self.reverse:
            return value
        if value not in self.forward:
            token = f"[PRIVATE_{len(self.forward) + 1}]"
            self.forward[value] = token
            self.reverse[token] = value
        return self.forward[value]

    def learn(self, value):
        if isinstance(value, dict):
            if value.get("key") in _KEYS and isinstance(value.get("value"), str):
                self.ref(value["value"])
            person = any(k in value for k in ("customer_id", "customer_phone", "phone", "honorific"))
            for key, item in value.items():
                if key in _KEYS and isinstance(item, dict) and isinstance(item.get("value"), str):
                    self.ref(item["value"])
                if (key in _KEYS or key == "name" and person) and isinstance(item, str) and len(item.strip()) >= 2:
                    self.ref(item.strip())
                self.learn(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self.learn(item)

    def text(self, value: str) -> str:
        value = _SECRET.sub(r"\1=[SECRET]", value)
        value = _BANK.sub(lambda m: m[1] + self.ref(m[2]), value)
        value = _ADDRESS.sub(lambda m: m[1] + self.ref(m[2]), value)
        for regex in (_PHONE, _EMAIL, _ID):
            value = regex.sub(lambda m: self.ref(m[0]), value)
        for original in sorted(self.forward, key=len, reverse=True):
            value = re.sub(r"(?<!\w)" + re.escape(original) + r"(?!\w)", lambda _: self.forward[original], value, flags=re.I)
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
                update["tool_calls"] = self.encode(message.tool_calls)
            result.append(message.model_copy(update=update))
        return result


class PrivacyLogFilter(logging.Filter):
    def filter(self, record):
        from src.graph.runtime import current_turn
        runtime = current_turn.get()
        vault = runtime.vault if runtime else PrivacyVault()
        record.msg = vault.text(record.getMessage())
        record.args = ()
        return True


def install_log_filter():
    for handler in logging.getLogger().handlers:
        if not any(isinstance(item, PrivacyLogFilter) for item in handler.filters):
            handler.addFilter(PrivacyLogFilter())
