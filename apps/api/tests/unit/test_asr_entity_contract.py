"""Entity fixes with paraphrases and negatives independent of BTC call IDs."""
from copy import deepcopy

import pytest

from vectoriis.modules.speech.entity_extraction import attach_entities, extract_turn_entities

PRODUCTS = ({"sku": "ONE", "name": "Alpha X"},
            {"sku": "TWO", "name": "Alpha Y"})


def dialogue(*rows):
    return {"turns": [{"idx": i, "speaker": role, "text": text, "raw_text": text}
                      for i, (role, text) in enumerate(rows, 1)]}


@pytest.mark.parametrize("question", ["Mẫu X thì bao nhiêu?", "Alpha X giá thế nào?",
                                      "Alpha X mấy tiền?"])
@pytest.mark.parametrize("unknown", [False, True])
def test_price_answer_links_to_requested_product(question, unknown):
    rows = [("A", "Alpha Y giá sáu triệu đồng."), ("C", question)]
    if unknown:
        rows.append((None, "không"))
    rows.append(("A", "Dạ là bốn triệu ba trăm nghìn ạ."))
    d = dialogue(*rows)
    original = deepcopy(d)
    attach_entities(d, products=PRODUCTS)
    assert d["entities"]["sku"] == "ONE"
    assert d["entities"]["price_vnd"] == 4300000
    assert d["turns"][-1]["entities"]["sku"] == "ONE"
    assert d["entity_relation_evidence"][-1]["sku"] == "ONE"
    assert [t["raw_text"] for t in d["turns"]] == [t["raw_text"] for t in original["turns"]]


@pytest.mark.parametrize("question", ["Alpha X nặng bao nhiêu?", "Phí giao Alpha X bao nhiêu?",
                                      "Alpha X bảo hành bao nhiêu tháng?"])
def test_quantity_or_fee_question_does_not_create_sale_price(question):
    d = dialogue(("C", question), ("A", "Hai trăm nghìn đồng ạ."))
    attach_entities(d, products=PRODUCTS)
    assert "price_vnd" not in d["entities"]


def test_pending_question_expires_and_other_product_price_is_not_reused():
    d = dialogue(("A", "Alpha Y giá sáu triệu đồng."), ("C", "Alpha X bao nhiêu?"),
                 (None, "ừ"), (None, "vâng"), ("A", "Bốn triệu đồng ạ."))
    attach_entities(d, products=PRODUCTS)
    assert "price_vnd" not in d["entities"]


@pytest.mark.parametrize("person,expected", [("ông xã", "can hoi chong"),
    ("chồng", "can hoi chong"), ("vợ", "can hoi vo"),
    ("bà xã", "can hoi vo"), ("người nhà", "can hoi nguoi nha")])
def test_specific_family_blocker(person, expected):
    e, _ = extract_turn_entities(f"Để em hỏi {person} rồi báo lại.", products=())
    assert e["blocker"] == expected


def test_price_comparison_label_and_unrelated_husband_mention():
    assert extract_turn_entities("Tôi đang so sánh giá.", products=())[0]["blocker"] == "so sanh gia"
    assert "blocker" not in extract_turn_entities("Chồng tôi đã đồng ý mua.", products=())[0]


def test_expiry_requires_year_evidence_and_accepts_explicit_year():
    text = "Ưu đãi đến hết ngày mười hai tháng chín."
    e, _ = extract_turn_entities(text, products=())
    assert "promo_expiry" not in e
    assert e["promo_expiry_partial"] == "--09-12"
    assert extract_turn_entities(text, call_date="2028-09-01", products=())[0]["promo_expiry"] == "2028-09-12"
    explicit = "Ưu đãi đến hết ngày mười hai tháng chín năm hai nghìn không trăm hai mươi tám."
    assert extract_turn_entities(explicit, products=())[0]["promo_expiry"] == "2028-09-12"
    assert "promo_expiry" not in extract_turn_entities(
        "Ưu đãi đến hết ngày ba mươi mốt tháng hai.", call_date="2028-02-01", products=())[0]


def test_old_size_and_new_size_remain_distinct_in_readback():
    d = dialogue(("C", "Tôi mới nhận giày size ba mươi tám nhưng hơi chật."),
                 ("A", "Đôi size ba mươi tám anh muốn đổi sang size ba mươi chín đúng không?"))
    attach_entities(d, products=())
    assert d["entities"]["size_old"] == 38
    assert d["entities"]["size_new"] == 39
    assert d["turns"][1]["entities"]["size_old"] == 38
    assert "size_old" not in extract_turn_entities("Shop có size 38 không?", products=())[0]


@pytest.mark.parametrize("recorded_at", [None, "2028-09-01T10:00:00+07:00"])
def test_recording_date_is_used_only_when_explicit(recorded_at, asr_catalog):
    from vectoriis.modules.speech.pipeline import finalize_segments

    result = finalize_segments(
        [{"text": "Khuyến mãi đến hết ngày mười hai tháng chín.", "speaker": "A"}],
        "date-contract", 1.0, 0.1, recorded_at,
    )
    if recorded_at is None:
        assert "recorded_at" not in result
        assert "call_date" not in result
        assert "promo_expiry" not in result["entities"]
        assert result["entities"]["promo_expiry_partial"] == "--09-12"
    else:
        assert result["recorded_at"] == recorded_at
        assert result["call_date"] == "2028-09-01"
        assert result["entities"]["promo_expiry"] == "2028-09-12"


