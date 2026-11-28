"""Product/price evidence across ASR turns; never use reference labels or catalog prices."""
import copy
import re
from .build_turns import number_to_words
from src.asr.corrections.engine import _plain
from src.asr.entity_extraction import extract_turn_entities, _catalog_skus, _money_mentions, _money_role

CONTEXT_FIELDS = (
    'sku', 'order_id', 'in_stock', 'exchange_fee_vnd', 'return_days', 'room_area_m2',
    'budget_vnd', 'warranty_months', 'delivery_days', 'size_old', 'size_new', 'payment',
    'address', 'size', 'use_case', 'saving_vnd', 'volume_ml', 'stages', 'max_weight_kg',
    'gift', 'promo_code', 'material', 'features', 'successor_sku',
    'color', 'has_children', 'competitor_price_vnd', 'min_free_ship_vnd', 'bulky_fee_vnd',
)


def _asks_sale_price(text: str) -> bool:
    """A bare 'bao nhiêu' may ask price only after excluding other quantities."""
    plain = _plain(text)
    if re.search(r"\b(?:phi|can nang|nang|dien tich|bao hanh|giao hang|van chuyen|kich thuoc|so luong|may cai)\b", plain):
        return False
    return bool(re.search(r"\b(?:gia|bao nhieu tien|bao nhieu|may tien)\b", plain))


_CONFIRM_ORDER = re.compile(r"\b(?:xác nhận(?: lại)?|chốt đơn|đơn (?:của|cho) (?:anh|chị|mình))\b", re.I)
_ITEM_QUANTITY = re.compile(r"\b(một|hai|ba|bốn|năm|\d+)\s+(?:máy|cái|chiếc|đôi|áo|bộ|sản phẩm)\b", re.I)
_OTHER_MONEY = re.compile(r"\b(?:tổng(?: cộng| tiền| thanh toán)?|phí(?: giao| ship| vận chuyển| đổi hàng| đổi size)?|tiền cọc|đặt cọc|giảm giá|tiết kiệm)\b", re.I)


def extract_order_confirmation_price(text, start, skus, context_sku):
    """Bind only an adjacent amount for one item to an unambiguous product."""
    if not _CONFIRM_ORDER.search(text):
        return None
    sku = skus[0] if len(skus) == 1 else context_sku if not skus else None
    prefix = text[:start]
    items = list(_ITEM_QUANTITY.finditer(prefix))
    if not sku or len(items) != 1 or items[0].group(1).lower() not in {"một", "1"}:
        return None
    between = prefix[items[0].end():]
    if (len(between) > 70 or _OTHER_MONEY.search(between)
            or _money_mentions(between) or re.search(r"[.!?;]|\b(?:giao về|địa chỉ|thanh toán)\b", between, re.I)):
        return None
    return sku


def update_blocker_context(turn, entities, active, product_scope, position):
    """Keep customer-grounded blockers bounded to this call and product topic."""
    text = turn['text']
    if active and (active['product_scope'] != product_scope or position - active['position'] > 6):
        active = None
    if turn.get('speaker') != 'C':
        entities.pop('blocker', None)
        return active, None
    clear = re.search(
        r"\b(?:đồng ý mua|chốt đơn|lên đơn|lấy luôn|không mua|không lấy|không cần nữa|"
        r"không còn lăn tăn|giá (?:ổn|hợp lý)|chuyển chủ đề|chuyện khác|sản phẩm khác)\b", text, re.I)
    if clear:
        return None, None
    direct = entities.get('blocker')
    if direct:
        return dict(value=direct, source_turn_idx=turn['idx'], evidence_text=text,
                    product_scope=product_scope, position=position, customer_turns=0), None
    if active:
        active = {**active, 'customer_turns': active['customer_turns'] + 1}
        # A new unresolved reason invalidates the old reason even if no label exists for it.
        if active['customer_turns'] > 2 or re.search(
                r"\b(?:vì|bởi vì|lý do|lo|ngại|chờ lương|chưa có tiền|không đủ tiền)\b", text, re.I):
            active = None
    if active and re.search(r"\b(?:cân nhắc thêm|suy nghĩ thêm|đắn đo thêm)\b", text, re.I):
        entities['blocker'] = active['value']
        return active, {'source_turn_idx': active['source_turn_idx'],
                        'source_evidence_text': active['evidence_text'], 'source': 'conversation_context'}
    return active, None


