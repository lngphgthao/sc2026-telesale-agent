"""Export spoken ASR evidence with current entities and bounded spelling fixes.

Usage: python -m vectoriis.modules.speech.btc_export --input hypotheses.json --output submission.json
This is a separate export step: it never changes the pipeline's display text.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
from pathlib import Path
import re

from .btc_spoken import normalize_spoken_text


STRING_FIELDS = {'phone', 'sku', 'order_id', 'size', 'blocker', 'promo_expiry', 'address'}
BOOL_FIELDS = {'in_stock', 'has_children'}
INTEGER_FIELDS = {'return_days', 'delivery_days', 'warranty_months', 'size_old', 'size_new'}


def _entities(value: dict, location: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f'{location}: entities must be an object')
    for key, item in value.items():
        if item is None:
            continue
        if not isinstance(item, (str, int, float, bool)):
            raise ValueError(f'{location}.{key}: entity must be a scalar, never a list/object')
        if isinstance(item, float) and not math.isfinite(item):
            raise ValueError(f'{location}.{key}: non-finite value')
        if key in STRING_FIELDS and not isinstance(item, str):
            raise ValueError(f'{location}.{key}: expected string; do not infer leading zeros')
        if key in BOOL_FIELDS and type(item) is not bool:
            raise ValueError(f'{location}.{key}: expected a JSON boolean')
        if (key in INTEGER_FIELDS or key.endswith('_vnd')) and type(item) is not int:
            raise ValueError(f'{location}.{key}: expected an integer')
        if key == 'phone' and not re.fullmatch(r'0\d{8,10}', item):
            raise ValueError(f'{location}.phone: expected digits with a preserved leading zero')
    return copy.deepcopy(value)


def _raw(value: dict, location: str) -> str:
    text = value.get('raw_text')
    if not isinstance(text, str):
        raise ValueError(f'{location}: raw_text is required; display text is not a safe substitute')
    if re.search(r'\d', text):
        raise ValueError(f'{location}: raw_text contains digits; spoken form needs explicit review')
    return text


def export_hypotheses(hypotheses: dict) -> dict:
    """Keep spoken words/entities, applying only registered spelling corrections.

    No catalog normalization or heuristic pronunciation reconstruction is used.
    Uncertain speaker roles remain null, never guessed to improve a score.
    """
    if not isinstance(hypotheses, dict):
        raise ValueError('Input must be an ID-keyed hypothesis object')
    result = {}
    for cid, h in hypotheses.items():
        if not isinstance(h, dict) or not isinstance(h.get('turns'), list):
            raise ValueError(f'{cid}: expected an object with turns')
        turns = []
        seen = set()
        for turn in h['turns']:
            idx = turn.get('idx')
            if type(idx) is not int or idx < 1 or idx in seen:
                raise ValueError(f'{cid}: duplicate or invalid idx')
            seen.add(idx)
            if turn.get('speaker') not in ('A', 'C', None):
                raise ValueError(f'{cid}/{idx}: invalid speaker')
            start, end = turn.get('start'), turn.get('end')
            if (type(start) not in (int, float) or type(end) not in (int, float)
                    or not math.isfinite(start) or not math.isfinite(end) or not 0 <= start <= end):
                raise ValueError(f'{cid}/{idx}: invalid timestamps')
            turns.append(dict(idx=idx, speaker=turn.get('speaker'), start=start, end=end,
                              text=_raw(turn, f'{cid}/{idx}'),
                              entities=_entities(turn.get('entities', {}), f'{cid}/{idx}')))
        text = _raw(h, cid)
        if ' '.join(text.split()) != ' '.join(t['text'] for t in turns).strip():
            # Do not quietly choose one of two inconsistent transcript sources.
            if ' '.join(text.split()) != ' '.join(' '.join(t['text'].split()) for t in turns):
                raise ValueError(f'{cid}: raw_text and turn raw_text disagree')
        changed = False
        for turn in turns:
            corrected = normalize_spoken_text(turn['text'])
            changed |= corrected != turn['text']
            turn['text'] = corrected
        if changed:
            text = ' '.join(turn['text'] for turn in turns)
        result[cid] = dict(text=text, entities=_entities(h.get('entities', {}), cid), turns=turns)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    source = json.loads(args.input.read_text(encoding='utf-8-sig'))
    exported = export_hypotheses(source)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(exported, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write('\n')


if __name__ == '__main__':
    main()
