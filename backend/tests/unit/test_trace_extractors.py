from src.eval.trace_extractors import extract_claims, extract_facts_used, extract_questions


def test_questions_get_slot_and_type_without_social_questions():
    rows = extract_questions("Phòng mình khoảng bao nhiêu mét vuông ạ? Dạ em hỗ trợ mình nhé.")
    assert rows == [{"slot": "room_area_m2", "type": "open", "text": "Phòng mình khoảng bao nhiêu mét vuông ạ?"}]
    identity = extract_questions("Mình cho em xin tên và số điện thoại để hỗ trợ nhé ạ?")
    assert {row["slot"] for row in identity} == {"customer_name", "customer_phone"}


def test_claims_are_extracted_from_actual_spoken_content():
    rows = extract_claims(
        "Giá là 4,89 triệu đồng, bảo hành 2 năm và còn hàng ạ.",
        [{"name": "inventory.check", "args": {"sku": "SKU-X"}, "result": {"in_stock": True}}],
    )
    assert { (row["field"], row["value"]) for row in rows } == {
        ("price_vnd", 4_890_000), ("warranty_months", 24), ("in_stock", True)
    }


def test_promotion_claim_uses_only_the_spoken_code_and_status():
    rows = extract_claims("Mã GIFT-FILTER đang áp dụng và miễn phí ship ạ.", [])
    assert ("promo_GIFT-FILTER_active", True) in {(r["field"], r["value"]) for r in rows}
    assert ("freeship", True) in {(r["field"], r["value"]) for r in rows}


def test_facts_used_requires_value_in_spoken_reply_or_tool_args():
    brief = {"facts_available_for_trace": {"room_area_m2": 25, "budget_vnd": 5_000_000, "product_advised": [{"sku": "SKU-X", "name": "AirPure X"}]}}
    assert extract_facts_used("Em sẽ kiểm tra mẫu AirPure X cho phòng 25m2 ạ.", [], brief) == ["product_advised", "room_area_m2"]
    assert extract_facts_used("Dạ em hỗ trợ mình ạ.", [], brief) == []


def test_declarative_air_purifier_sentence_is_not_a_question():
    assert extract_questions("Chị ơi, cho phòng ngủ khoảng 25m2 bên em có 2 mẫu máy lọc không khí đang có sẵn.") == []
    rows = extract_questions("Chị muốn đặt mua mẫu nào ạ?")
    assert {row["slot"] for row in rows} == {"product_advised"}


def test_questions_are_not_spoken_price_claims_and_no_gift_is_not_an_active_promo():
    assert extract_claims("Giá là 5 triệu đúng không ạ?", []) == []
    assert extract_claims("Hiện tại cả 2 mẫu đều chưa có quà tặng kèm.", []) == []
    assert ("promo_active", False) in {(row["field"], row["value"]) for row in extract_claims("Chưa có khuyến mãi áp dụng.", [])}


def test_historical_numeric_paraphrases_and_boolean_usage_need_slot_evidence():
    brief = {"facts_available_for_trace": {"budget_vnd": 5_000_000, "room_area_m2": 25, "has_children": True}}
    assert extract_facts_used("Với ngân sách 5 triệu cho phòng 25m², nhà có bé nhỏ thì mẫu này phù hợp.", [], brief) == ["budget_vnd", "has_children", "room_area_m2"]
    assert extract_facts_used("Em kiểm tra mã SKU-25.", [{"args": {"in_stock": True}}], brief) == []
    assert extract_facts_used("Dạ", [{"args": {"min_room_area_m2": 25}}], brief) == ["room_area_m2"]