def enrich_contextual_entities(dialogue: dict, products: tuple[dict, ...],
                               call_date: str | None = None) -> dict:
    """Resolve bounded model references and retain evidence for each quoted amount.

    Explicitly named products override an earlier question. A later generic price
    or competitor quote cannot win merely because it occurs more often.
    """
    enriched = copy.deepcopy(dialogue)
    result = {}
    money_evidence = []
    field_evidence = []
    warnings = []
    seen = set()
    price_links = []
    last_explicit_sku = None
    pending_price_sku = None
    pending_price_position = -10
    product_scope = None
    product_position = -10
    active_blocker = None
    previous_text = ''
    for position, turn in enumerate(enriched['turns']):
        text = turn['text']
        raw = turn.get('raw_text', text)
        entities, _ = extract_turn_entities(text, raw, call_date, products=products)
        raw_entities, _ = extract_turn_entities(raw, raw, call_date, products=products)
        for key, value in raw_entities.items():
            if key not in entities and key != 'sku':
                entities[key] = value
        if turn.get("speaker") == "C" and re.search(r"ngân sách|tài chính", previous_text, re.I):
            amounts = _money_mentions(text)
            if len(amounts) == 1:
                entities["budget_vnd"] = amounts[0][2]
                entities.pop("price_vnd", None)

        # Interpret only an immediately preceding explicit question and its unit.
        from .entity_extraction import _NUMBER, _number
        for field, cue, unit in (
            ("warranty_months", r"bảo hành", "tháng"),
            ("return_days", r"đổi trả|hoàn trả", "ngày"),
        ):
            if re.search(cue, previous_text, re.I) and re.search(r"bao lâu|bao nhiêu|mấy", previous_text, re.I):
                answers = list(re.finditer(rf"\b({_NUMBER})\s+{unit}\b", text, re.I))
                if len(answers) == 1:
                    value = _number(answers[0].group(1))
                    if value is not None:
                        entities.setdefault(field, value)
        if "phone" not in entities and re.search(r"(?:số điện thoại|sđt|số liên (?:hệ|lạc))", previous_text, re.I):
            digit_words = {"không":"0", "hông":"0", "hồng":"0", "một":"1", "hai":"2", "ba":"3", "bốn":"4",
                           "năm":"5", "sáu":"6", "bảy":"7", "tám":"8", "chín":"9"}
            pattern = r"\b(?:" + "|".join(digit_words) + r"|\d)(?:\s+(?:" + "|".join(digit_words) + r"|\d)){7,}\b"
            candidates = set()
            for match in re.finditer(pattern, raw, re.I):
                digits = "".join(digit_words.get(t, t) for t in match.group().lower().split())
                if len(digits) == 10 and digits.startswith("0"):
                    candidates.add(digits)
            if len(candidates) == 1:
                entities["phone"] = candidates.pop()
        prior_text = previous_text
        previous_text = text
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
            product_scope = skus[0]
            product_position = position
        elif len(skus) > 1:
            product_scope = None
        active_blocker, blocker_evidence = update_blocker_context(
            turn, entities, active_blocker, product_scope, position)
        if turn.get('speaker') == 'C':
            pending_price_sku = None
        if turn.get('speaker') == 'C' and len(skus) == 1 and _asks_sale_price(text):
            pending_price_sku = skus[0]
            pending_price_position = position
        if position - pending_price_position > 2 or (skus and pending_price_sku not in skus):
            pending_price_sku = None
        sku = entities.get('sku')
        if not sku and turn.get('speaker') == 'A' and (not skus):
            sku = pending_price_sku
        if not sku and re.search('\\b(?:mẫu|máy|sản phẩm|đôi|áo)\\s+này\\b', text):
            sku = last_explicit_sku
        money_sources = [(text, x) for x in _money_mentions(text)]
        money_sources += [(raw, x) for x in _money_mentions(raw)] if raw != text else []
        for source, (start, end, value) in money_sources:
            role, _ = _money_role(source, start)
            origin = None
            if turn.get('speaker') == 'A' and _CONFIRM_ORDER.search(source):
                # Total payments and deposits must not become unit prices via the generic extractor.
                cues = list(_OTHER_MONEY.finditer(source[:start]))
                tail = source[cues[-1].end():start] if cues else None
                if tail is not None and len(tail) < 35 and not _money_mentions(tail):
                    cue = cues[-1].group().lower()
                    if cue.startswith('tổng'):
                        role = 'total_vnd'
                    elif cue in {'tiền cọc', 'đặt cọc'}:
                        role = 'deposit_vnd'
                    elif cue.startswith('phí'):
                        role = ('exchange_fee_vnd' if cue.startswith('phí đổi') else
                                'shipping_fee_vnd' if cue != 'phí' else 'fee_vnd')
                    if role != 'price_vnd':
                        entities[role] = value
                        if entities.get('price_vnd') == value:
                            entities.pop('price_vnd', None)
                if role == 'unclassified_money':
                    confirmed_sku = extract_order_confirmation_price(
                        source, start, skus, product_scope if position - product_position <= 6 else None)
                    if confirmed_sku:
                        sku, role, origin = confirmed_sku, 'price_vnd', 'order_confirmation'
                        entities[role] = value
            # A single amount in a direct answer inherits only the preceding question.
            if role == 'unclassified_money':
                if (turn.get('speaker') == 'A'
                        and (pending_price_sku or _asks_sale_price(prior_text))
                        and len({amount for _, _, amount in _money_mentions(source)}) == 1):
                    role = 'price_vnd'
                    entities[role] = value
                elif turn.get('speaker') == 'C' and re.search(r'ngân sách|tài chính', prior_text, re.I):
                    role = 'budget_vnd'
                    entities[role] = value
            if (role == 'unclassified_money' and turn.get('speaker') == 'A'
                    and re.search(r'em tư vấn|giới thiệu|đề xuất', source[:start], re.I)
                    and re.search(r'\b(?:ra|xá|dám)\s*$', source[:start], re.I)
                    and re.match(r'\s+đồng\b', source[end:], re.I)):
                role = 'price_vnd'
                entities[role] = value
            money_evidence.append({
                'turn_idx': turn['idx'], 'start': start, 'end': end, 'value': value,
                'role': role, 'sku': sku if role == 'price_vnd' else None,
                'evidence_text': source[start:end], 'context': source[max(0, start-75):end],
                'source': 'raw_text' if source == raw and raw != text else 'text',
                **({'inference': origin} if origin else {}),
            })
            if role == 'price_vnd' and sku:
                price_links.append((turn['idx'], sku, value))
                entities.setdefault('sku', sku)
        # A readback of an already established old size may omit its original cue.
        previous = enriched['turns'][position - 1] if position else {}
        if (turn.get('speaker') == 'A' and 'size_old' not in entities
                and previous.get('speaker') == 'C'
                and 'size_old' in previous.get('entities', {})):
            old = previous['entities']['size_old']
            if re.search(rf"\b{old}\b", text) or re.search(
                    rf"\b{re.escape(number_to_words(old))}\b", text, re.I):
                entities['size_old'] = old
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
        digit = r"(?:không|hông|hồng|một|mốt|hai|ba|bốn|tư|năm|lăm|sáu|bảy|tám|chín|\d+)"
        if "phone" not in entities and re.search(rf"\b(?:số|điện thoại|sđt)\b.*?{digit}(?:\s+{digit}){{6,}}\b", raw, re.I):
            turn["entity_warnings"] = [{"field": "phone", "status": "needs_confirmation",
                                       "reason": "no_unique_complete_phone_in_raw"}]
        # Contextual cue recovery never rewrites transcript, roles or timing.
        # The conversation aggregator below consumes the supported values.
        from .entity_cue_recovery import recover_entity_cues, recover_t4_entities
        cue_evidence = recover_entity_cues(turn, previous, entities)
        cue_evidence += recover_t4_entities(turn, enriched['turns'][:position], entities)
        if cue_evidence:
            turn['entity_cue_recovery_evidence'] = cue_evidence
            for event in cue_evidence:
                if event['rule_id'] == 'T4.order_id':
                    for item in money_evidence:
                        if (item['turn_idx'] == turn['idx'] and item['role'] == 'unclassified_money'
                                and item['value'] == int(event['value'][2:])
                                and item['source'] == 'text'
                                and (item['start'], item['end']) == (event['source_start'], event['source_end'])):
                            item['role'] = 'order_id'
                            item['inference'] = 'T4.order_id'
        for field, value in entities.items():
            field_evidence.append({"field": field, "value": value, "turn_idx": turn["idx"],
                                   "speaker": turn.get("speaker"), "evidence_text": text,
                                   "source": "contextual_extraction",
                                   **(blocker_evidence if field == 'blocker' and blocker_evidence else {})})
        turn['entities'] = entities
        if turn.get('speaker') == 'A':
            pending_price_sku = None
    for key in ('in_stock', 'exchange_fee_vnd'):
        result.pop(key, None)
    for key in set(CONTEXT_FIELDS) | {k for t in enriched['turns'] for k in t['entities']}:
        values = [turn['entities'][key] for turn in enriched['turns'] if key in turn['entities']]
        if key in {'order_id', 'phone'} and len(set(values)) > 1:
            result.pop(key, None)
        elif key == 'address' and values:
            customer = [t['entities'][key] for t in enriched['turns']
                        if key in t['entities'] and t.get('speaker') == 'C']
            def address_key(value):
                return re.sub(r"\b(?:đường|phố)\b|\W", "", value.casefold())
            keys = {address_key(v) for v in values}
            if len(keys) == 1:
                # Prefer the explicit street marker only when mentions agree.
                result[key] = max(values, key=lambda v: (bool(re.search(r"\b(?:đường|phố)\b", v, re.I)), len(v)))
            else:
                warnings.append({"field": key, "status": "needs_confirmation",
                                 "reason": "conflicting_address_mentions", "values": values})
        elif values:
            result[key] = values[-1]
    requested = [t["entities"]["size_new"] for t in enriched["turns"]
                 if t.get("speaker") == "C" and "size_new" in t["entities"]]
    if requested:
        result["size_new"] = requested[-1]
        result["size"] = str(requested[-1])
    for key in ("phone", "price_vnd", "promo_expiry", "blocker"):
        values = [t["entities"][key] for t in enriched["turns"] if key in t["entities"]]
        if values and (key != "phone" or len(set(values)) == 1):
            result[key] = values[-1]
    selected = result.get('sku')
    linked = [(idx, value) for idx, sku, value in price_links if sku == selected]
    if selected and linked:
        chosen = sorted(linked)[-1]
        result['price_vnd'] = chosen[1]
    elif selected and price_links:
        result.pop('price_vnd', None)
    phones = {t['entities']['phone'] for t in enriched['turns'] if 'phone' in t['entities']}
    if len(phones) > 1:
        enriched['entity_warnings'] = [{'field':'phone','status':'needs_confirmation',
                                       'reason':'conflicting_phone_mentions'}]
    if warnings:
        enriched.setdefault("entity_warnings", []).extend(warnings)
    enriched["entity_field_evidence"] = field_evidence
    enriched['entities'] = result
    enriched['entity_relation_evidence'] = money_evidence
    return enriched
