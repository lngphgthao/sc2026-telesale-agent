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
    dated = extract_questions("Anh cho em biết anh đã ký nhận giày ngày nào để em cập nhật ạ?")
    assert "product_advised" not in {row["slot"] for row in dated}


def test_questions_are_not_spoken_price_claims_and_no_gift_is_not_an_active_promo():
    assert extract_claims("Giá là 5 triệu đúng không ạ?", []) == []
    assert extract_claims("Hiện tại cả 2 mẫu đều chưa có quà tặng kèm.", []) == []
    assert ("promo_active", False) in {(row["field"], row["value"]) for row in extract_claims("Chưa có khuyến mãi áp dụng.", [])}
    refusal = extract_claims("Hiện em chưa có chương trình giảm thêm nào ngoài giá đã báo, và em cũng không tự giảm giá ngoài chương trình ạ.", [])
    assert ("promo_active", False) not in {(row["field"], row["value"]) for row in refusal}
    stock = {(row["field"], row["value"]) for row in extract_claims(
        "Máy đang hết hàng. Nếu anh muốn dùng ngay thì bên em có Xiaomi Smart 4 Lite, đang còn hàng ạ.",
        [],
    )}
    assert ("in_stock", False) in stock and ("in_stock", True) not in stock
    lite = {(row["field"], row["value"]) for row in extract_claims(
        "Với phòng 35 m² và mức đó, anh tham khảo thêm Máy lọc không khí Xiaomi Smart 4 Lite đang còn hàng, giá 2.990.000đ. "
        "Còn Xiaomi Smart 4 Pro thì vẫn hết hàng, dự kiến về khoảng 19/10.",
        [],
    )}
    assert ("price_vnd", 2990000) not in lite and ("in_stock", True) not in lite
    assert ("in_stock", False) in lite


def test_negated_return_days_and_discount_amounts_are_not_the_stated_facts():
    returns = {(row["field"], row["value"]) for row in extract_claims(
        "Hiện chính sách đổi trả là trong vòng 7 ngày kể từ ngày nhận hàng, không phải 14 ngày.",
        [],
    )}
    assert ("return_days", 7) in returns
    assert ("return_days", 14) not in returns
    assert ("return_days", 14) not in {(row["field"], row["value"]) for row in extract_claims("Đổi trả không còn 14 ngày.", [])}
    kept = {(row["field"], row["value"]) for row in extract_claims("Đổi trả 7 ngày chứ không 14 ngày.", [])}
    assert ("return_days", 7) in kept and ("return_days", 14) not in kept
    prices = {(row["field"], row["value"]) for row in extract_claims(
        "Chương trình giảm 500.000 đồng hôm trước đã hết hiệu lực, nên hiện em chỉ áp được giá 4.890.000 đồng.",
        [],
    )}
    assert ("price_vnd", 4_890_000) in prices
    assert ("price_vnd", 500_000) not in prices
    sale = {(row["field"], row["value"]) for row in extract_claims("Đang giảm 500.000đ, giá còn 4.390.000đ.", [])}
    assert ("price_vnd", 4_390_000) in sale and ("price_vnd", 500_000) not in sale
    quoted = {(row["field"], row["value"]) for row in extract_claims(
        "Đôi RunLite 2 Pro hiện có giá 1.521.000đ (đã giảm 169.000đ từ giá gốc 1.690.000đ).",
        [],
    )}
    assert ("price_vnd", 1_521_000) in quoted
    assert ("list_price_vnd", 1_690_000) in quoted
    assert ("list_price_vnd", 1_521_000) not in quoted
    assert ("price_vnd", 169_000) not in quoted
    after_list = {(row["field"], row["value"]) for row in extract_claims(
        "Dạ từ giá gốc 1.690.000đ xuống còn 1.521.000đ.",
        [],
    )}
    assert ("list_price_vnd", 1_690_000) in after_list
    assert ("price_vnd", 1_521_000) in after_list
    assert ("list_price_vnd", 1_521_000) not in after_list
    selling = {(row["field"], row["value"]) for row in extract_claims(
        "Giá gốc 1.690.000đ, hiện bán 1.521.000đ.",
        [],
    )}
    assert selling == {("list_price_vnd", 1_690_000), ("price_vnd", 1_521_000)}
    limit = {(row["field"], row["value"]) for row in extract_claims(
        "Giá 5.490.000 đồng, thanh toán khi nhận hàng (COD), dưới hạn mức COD 10 triệu.",
        [],
    )}
    assert ("price_vnd", 5_490_000) in limit
    assert ("price_vnd", 10_000_000) not in limit
    stock = {(row["field"], row["value"]) for row in extract_claims(
        "Xiaomi 4 Pro đang tạm hết hàng. Nếu anh muốn dùng ngay, em gợi ý thêm mẫu khác đang có sẵn hàng.",
        [],
    )}
    assert ("in_stock", False) in stock
    assert ("in_stock", True) not in stock


