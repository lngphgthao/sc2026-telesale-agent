"""Opening line: a fixed sentence, spoken only when the answer is slow. No model is involved.

A timer starts with the turn. If nothing has been said after ``ACK_DELAY_MS`` the customer hears
one short line; greetings, refusals and identity questions usually finish sooner and get none.
"""
from __future__ import annotations

import os
import re
import threading
import time
import unicodedata

_TITLES = ("anh", "chị", "cô", "chú", "bác")
# Only self-reference: "gọi cho chị Dung" must not turn the caller into "chị".
_SELF = re.compile(r"(?:^\W*(?:(?:alo|a lô|chào)(?: em| shop)?\W+)?|\bsố điện thoại\s+)(anh|chị|cô|chú|bác)\b(?!\s+ơi)", re.I)
_CLOSING = re.compile(r"\b(?:cam on|tam biet|bye|chao em nhe|thoi nhe|chua mua dau)\b")
_ORDER = re.compile(r"\b(?:chot|dat|lay|mua|len don|giao ve|giao toi|giao den|doi|huy|tra lai|tra hang|dia chi)\b")
_QUESTION = re.compile(r"\?|\b(?:gia|bao nhieu|con hang|het hang|bao hanh|khuyen mai|giam|tang|chinh sach|"
                       r"chat lieu|size|mau|khong|ko|hong|sao|nao)\b")
_LINES = {
    "order": ("Dạ, em lên thông tin cho {title} ngay ạ.", "Dạ, {title} đợi em một chút ạ."),
    "lookup": ("Dạ, {title} chờ em kiểm tra chút ạ.", "Dạ, em xem ngay cho {title} ạ."),
    "other": ("Dạ, {title} chờ em một chút ạ.", "Dạ vâng, {title} đợi em chút nhé ạ."),
}
_last: dict[str, str] = {}


def enabled() -> bool:
    return os.getenv("FAST_ACK_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}


def delay_seconds() -> float:
    return int(os.getenv("ACK_DELAY_MS", "1500")) / 1000


def _fold(text: str) -> str:
    plain = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(char for char in plain if unicodedata.category(char) != "Mn")


def pick_line(text: str, honorific: str = "", previous: str = "") -> str:
    """The line for this message, or "" when saying "please wait" would be wrong."""
    text = unicodedata.normalize("NFC", (text or "").strip())
    if not text:
        return ""
    folded = _fold(text)
    buying = _ORDER.search(re.sub(r"\b(?:chua|khong|ko|dung) (?:muon )?(?:chot|dat|lay|mua)\b", "", folded))
    if _CLOSING.search(folded) and not buying and "?" not in text:
        return ""
    title = str(honorific or "").strip().lower()
    if title not in _TITLES:
        match = _SELF.search(text)
        title = match.group(1).lower() if match else "mình"
    kind = "order" if buying and "?" not in text else "lookup" if _QUESTION.search(folded) else "other"
    lines = [line.format(title=title) for line in _LINES[kind]]
    return next(line for line in lines if line != previous)


def start(runtime, session_id: str, text: str, honorific=lambda: "") -> threading.Timer | None:
    """Arm the opening line for this turn. The caller cancels it when the turn ends."""
    if not runtime.on_ack or not enabled() or not (text or "").strip():
        return None

    def speak():
        line = pick_line(text, runtime.honorific or honorific(), _last.get(session_id, ""))
        if line and runtime.acknowledge(line):
            if len(_last) > 1000:
                _last.clear()
            _last[session_id] = line

    waited = (time.perf_counter_ns() - runtime.started_ns) / 1e9
    timer = threading.Timer(max(0.0, delay_seconds() - waited), speak)
    timer.daemon = True
    timer.start()
    return timer