@pytest.mark.parametrize('confirmation', [
    'Em xác nhận lại một máy Alpha X bốn triệu sáu trăm nghìn đồng, giao về địa chỉ cũ.',
    'Em chốt đơn một máy này bốn triệu sáu trăm nghìn đồng nhé.',
])
def test_confirmation_amount_is_price_with_product_evidence(confirmation):
    d = dialogue(('C', 'Cho tôi mua Alpha X.'), ('A', confirmation))
    original = deepcopy(d)
    attach_entities(d, products=PRODUCTS)
    assert d['turns'][1]['entities']['price_vnd'] == 4600000
    assert d['turns'][1]['entities']['sku'] == 'ONE'
    assert any(e.get('inference') == 'order_confirmation' for e in d['entity_relation_evidence'])
    assert [t['raw_text'] for t in d['turns']] == [t['raw_text'] for t in original['turns']]


@pytest.mark.parametrize('text', [
    'Em xác nhận lại hai máy Alpha X tổng cộng mười triệu đồng.',
    'Em xác nhận lại một máy Alpha X tiền cọc năm trăm nghìn đồng.',
    'Em xác nhận lại một máy Alpha X phí giao hai trăm nghìn đồng.',
    'Em xác nhận lại một máy Alpha X tổng thanh toán năm triệu đồng.',
    'Em xác nhận lại một máy bốn triệu đồng.',
    'Em xác nhận lại một máy Alpha X hoặc Alpha Y bốn triệu đồng.',
])
def test_confirmation_does_not_guess_unit_price(text):
    d = dialogue(('A', text))
    attach_entities(d, products=PRODUCTS)
    assert 'price_vnd' not in d['turns'][0]['entities']


def test_confirmation_price_and_shipping_stay_separate():
    d = dialogue(('A', 'Em xác nhận lại một máy Alpha X bốn triệu đồng, phí giao hai trăm nghìn đồng.'))
    attach_entities(d, products=PRODUCTS)
    assert d['entities']['price_vnd'] == 4000000
    assert d['entities']['shipping_fee_vnd'] == 200000


@pytest.mark.parametrize('clause,key,value', [
    ('tổng cộng sáu triệu đồng', 'total_vnd', 6000000),
    ('tiền cọc năm trăm nghìn đồng', 'deposit_vnd', 500000),
    ('phí đổi hàng một trăm nghìn đồng', 'exchange_fee_vnd', 100000),
])
def test_other_confirmation_amounts_keep_their_roles(clause, key, value):
    d = dialogue(('A', f'Em xác nhận lại một máy Alpha X {clause}.'))
    attach_entities(d, products=PRODUCTS)
    assert d['entities'][key] == value
    assert 'price_vnd' not in d['entities']


def test_blocker_inheritance_has_customer_source_evidence():
    d = dialogue(('C', 'Alpha X bên kia giá rẻ hơn, tôi đang so sánh giá.'),
                 ('A', 'Bên em có bảo hành.'), ('C', 'Lắp đặt có mất phí không?'),
                 ('A', 'Miễn phí lắp đặt.'), ('C', 'Để tôi suy nghĩ thêm rồi báo lại.'))
    attach_entities(d, products=PRODUCTS)
    assert d['turns'][-1]['entities']['blocker'] == 'so sanh gia'
    evidence = next(e for e in d['entity_field_evidence']
                    if e['field'] == 'blocker' and e['turn_idx'] == 5)
    assert evidence['source'] == 'conversation_context'
    assert evidence['source_turn_idx'] == 1


@pytest.mark.parametrize('interruption,expected', [
    ('Tôi đồng ý mua, lên đơn nhé.', None),
    ('Cho hỏi Alpha Y có màu gì?', None),
    ('Chuyển chủ đề, hỏi chuyện khác.', None),
    ('Tôi chưa có tiền, chờ lương đã.', None),
    ('Để tôi hỏi vợ đã.', 'can hoi vo'),
])
def test_blocker_context_resets_or_updates(interruption, expected):
    d = dialogue(('C', 'Alpha X bên kia bán rẻ hơn.'), ('A', 'Em xin giải thích.'),
                 ('C', interruption), ('A', 'Dạ vâng.'), ('C', 'Để tôi cân nhắc thêm.'))
    attach_entities(d, products=PRODUCTS)
    assert d['turns'][-1]['entities'].get('blocker') == expected


def test_no_customer_blocker_is_created_from_agent_or_previous_call():
    d = dialogue(('A', 'Giá bên kia khác bên em.'), ('C', 'Để tôi cân nhắc thêm.'))
    attach_entities(d, products=PRODUCTS)
    assert 'blocker' not in d['entities']
    d = dialogue(('C', 'Để tôi cân nhắc thêm.'))
    attach_entities(d, products=PRODUCTS)
    assert 'blocker' not in d['entities']


def test_blocker_expires_after_unrelated_customer_turns():
    d = dialogue(('C', 'Alpha X bên kia rẻ hơn.'), ('C', 'Có màu trắng không?'),
                 ('C', 'Máy nặng mấy kg?'), ('C', 'Để tôi cân nhắc thêm.'))
    attach_entities(d, products=PRODUCTS)
    assert 'blocker' not in d['turns'][-1]['entities']


def test_blocker_expires_after_long_agent_monologue():
    d = dialogue(('C', 'Alpha X bên kia rẻ hơn.'), *[('A', 'Em giới thiệu thêm.')]*7,
                 ('C', 'Để tôi cân nhắc thêm.'))
    attach_entities(d, products=PRODUCTS)
    assert 'blocker' not in d['turns'][-1]['entities']