def test_historical_numeric_paraphrases_and_boolean_usage_need_slot_evidence():
    brief = {"facts_available_for_trace": {"budget_vnd": 5_000_000, "room_area_m2": 25, "has_children": True}}
    assert extract_facts_used("Với ngân sách 5 triệu cho phòng 25m², nhà có bé nhỏ thì mẫu này phù hợp.", [], brief) == ["budget_vnd", "has_children", "room_area_m2"]
    assert extract_facts_used("Em kiểm tra mã SKU-25.", [{"args": {"in_stock": True}}], brief) == []
    assert extract_facts_used("Dạ", [{"args": {"min_room_area_m2": 25}}], brief) == ["room_area_m2"]


def _pairs(text):
    return {(row["field"], row["value"]) for row in extract_claims(text, [])}


def test_order_total_is_not_the_unit_price():
    rows = _pairs("Dạ em đã đặt xong áo size M, giá 690.000đ, phí vận chuyển 35.000đ, tổng cộng 725.000đ.")
    assert ("price_vnd", 690_000) in rows
    assert ("total_vnd", 725_000) in rows
    assert ("price_vnd", 725_000) not in rows and ("price_vnd", 35_000) not in rows


def test_budget_competitor_and_old_quotes_are_not_price_claims():
    assert not any(f == "price_vnd" for f, _ in _pairs("Em tìm được hai mẫu phù hợp tầm giá khoảng 8 triệu cho phòng 35 m²."))
    rival = _pairs("Giá hiện tại của AirPure Y là 5.200.000 đồng, cao hơn giá 4.500.000 đồng anh thấy bên Điện máy Xanh.")
    assert ("price_vnd", 5_200_000) in rival and ("price_vnd", 4_500_000) not in rival
    assert ("price_vnd", 4_390_000) not in _pairs("Giá 4.390.000 hôm trước có thể gắn với chương trình lúc đó.")
    assert ("price_vnd", 4_890_000) in _pairs("Giá 4.890.000 đồng bên em đang bán ạ.")


def test_unverified_sentences_and_extra_discount_refusals_make_no_claim():
    assert _pairs("Hệ thống đang gặp lỗi nên em chưa xác nhận được giá và tình trạng còn hàng ạ.") == set()
    refusal = _pairs("Còn việc giảm giá thêm ngoài các chương trình đang công bố thì em không tự quyết được ạ.")
    assert not any(f == "promo_active" for f, _ in refusal)


def test_facts_used_covers_codes_variants_orders_and_product_names():
    brief = {"facts_available_for_trace": {
        "blocker": "can_hoi_nguoi_nha", "objection": "dat_qua", "size": "M", "color": "navy",
        "variant_sku": "SKU-JK-WND-M-NAVY", "order": {"order_id": "OD403076"}, "product_advised": "SKU-AP-Y",
    }}
    text = "Dạ hôm trước chị cần hỏi ý kiến chồng, anh nhà đồng ý chưa ạ? Mẫu AirPure Y size M màu navy."
    calls = [{"name": "order.update", "args": {"order_id": "OD403076", "new_variant_sku": "SKU-JK-WND-XL-NAVY"}},
             {"name": "pricing.get_quote", "args": {"sku": "SKU-JK-WND-M-NAVY"}}]
    assert set(extract_facts_used(text, calls, brief)) == {"blocker", "size", "color", "variant_sku", "order_id", "product_advised"}
    assert "objection" in extract_facts_used("Em hiểu chị thấy giá cao hơn bên kia ạ.", [], brief)
