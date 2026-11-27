"""Conservative product/English-term proposals on already-normalized ASR text."""

from __future__ import annotations

from difflib import SequenceMatcher
import re
from time import perf_counter
import unicodedata

from . import qwen_client


_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
_GENERIC = {"may", "loc", "khong", "khi", "nuoc", "ro", "uf", "quat", "dung",
            "thap", "noi", "chien", "dau", "giay", "chay", "bo", "sneaker",
            "trekking", "ao", "khoac", "gio", "phao", "long", "vu", "hut",
            "sua", "dien", "doi", "xe", "day", "gap", "gon", "chieu", "ham",
            "tiet", "trung", "say", "kho", "binh", "ghe", "ngoi", "o", "to",
            "cho", "be", "tui", "tru", "the", "thao", "tat", "combo", "mang",
            "thay", "loi", "1", "2", "3", "4", "50", "chuc", "nang"}
_NUMBER_WORDS = {"mot": "1", "hai": "2", "ba": "3", "bon": "4", "chin": "9", "muoi": "10"}
_TERM_PATTERNS = (
    ("size", re.compile(r"\b(?:sai|xai|xay|si)\b(?=\s+(?:\d{2}|[smlx]{1,3})\b)", re.I),
     re.compile(r"\b(?:giày|áo|quần|đổi|mặc|chân|form)\b", re.I)),
    ("upper", re.compile(r"\b(?:apple|áp pơ|ấp pơ)\b", re.I),
     re.compile(r"\b(?:giày|đế|chất liệu)\b", re.I)),
    ("form", re.compile(r"\b(?:phom|phoọc|foom)\b", re.I),
     re.compile(r"\b(?:giày|áo|quần|mặc)\b", re.I)),
)


def _plain(value: str) -> str:
    value = value.lower().replace("đ", "d")
    value = "".join(ch for ch in unicodedata.normalize("NFD", value)
                    if unicodedata.category(ch) != "Mn")
    return " ".join(_NUMBER_WORDS.get(t, t) for t in _TOKEN.findall(value))


def _core(name: str) -> str:
    """Return the spoken brand/model portion of a catalog name."""
    matches = list(_TOKEN.finditer(name))
    for i, match in enumerate(matches):
        if _plain(match.group()) not in _GENERIC:
            return name[match.start():].strip()
    return name


def _category_hint(value: str) -> str | None:
    if re.search(r"\b(?:giày|sneaker|trekking)\b", value, re.I):
        return "thoi-trang/giay"
    if re.search(r"\b(?:áo khoác|áo phao)\b", value, re.I):
        return "thoi-trang/ao-khoac"
    if re.search(r"\b(?:máy lọc nước|lõi lọc nước)\b", value, re.I):
        return "gia-dung/may-loc-nuoc"
    if re.search(r"\b(?:máy lọc không khí|lọc không khí)\b", value, re.I):
        return "gia-dung/may-loc-khong-khi"
    if re.search(r"\b(?:máy hút sữa|bình sữa|xe đẩy|máy hâm sữa|tiệt trùng|ghế ngồi ô tô)\b", value, re.I):
        return "me-be"
    return None


_DIGIT_NAMES = ("không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín")


def literal_model_span(value: str, core: str):
    """Match a complete catalog model, expanding only its digits/letter names."""
    parts = re.findall(r"[A-Za-zÀ-ỹ]+|[0-9]+|[^\w\s]", core)
    patterns = []
    for part in parts:
        if part.isdigit():
            spoken = r"\s+".join(_DIGIT_NAMES[int(c)] for c in part)
            patterns.append(r"(?:" + re.escape(part) + "|" + spoken + ")")
        elif part.upper() == "X":
            patterns.append(r"(?:x|ích)")
        elif part.upper() == "Y":
            patterns.append(r"(?:y|wai)")
        else:
            patterns.append(re.escape(part))
    return re.search(r"(?<!\w)" + r"\s*".join(patterns) + r"(?!\w)", value, re.I)


def normalize_catalog_models(value: str, products, *, trace=None):
    # Resolve non-overlapping occurrences against the original input.
    candidates = []
    for product in products:
        if "NGỪNG BÁN" in product["name"]:
            continue
        core = _core(product["name"])
        offset = 0
        while offset < len(value):
            match = literal_model_span(value[offset:], core)
            if not match:
                break
            start, end = offset + match.start(), offset + match.end()
            candidates.append((start, end, core, product["sku"]))
            offset = end
    chosen = []
    for item in sorted(candidates, key=lambda x: (x[0], -(x[1]-x[0]))):
        if chosen and item[0] < chosen[-1][1]:
            continue
        variants = {x[2].casefold() for x in candidates if x[:2] == item[:2]}
        if len(variants) == 1:
            chosen.append(item)
    for start, end, core, sku in reversed(chosen):
        if value[start:end].casefold() == core.casefold():
            continue
        before = value
        value = value[:start] + core + value[end:]
        if trace is not None:
            trace.append({"kind": "literal_catalog_model", "status": "accepted",
                          "span_start": start, "span_end": end, "span": before[start:end],
                          "replacement": core, "sku": sku, "text_before": before,
                          "text_after": value, "reason": "complete_catalog_identifier"})
    return value


