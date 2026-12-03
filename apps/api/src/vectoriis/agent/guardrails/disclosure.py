"""Customer-reply checks derived from the knowledge base, not from one dataset.

Two checks live here:

* ``internal_disclosure_reasons``: the reply must not repeat what the internal notes (``## [NB-xx]``
  sections) hold: cost prices, supplier names, restock quantities. The terms are read from the notes
  themselves, so a new supplier or price list is covered without a code change. Only the vocabulary
  of the categories ("giá nhập", "biên lợi nhuận", ...) is fixed here.
* ``conflicting_policy_claim``: a return window or exchange fee spoken in the reply must be one the
  dated policy sections returned by ``policy.lookup`` this turn actually contain. The stale values are
  whatever the current sections do not say, never a literal from one policy version.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

# --------------------------------------------------------------------------- numbers

_DIGITS = {"một": 1, "mốt": 1, "hai": 2, "ba": 3, "bốn": 4, "tư": 4, "năm": 5, "lăm": 5,
           "sáu": 6, "bảy": 7, "bẩy": 7, "tám": 8, "chín": 9}
_UNIT = r"(?:một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|bẩy|tám|chín)"
_WORD_NUMBER = rf"(?:{_UNIT}\s+mươi(?:\s+{_UNIT})?|mười(?:\s+{_UNIT})?|{_UNIT})"


def word_number(text: str) -> Optional[int]:
    """Vietnamese number words 1–99 ("bảy", "mười bốn", "hai mươi lăm")."""
    words = text.lower().split()
    if not words:
        return None
    if words[0] == "mười":
        tens, rest = 1, words[1:]
    elif len(words) >= 2 and words[1] == "mươi" and words[0] in _DIGITS:
        tens, rest = _DIGITS[words[0]], words[2:]
    elif len(words) == 1 and words[0] in _DIGITS:
        return _DIGITS[words[0]]
    else:
        return None
    if not rest:
        return tens * 10
    if len(rest) == 1 and rest[0] in _DIGITS:
        return tens * 10 + _DIGITS[rest[0]]
    return None


_DAY_VALUE = re.compile(rf"(?<![\d/])(\d+)(?:\s*[-–]\s*(\d+))?\s*ngày|\b({_WORD_NUMBER})\s+ngày", re.IGNORECASE)


def day_values(text: str) -> List[int]:
    """Every "N ngày" count in ``text``; a range "3–5 ngày" gives both ends."""
    found = []
    for match in _DAY_VALUE.finditer(text or ""):
        if match[3]:
            value = word_number(match[3])
            if value is not None:
                found.append(value)
            continue
        found.append(int(match[1]))
        if match[2]:
            found.append(int(match[2]))
    return found


_AMOUNT = re.compile(
    rf"(?<![\d.,])(\d{{1,3}}(?:[.,\s]\d{{3}})+|\d+(?:[.,]\d+)?)\s*(triệu|tr\b|nghìn|ngàn|k\b|đồng|đ|vnđ|vnd)?"
    rf"|\b({_WORD_NUMBER})\s+(nghìn|ngàn|triệu)",
    re.IGNORECASE)
_SCALE = {"triệu": 1_000_000, "tr": 1_000_000, "nghìn": 1000, "ngàn": 1000, "k": 1000}


def money_values(text: str) -> List[int]:
    """Amounts of at least 1.000đ in ``text``: "20.000đ", "20000", "20 nghìn", "3,65 triệu", "hai mươi nghìn"."""
    found = []
    for match in _AMOUNT.finditer(text or ""):
        if match[3]:
            value = word_number(match[3])
            if value is not None:
                found.append(value * _SCALE[match[4].lower()])
            continue
        raw, unit = match[1], (match[2] or "").lower()
        scale = _SCALE.get(unit, 1)
        if re.fullmatch(r"\d{1,3}(?:[.,\s]\d{3})+", raw):
            value = int(re.sub(r"[.,\s]", "", raw)) * scale
        elif scale > 1:
            value = round(float(raw.replace(",", ".")) * scale)
        else:
            value = int(raw) if raw.isdigit() else 0
        if value >= 1000:
            found.append(value)
    return found


# --------------------------------------------------------------------------- internal notes

# Category vocabulary: words that only internal material uses. These name a kind of fact, not a value.
INTERNAL_VOCABULARY = (
    (r"giá\s*(?:nhập|vốn)", "giá nhập"),
    (r"biên\s*lợi\s*nhuận", "biên lợi nhuận"),
    (r"calls?[-\s]*to[-\s]*close", "KPI nội bộ"),
    (r"chỉ\s*tiêu\s*(?:kpi|chốt)|kpi\s*(?:telesale|nội\s*bộ)", "KPI nội bộ"),
)

_SECTION = re.compile(r"^## \[(NB-[^\]]+)\]([^\n]*)\n(.*?)(?=^## |\Z)", re.M | re.S)
_COST_HEADER = re.compile(r"giá\s*(?:nhập|vốn)|cost", re.IGNORECASE)
_PUBLIC_PRICE_HEADER = re.compile(r"giá\s*(?:niêm\s*yết|bán|lẻ)|list", re.IGNORECASE)
_SUPPLIER = re.compile(
    r"((?:công\s*ty|cty)\s*(?:tnhh|cp|cổ\s*phần)?(?:\s*(?:mtv|một\s*thành\s*viên))?\s+[^(.,;\n]+"
    r"|(?:tổng\s*)?đại\s*lý\s+[^(.,;\n]+|nhà\s*máy\s+[^(.,;\n]+)",
    re.IGNORECASE)
_COMPANY_PREFIX = re.compile(r"^(?:công\s*ty|cty)\s*(?:tnhh|cp|cổ\s*phần)?(?:\s*(?:mtv|một\s*thành\s*viên))?\s+",
                             re.IGNORECASE)
_QUANTITY = re.compile(r"(?<![\d.,])(\d+)\s*(máy|chiếc|cái|đôi|bộ|thùng|sản\s*phẩm|đơn\s*vị)\b", re.IGNORECASE)
# A bare company name can be ordinary words (a brand named after "clean air"): only a supplier context makes it a leak.
# "máy cung cấp ..." and "hàng nhập khẩu" are product talk, so only supplier phrases count.
_SUPPLIER_CONTEXT = (r"(?:nhập\s*(?:hàng\s*)?(?:từ|qua|của|bên)|lấy\s*hàng\s*(?:từ|của|bên)|nhà\s*cung\s*cấp|đối\s*tác"
                     r"|nhà\s*phân\s*phối|sản\s*xuất\s*bởi|gia\s*công|đại\s*lý|công\s*ty|cty)")


@dataclass(frozen=True)
class InternalTerm:
    pattern: str
    label: str
    section: str


def _money_pattern(amount: int) -> str:
    """Spellings of one amount: 1.250.000 / 1,250,000 / 1250000 / 1,25 triệu / 1250 nghìn."""
    grouped = f"{amount:,}".split(",")
    spellings = [r"[.,\s]?".join(grouped)]
    if amount % 1000 == 0:
        thousands = amount // 1000
        spellings.append(rf"{thousands}\s*(?:nghìn|ngàn|k\b)")
    if amount >= 1_000_000:
        millions = f"{amount / 1_000_000:.3f}".rstrip("0").rstrip(".")
        whole, _, fraction = millions.partition(".")
        spellings.append(rf"{whole}[.,]{fraction}\s*(?:triệu|tr\b)" if fraction else rf"{whole}\s*(?:triệu|tr\b)")
    return rf"(?<![\d.,])(?:{'|'.join(spellings)})(?![\d])"


def _table_rows(text: str) -> Iterable[List[str]]:
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("|") and not re.fullmatch(r"\|[\s|:-]+\|?", line):
            yield [cell.strip() for cell in line.strip("|").split("|")]


def _cost_amounts(text: str) -> tuple[set, set]:
    """(cost amounts, public price amounts) from the tables and prose of one section."""
    costs, public = set(), set()
    rows = list(_table_rows(text))
    if rows:
        header = rows[0]
        cost_columns = [i for i, cell in enumerate(header) if _COST_HEADER.search(cell)]
        public_columns = [i for i, cell in enumerate(header) if _PUBLIC_PRICE_HEADER.search(cell)]
        for row in rows[1:]:
            for column in cost_columns:
                if column < len(row):
                    costs.update(money_values(row[column]))
            for column in public_columns:
                if column < len(row):
                    public.update(money_values(row[column]))
    for match in re.finditer(r"giá\s*(?:nhập|vốn)[^.\n|]{0,40}", text, re.IGNORECASE):
        costs.update(money_values(match[0]))
    return costs, public


def _supplier_terms(text: str) -> List[str]:
    patterns = []
    for match in _SUPPLIER.finditer(text):
        name = " ".join(match[1].split()).strip(" -:")
        if len(name) < 6:
            continue
        patterns.append(re.escape(name).replace(r"\ ", r"\s+"))
        bare = _COMPANY_PREFIX.sub("", name)
        if bare != name and len(bare) >= 6:
            escaped = re.escape(bare).replace(r"\ ", r"\s+")
            patterns.append(rf"{_SUPPLIER_CONTEXT}[^.?!\n]{{0,30}}\b{escaped}\b")
    return patterns


def parse_internal_notes(document: str, disclose: Sequence[str] = ()) -> List[InternalTerm]:
    """Terms a customer reply must not contain, read from the ``## [NB-xx]`` sections of one document.

    Restock dates stay speakable (inventory.check reports them), so dates are never extracted.
    ``disclose`` lists section ids whose quantities may be spoken too.
    """
    terms: List[InternalTerm] = []
    public_prices: set = set()
    sections = [(m[1], m[2].strip(), m[3]) for m in _SECTION.finditer(document or "")]
    for _, _, text in sections:
        public_prices |= _cost_amounts(text)[1]
    for section_id, title, text in sections:
        costs, _ = _cost_amounts(text)
        for amount in sorted(costs - public_prices):
            terms.append(InternalTerm(_money_pattern(amount), "giá nhập", section_id))
        for pattern in _supplier_terms(text):
            terms.append(InternalTerm(pattern, "nhà cung cấp", section_id))
        if section_id not in disclose:
            for count, unit in {(m[1], " ".join(m[2].split())) for m in _QUANTITY.finditer(text)}:
                unit_pattern = re.escape(unit).replace(r"\ ", r"\s*")
                terms.append(InternalTerm(rf"(?<![\d.,]){count}\s*{unit_pattern}\b", "số lượng nhập hàng", section_id))
    return terms


def _notes_directory() -> Path:
    configured = os.getenv("INTERNAL_NOTES_DIR")
    if configured:
        return Path(configured)
    from vectoriis.paths import REPO_ROOT
    return REPO_ROOT / "reference" / "policy"


@lru_cache(maxsize=4)
def _terms_for(directory: str, stamp: tuple) -> tuple:
    terms: List[InternalTerm] = []
    for path in sorted(Path(directory).glob("*.md")):
        document = path.read_text(encoding="utf-8")
        if "## [NB-" in document:
            terms.extend(parse_internal_notes(document))
    return tuple(terms)


def internal_terms() -> tuple:
    """Terms from every internal note in the policy folder; reread when a file changes."""
    directory = _notes_directory()
    if not directory.is_dir():
        return ()
    stamp = tuple((path.name, path.stat().st_mtime_ns) for path in sorted(directory.glob("*.md")))
    return _terms_for(str(directory), stamp)


def internal_disclosure_reasons(reply: str, terms: Optional[Sequence[InternalTerm]] = None) -> List[str]:
    """Categories of internal facts the reply contains. A restock date is allowed."""
    terms = internal_terms() if terms is None else terms
    checks = [(pattern, label) for pattern, label in INTERNAL_VOCABULARY]
    checks += [(term.pattern, term.label) for term in terms]
    found: List[str] = []
    for pattern, label in checks:
        if label not in found and re.search(pattern, reply or "", re.IGNORECASE):
            found.append(label)
    return found


# --------------------------------------------------------------------------- policy claims

# A sentence ends at . ? ! or a newline, but not at the dot inside "1.000".
_CLAUSE_CHAR = r"(?:[^.?!\n]|(?<=\d)\.(?=\d))"
_CLAUSE = rf"{_CLAUSE_CHAR}*"
_RETURN_WINDOW = re.compile(
    # Return wording only: "thay đổi lịch giao", "trả lời", "trả góp" are not a return window.
    rf"(?:đổi\s*(?:/|và|hoặc|,)?\s*trả|đổi\s+(?:hàng|sản\s*phẩm|size|màu|máy|mới|sang)|được\s+(?:đổi|trả)"
    rf"|trả\s+(?:hàng|lại)|hoàn\s+trả|thời\s+hạn\s+(?:đổi|trả)){_CLAUSE_CHAR}{{0,40}}?"
    rf"(?:(?<![\d/])\d+(?:\s*[-–]\s*\d+)?|\b{_WORD_NUMBER})\s+ngày(?!\s*làm\s*việc)",
    re.IGNORECASE)
_FEE_SENTENCE = re.compile(rf"{_CLAUSE}(?:phí|phi){_CLAUSE}", re.IGNORECASE)
# "thay đổi" (change) and "trao đổi" (discuss) are not an exchange.
_EXCHANGE = re.compile(r"(?<!thay )(?<!trao )\b(?:đổi|doi)\b", re.IGNORECASE)
# The amount a fee names follows the word "phí"; a product price earlier in the sentence is not a fee.
_FEE_AMOUNT = re.compile(r"(?:phí|phi)\b(?:[^.?!\n]|(?<=\d)\.(?=\d)){0,30}", re.IGNORECASE)
_FREE_EXCHANGE = re.compile(
    r"miễn phí (?:đổi|lần đầu)|lần đầu[^.?!]{0,40}miễn phí|đổi[^.?!]{0,40}miễn phí", re.IGNORECASE)


def _policy_results(evidence: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    results = []
    for item in evidence or []:
        result = item.get("result") if isinstance(item, dict) else None
        if isinstance(result, dict) and item.get("tool") == "policy.lookup":
            results.append(result)
    return results


def _section_text(results: Sequence[Dict[str, Any]]) -> str:
    """The dated policy text: sections only. Changelog and playbook chunks name superseded values."""
    return "\n".join(str(section.get("text") or "")
                     for result in results for section in (result.get("sections") or [])
                     if isinstance(section, dict))


def _other_tool_text(evidence: Sequence[Dict[str, Any]]) -> str:
    return "\n".join(json.dumps(item.get("result"), ensure_ascii=False, default=str)
                     for item in evidence or [] if isinstance(item, dict) and item.get("tool") != "policy.lookup")


def conflicting_policy_claim(reply: str, evidence: List[Dict[str, Any]]) -> str:
    """Reject a return window or exchange fee that the policy sections looked up this turn do not contain.

    Naming the stale value beside the current rule ("không phải N ngày nữa, mà là M ngày") is a correction;
    the output review judges the wording. Only a stale value with no current rule is rejected here.
    """
    every_policy = _policy_results(evidence)
    results = [result for result in every_policy if "return_days" in (result.get("facts") or {})]
    if not results or not reply:
        return ""
    facts: Dict[str, Any] = {}
    for result in results:
        facts.update(result.get("facts") or {})
    sections = _section_text(every_policy)
    version = facts.get("policy_version") or results[-1].get("version") or ""

    current_days = facts.get("return_days")
    allowed_days = set(day_values(sections)) | ({current_days} if current_days else set())
    spoken_days = [value for match in _RETURN_WINDOW.finditer(reply) for value in day_values(match[0])]
    stale_days = [value for value in spoken_days if value not in allowed_days]
    if stale_days and current_days not in day_values(reply):
        return (f"The reply states a {stale_days[0]}-day return window. "
                f"policy.lookup says {current_days} days (policy {version}).")

    current_fee = facts.get("exchange_fee_vnd")
    if current_fee is None:
        return ""
    allowed_fees = set(money_values(sections)) | set(money_values(_other_tool_text(evidence))) | {current_fee}
    for sentence in _FEE_SENTENCE.findall(reply):
        if not _EXCHANGE.search(sentence):
            continue
        named = [amount for fee in _FEE_AMOUNT.finditer(sentence) for amount in money_values(fee[0])]
        stale = [amount for amount in named if amount not in allowed_fees]
        if not stale:
            continue
        stated = bool(_FREE_EXCHANGE.search(reply)) if current_fee == 0 else current_fee in money_values(reply)
        if not stated:
            current = "the first exchange is free" if current_fee == 0 else f"the exchange fee is {current_fee}"
            return f"The reply states a {stale[0]} exchange fee. policy.lookup says {current} (policy {version})."
    return ""
