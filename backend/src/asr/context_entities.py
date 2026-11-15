"""Product/price evidence across ASR turns; never use reference labels or catalog prices."""
import copy
import re
from src.asr.corrections.engine import _plain
from src.asr.entity_extraction import extract_turn_entities, _catalog_skus, _money_mentions, _money_role

CONTEXT_FIELDS = (
    'sku', 'order_id', 'in_stock', 'exchange_fee_vnd', 'return_days', 'room_area_m2',
    'budget_vnd', 'warranty_months', 'delivery_days', 'size_old', 'size_new', 'payment',
    'color', 'has_children', 'competitor_price_vnd', 'min_free_ship_vnd', 'bulky_fee_vnd',
)


def enrich_contextual_entities(dialogue: dict, products: tuple[dict, ...],
                               call_date: str | None = None) -> dict:
    """Resolve bounded model references and retain evidence for each quoted amount.

    Explicitly named products override an earlier question. A later generic price
    or competitor quote cannot win merely because it occurs more often.
    """
    enriched = copy.deepcopy(dialogue)
    result = copy.deepcopy(enriched['entities'])
    money_evidence = []
    seen = set()
    price_links = []
    last_explicit_sku = None
    pending_price_sku = None
    for turn in enriched['turns']:
        text = turn['text']
        raw = turn.get('raw_text', text)
        entities, _ = extract_turn_entities(text, raw, call_date, products=products)
        raw_entities, _ = extract_turn_entities(raw, raw, call_date, products=products)
        for key, value in raw_entities.items():
            if key not in entities and key != 'sku':
                entities[key] = value
        skus = _catalog_skus(text, products)
        seen.update(skus)
        shorthand = re.search('\\b(?:mau|ban|dong|loai)\\s+(x|ich|y|wai|mini|pro)\\b', _plain(text), re.I)
        if shorthand and not skus:
            suffix = {'ich': 'x', 'wai': 'y'}.get(shorthand.group(1).lower(), shorthand.group(1).lower())
            families = []
            for product in products:
                if product['sku'] in seen and re.search('\\b(?:x|y|mini|pro)$', product['name'], re.I):
                    families.append(re.sub('\\s+(?:x|y|mini|pro)$', '', product['name'], flags=re.I).lower())
            candidates = [product['sku'] for product in products
                          if any(product['name'].lower() == family + ' ' + suffix
                                 for family in families)]
            if len(set(candidates)) == 1:
                entities['sku'] = candidates[0]
                skus = [candidates[0]]
                seen.add(candidates[0])
        if len(skus) == 1:
            entities['sku'] = skus[0]
            last_explicit_sku = skus[0]
        if turn.get('speaker') == 'C':
            pending_price_sku = None
        if turn.get('speaker') == 'C' and len(skus) == 1 and re.search('\\b(?:bao nhieu|gia)\\b', _plain(text)):
            pending_price_sku = skus[0]
        sku = entities.get('sku')
        if not sku and turn.get('speaker') == 'A' and (not skus):
            sku = pending_price_sku
        if not sku and re.search('\\b(?:mẫu|máy|sản phẩm|đôi|áo)\\s+này\\b', text):
            sku = last_explicit_sku
        money_sources = [(text, x) for x in _money_mentions(text)]
        money_sources += [(raw, x) for x in _money_mentions(raw) if x[2] not in {m[1][2] for m in money_sources}]
        for source, (start, end, value) in money_sources:
            role, _ = _money_role(source, start)
            money_evidence.append({
                'turn_idx': turn['idx'], 'start': start, 'end': end, 'value': value,
                'role': role, 'sku': sku if role == 'price_vnd' else None,
                'source': 'raw_text' if source == raw and raw != text else 'text',
            })
            if role == 'price_vnd' and sku:
                price_links.append((turn['idx'], sku, value))
        if turn.get('speaker') != 'A':
            entities.pop('in_stock', None)
            entities.pop('exchange_fee_vnd', None)
        if turn.get('speaker') == 'A' and re.search('\\b(?:còn hàng|có sẵn hàng)\\s*(?:ạ|nhé|nha|rồi)\\b', text, re.I):
            entities['in_stock'] = True
        if turn.get('speaker') == 'A' and re.search('\\b(?:hết hàng|không còn hàng)\\b', text, re.I):
            entities['in_stock'] = False
        if turn.get('speaker') == 'A' and re.search('\\bđổi\\b.{0,40}?\\b(?:miễn phí|không mất phí|không thu phí)\\b', text, re.I) and (not re.search('\\b(?:miễn phí|không mất phí|không thu phí)\\s+không\\b', text, re.I)):
            entities['exchange_fee_vnd'] = 0
        order = re.search('\\b(?:mã đơn|đơn(?: hàng)?)\\b.{0,35}?\\b(?:od|ô đê|ôđê)\\s*([0-9][0-9\\s]{3,12})\\b', text, re.I)
        if order:
            digits = re.sub('\\s', '', order.group(1))
            if 4 <= len(digits) <= 10:
                entities['order_id'] = 'OD' + digits
        if re.search('\\b(?:đổi trả|hoàn trả)\\b', text, re.I):
            m = re.search('\\b(?:đổi trả|hoàn trả)\\b.{0,30}?\\b(\\d{1,2})\\s+ngày\\b', text, re.I)
            if m:
                entities['return_days'] = int(m.group(1))
        turn['entities'] = entities
        if turn.get('speaker') == 'A':
            pending_price_sku = None
    for key in ('in_stock', 'exchange_fee_vnd'):
        result.pop(key, None)
    for key in CONTEXT_FIELDS:
        values = [turn['entities'][key] for turn in enriched['turns'] if key in turn['entities']]
        if key == 'order_id' and len(set(values)) > 1:
            result.pop(key, None)
        elif values:
            result[key] = values[-1]
    selected = result.get('sku')
    linked = [(idx, value) for idx, sku, value in price_links if sku == selected]
    if selected and linked:
        chosen = sorted(linked)[-1]
        result['price_vnd'] = chosen[1]
    enriched['entities'] = result
    enriched['entity_relation_evidence'] = money_evidence
    return enriched
