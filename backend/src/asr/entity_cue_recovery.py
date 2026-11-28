"""Bounded cue recovery for entity extraction; never rewrite transcript.

T1 retains its registered dev cue; T4 adds owner-registered contextual rules.
No call IDs, ground-truth labels, catalog prices or expected values belong here.
"""
from __future__ import annotations

import re
import unicodedata

from .corrections.engine import _plain
from .entity_extraction import _NUMBER, _number


CUE_RULES = (
    {
        "id": "return_days.return_dase.v1",
        "canonical": ("return", "days"),
        "heard": ("return", "dase"),
        "field": "return_days",
    },
)


def recover_entity_cues(turn: dict, previous: dict, entities: dict) -> list[dict]:
    """Fill a missing value using one changed cue token plus explicit context.

    The existing conversation aggregator consumes the result unchanged. A known
    value, conflicting unit, uncertain speaker or question is not repaired.
    """
    if turn.get("speaker") != "A" or previous.get("speaker") != "C":
        return []
    if entities.get("return_days") is not None or entities.get("delivery_days") is not None:
        return []
    prior = _plain(previous.get("text", ""))
    if not (re.search(r"\b(?:doi tra|hoan tra)\b", prior)
            and re.search(r"\b(?:bao lau|bao nhieu|may ngay)\b", prior)):
        return []

    text = unicodedata.normalize("NFC", turn.get("text", ""))
    plain = _plain(text)
    if "?" in text or re.search(r"\b(?:bao lau|bao nhieu|may ngay)\b", plain):
        return []
    evidence = []
    for rule in CUE_RULES:
        canonical, heard = rule["canonical"], rule["heard"]
        assert len(canonical) == len(heard)
        assert sum(a != b for a, b in zip(canonical, heard)) == 1
        cue = r"\b" + r"\s+".join(map(re.escape, heard)) + r"\b"
        if not re.search(cue, plain):
            continue
        if re.search(r"\b(?:khong|chua)\b.*?" + cue, plain):
            continue
        # Parse the existing number grammar on the original accented text.
        # "của ... là N" binds the cue to an assertion about the subject.
        pattern = cue + rf"\s+c[ủu]a\b.+?\bl[àa]\s+({_NUMBER})\b"
        matches = list(re.finditer(pattern, text, re.I))
        if len(matches) != 1:
            continue
        value = _number(matches[0].group(1))
        if not isinstance(value, int) or value <= 0:
            continue
        entities[rule["field"]] = value
        evidence.append({
            "rule_id": rule["id"], "field": rule["field"], "value": value,
            "canonical_cue": " ".join(canonical), "heard_cue": " ".join(heard),
            "previous_turn_idx": previous.get("idx"),
            "previous_text": previous.get("text", ""), "evidence_text": text,
        })
    return evidence


def _fold(text: str) -> str:
    """Accent folding without changing token boundaries or number positions."""
    text = unicodedata.normalize('NFC', text).lower().replace('đ', 'd')
    return ''.join(c for c in unicodedata.normalize('NFD', text)
                   if unicodedata.category(c) != 'Mn')


def _one_edit(left: str, right: str) -> bool:
    """At most one character edit on ONE keyword, never the whole sentence."""
    if abs(len(left) - len(right)) > 1:
        return False
    if len(left) == len(right):
        return sum(a != b for a, b in zip(left, right)) <= 1
    short, long = sorted((left, right), key=len)
    return any(long[:i] + long[i + 1:] == short for i in range(len(long)))


def recover_t4_entities(turn: dict, history: list[dict], entities: dict) -> list[dict]:
    """Contextual T4 rules. Values come only from this utterance, not a catalog.

    history contains earlier turns only. The preceding AGENT can be separated
    from this reply by a customer acknowledgement. Missing roles abstain.
    """
    text = unicodedata.normalize('NFC', turn.get('text', ''))
    plain = _fold(text)
    number = _fold(_NUMBER)
    evidence = []

    def record(rule, field, value, span, removed=None):
        before = entities.get(field)
        entities[field] = value
        evidence.append(dict(rule_id=rule, field=field, value=value, before=before,
                             evidence_text=text, source_start=span[0], source_end=span[1],
                             removed=removed or {}))

    # A spoken OD prefix needs an explicit order cue in the same clause.
    if entities.get('order_id') is None:
        pattern = rf'\b(?:ma\s+don|don)\b[^,.!?;]{{0,35}}?\b(?:o\s+de|o\s+d|au\s+de)\s+({number})\b'
        matches = list(re.finditer(pattern, plain))
        if len(matches) == 1 and '?' not in text:
            m = matches[0]
            value = _number(text[m.start(1):m.end(1)])
            if isinstance(value, int) and 1000 <= value <= 9_999_999_999:
                removed = {}
                if entities.get('unclassified_money') == value:
                    removed['unclassified_money'] = entities.pop('unclassified_money')
                record('T4.order_id', 'order_id', 'OD' + str(value), m.span(1), removed)

    # Match the numeric occurrence as well as its value when correcting a
    # delivery regex that accidentally crossed the misspelled return cue.
    if entities.get('return_days') is None and '?' not in text:
        pattern = rf'\b([a-z]+)\s+tra\s+(?:trong\s+)?({number})\s+ngay\b'
        matches = [m for m in re.finditer(pattern, plain) if _one_edit(m.group(1), 'doi')]
        if len(matches) == 1:
            m = matches[0]
            negated = re.search(r'\b(?:khong|chua)\s+(?:duoc\s+)?$', plain[:m.start()])
            value = _number(text[m.start(2):m.end(2)])
            if not negated and isinstance(value, int) and value > 0:
                delivery = list(re.finditer(
                    rf'\b(?:giao|vận\s+chuyển)(?:(?!đổi\s+trả)[^,.]){{0,65}}?({_NUMBER})\s+ngày\b',
                    text, re.I))
                removed = {}
                if (delivery and delivery[-1].span(1) == m.span(2)
                        and entities.get('delivery_days') == value):
                    removed['delivery_days'] = entities.pop('delivery_days')
                record('T4.return_days', 'return_days', value, m.span(2), removed)

    if turn.get('speaker') != 'A':
        return evidence
    # Size context is established by earlier/current evidence, not by the word
    # 'free' alone (shipping and installation can also be free).
    size_context = any(
        any(t.get('entities', {}).get(k) is not None for k in ('size_old', 'size_new'))
        or any(_one_edit(m.group(1), 'doi') for m in re.finditer(
            r'\b([a-z]+)\s+(?:size|sai|xay)\b', _fold(t.get('text', ''))))
        for t in history + [dict(turn, entities=entities)])
    if entities.get('exchange_fee_vnd') is None and size_context and '?' not in text:
        free = re.search(r'\bmien phi\b', plain)
        if free:
            clause = re.split(r'[.!?;]', plain[:free.start()])[-1]
            explicit = (re.match(r'\s+hoan toan\b', plain[free.end():])
                        or any(_one_edit(word, 'doi') for word in re.findall(r'\b[a-z]+\b', clause)))
            negated = (re.search(r'\b(?:khong|chua)\s+(?:duoc\s+)?$', plain[:free.start()])
                       or re.match(r'\s+khong\b', plain[free.end():]))
            if explicit and not negated:
                record('T4.exchange_fee', 'exchange_fee_vnd', 0, free.span())

    return evidence
