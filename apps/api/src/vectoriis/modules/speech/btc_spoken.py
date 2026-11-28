"""Registered spelling-only corrections for BTC spoken-text export.

No catalog lookup, number conversion, sentence-wide fuzzy matching or entity
extraction belongs here. The pipeline display text does not call this module.
"""
import re


_SIZE = re.compile(
    r'\b(?:sai|say|xay|xây|sài|xài)\s+'
    r'(?=(?:ba\s+mươi|bốn\s+mươi|ba\s+chín|bốn\s+(?:mốt|hai|ba|bốn))\b)',
    re.I,
)
_SIZE_CONTEXT = re.compile(
    r'\b(?:giày|áo|size|kích cỡ|đổi|chọn|bảng|tư vấn|hỏi|chuẩn|đúng|hết|'
    r'tăng|lùi|nhảy|kiểm tra|tồn kho)\b', re.I,
)
_COD = re.compile(r'\bcpod\b', re.I)
_COD_CONTEXT = re.compile(r'\b(?:thanh toán|trả|thu|hình thức)\b', re.I)


def normalize_spoken_text(text: str, trace: list | None = None) -> str:
    """Apply exactly two preregistered cue families; preserve spoken numbers."""
    for name, pattern, context, replacement in (
        ('spoken_size', _SIZE, _SIZE_CONTEXT, 'size '),
        ('spoken_cod', _COD, _COD_CONTEXT, 'cod'),
    ):
        source = text

        def replace(match):
            prefix = re.split(r'[.!?;\n]', source[:match.start()])[-1][-60:]
            if not context.search(prefix):
                return match.group()
            if trace is not None:
                trace.append(dict(rule=name, start=match.start(), end=match.end(),
                                  before=match.group(), after=replacement, context=prefix))
            return replacement

        text = pattern.sub(replace, source)
    return text
