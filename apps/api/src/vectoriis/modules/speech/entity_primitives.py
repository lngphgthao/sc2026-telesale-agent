"""Only hypothesis extraction primitives shared with the data generator; no evaluator imports."""
import re

MONEY_SUFFIX = r"(?:₫|đồng|đ|vnd|triệu|tr(?:iệu)?|nghìn|ngàn|k)"

MONEY_RE = re.compile(
    rf"(?<!\w)(\d{{1,3}}(?:[.,\s]\d{{3}})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)\s*({MONEY_SUFFIX})(?!\w)",
    re.IGNORECASE,
)

def _amount(number: str, suffix: str) -> int:
    raw = number.replace(" ", "")
    suffix = suffix.lower()
    if suffix in {"triệu", "tr", "triệu"}:
        raw = raw.replace(",", ".")
        return round(float(raw) * 1_000_000)
    if suffix in {"k", "nghìn", "ngàn"}:
        raw = raw.replace(",", ".")
        return round(float(raw) * 1_000)
    # Currency values with grouped thousands; decimal separators are accepted
    # only when there is a suffix, e.g. 4,89tr.
    compact = raw.replace(".", "").replace(",", "")
    return int(compact)

def money_values(text: str) -> set[int]:
    values: set[int] = set()
    for match in MONEY_RE.finditer(text):
        try:
            values.add(_amount(match.group(1), match.group(2)))
        except (ValueError, OverflowError):
            continue
    return values
_NUMBER_WORDS = {
    "không": 0, "khong": 0, "một": 1, "mot": 1, "mốt": 1, "mot": 1,
    "hai": 2, "ba": 3, "bốn": 4, "bon": 4, "tư": 4, "tu": 4,
    "năm": 5, "nam": 5, "lăm": 5, "lam": 5, "sáu": 6, "sau": 6,
    "bảy": 7, "bay": 7, "tám": 8, "tam": 8, "chín": 9, "chin": 9,
}

def extract_entities(hypothesis: str) -> dict:
    """Extract only values present in the ASR hypothesis; never copy ground truth."""
    # Regional variants are accepted only in a contiguous, introduced digit sequence.
    digit = r"(?:không|hông|hồng|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|\d+)"
    hypothesis = re.sub(
        rf"\b(?:số(?: điện thoại)?|điện thoại|sđt)\s+(?:là\s+)?({digit}(?:\s+{digit}){{7,}})\b",
        lambda m: re.sub(r"\b(?:hông|hồng)\b", "không", m.group(), flags=re.I),
        hypothesis, flags=re.I,
    )
    amounts = money_values(hypothesis)
    entities = {}
    if len(amounts) == 1: entities["price_vnd"] = next(iter(amounts))
    phones = {re.sub(r"\D", "", p) for p in re.findall(r"(?<!\d)\+?\d[\d\s()-]{7,}\d(?!\d)", hypothesis)}
    digit_words = r"không|khong|một|mot|mốt|hai|ba|bốn|bon|tư|tu|năm|nam|lăm|lam|sáu|sau|bảy|bay|tám|tam|chín|chin|\d+"
    # shortcut: individual spoken digits only; add grouped-number parsing when it is unambiguous.
    for match in re.finditer(rf"(?<!\w)(?:{digit_words})(?:\s+(?:{digit_words})){{8,}}(?!\w)", hypothesis, re.I):
        tokens = match.group().lower().split()
        number = "".join(t if t.isdigit() else str(_NUMBER_WORDS[t]) for t in tokens)
        if len(number) == 10 and number.startswith("0"):
            phones.add(number)
    phones = {p for p in phones if len(p) == 10 and p.startswith("0")}
    if len(phones) == 1: entities["phone"] = phones.pop()
    return entities