def _best_span(value: str, core: str) -> tuple[float, int, int]:
    literal = literal_model_span(value, core)
    if literal:
        return (1.0, literal.start(), literal.end())
    tokens = list(_TOKEN.finditer(value))
    target = _plain(core)
    n = len(target.split())
    best = (0.0, 0, 0)
    for i in range(len(tokens)):
        for count in range(max(1, n - 1), min(len(tokens) - i, n + 2) + 1):
            start, end = tokens[i].start(), tokens[i + count - 1].end()
            span = value[start:end]
            score = SequenceMatcher(None, _plain(span), target).ratio()
            if score > best[0]:
                best = (score, start, end)
    return best


def _variant_supported(core: str, span: str, products: tuple[dict, ...]) -> bool:
    """Require a distinguishing variant, not just a shared brand/family name."""
    parts = _plain(core).split()
    if not parts:
        return False
    if "3 doi" in _plain(core) and "doi" not in _plain(span):
        return False
    prefix = parts[0]
    siblings = [p for p in products if _plain(_core(p["name"])).split()[:1] == [prefix]]
    if len(siblings) < 2:
        return True
    spoken = _plain(span).split()
    # The shared family alone cannot identify X/Y, 1/2 Pro, Lite/Pro, etc.
    distinct = parts[1:]
    if not distinct:
        return False
    if not any(token in spoken for token in distinct):
        return False
    if "pro" in distinct and "pro" not in spoken:
        return False
    if "1" in distinct and ("2" in spoken or "pro" in spoken):
        return False
    return True


def _product_candidates(value: str, products: tuple[dict, ...]) -> list[tuple[float, int, int, dict, str]]:
    hint = _category_hint(value)
    eligible = [p for p in products if "NGỪNG BÁN" not in p["name"]
                and not p["name"].startswith(("Combo ", "Màng lọc ", "Bộ lõi lọc "))]
    if hint:
        narrowed = [p for p in eligible if p.get("category") == hint]
        if narrowed:
            eligible = narrowed
    rows = []
    for product in eligible:
        core = _core(product["name"])
        score, start, end = _best_span(value, core)
        # A short single brand can resemble everyday Vietnamese ("chị có"/Chicco).
        # Require an explicit product-type cue before asking the model.
        if len(_plain(core).split()) == 1 and (hint is None or score < 0.78):
            continue
        if score >= 0.65 and _variant_supported(core, value[start:end], products):
            rows.append((score, start, end, product, core))
    return sorted(rows, key=lambda row: row[0], reverse=True)[:5]


def correct_turn(value: str, products: tuple[dict, ...]) -> tuple[str, list[dict]]:
    """Return corrected text plus decision trace; never edit source ASR raw_text."""
    if not value or len(value) > 600 or not qwen_client.enabled():
        return value, []
    decisions: list[dict] = []
    calls = 0
    current = value
    # Rules already recognized the spoken brand/model: do not second-guess it.
    if not any(_plain(_core(p["name"])) in _plain(current) for p in products
               if "NGỪNG BÁN" not in p["name"]):
        candidates = _product_candidates(current, products)
        if candidates:
            names = [row[3]["name"] for row in candidates]
            started = perf_counter()
            picked = qwen_client.choose(current, names)
            calls += 1
            elapsed_ms = round((perf_counter() - started) * 1000, 1)
            matches = [row for row in candidates if row[3]["name"] == picked]
            selected = matches[0] if len(matches) == 1 else None
            accepted = (selected is not None and selected[0] >= 0.68
                        and selected[0] >= candidates[0][0] - 0.12)
            trace = {"kind": "product", "status": "accepted" if accepted else "kept",
                     "text_before": current, "candidates": names, "chosen_name": picked,
                     "model": qwen_client.MODEL_NAME, "qwen_duration_ms": elapsed_ms,
                     "reason": "catalog_and_span_match" if accepted else "unknown_or_insufficient_evidence"}
            if accepted:
                _, start, end, product, core = selected
                trace.update(span=current[start:end], span_start=start, span_end=end, replacement=core, sku=product["sku"])
                current = current[:start] + core + current[end:]
                trace["text_after"] = current
            decisions.append(trace)
    for term, pattern, context in _TERM_PATTERNS:
        if calls >= 2:
            break
        if re.search(rf"\b{term}\b", current, re.I) or not context.search(current):
            continue
        match = pattern.search(current)
        if not match:
            continue
        started = perf_counter()
        picked = qwen_client.choose(current, [term, "UNKNOWN"])
        calls += 1
        elapsed_ms = round((perf_counter() - started) * 1000, 1)
        accepted = picked == term
        trace = {"kind": "term", "status": "accepted" if accepted else "kept",
                 "text_before": current, "span": match.group(), "replacement": term,
                 "model": qwen_client.MODEL_NAME, "qwen_duration_ms": elapsed_ms,
                 "reason": "bounded_term_choice" if accepted else "unknown_or_invalid_choice"}
        if accepted:
            current = current[:match.start()] + term + current[match.end():]
            trace["text_after"] = current
        decisions.append(trace)
    return current, decisions


def correct_dialogue(dialogue: dict, products: tuple[dict, ...]) -> None:
    """Mutate only normalized text; preserve raw_text and raw_full_text."""
    for turn in dialogue["turns"]:
        corrected, decisions = correct_turn(turn["text"], products)
        turn["text"] = corrected
        if decisions:
            turn["asr_corrections"] = decisions
    dialogue["text"] = dialogue["full_text"] = " ".join(turn["text"] for turn in dialogue["turns"])
