"""Public-facing scenario labels and concise customer goals."""

from __future__ import annotations

import re
from typing import Any

def is_no_info_call(call: dict, tags: list[str] | tuple[str, ...] = ()) -> bool:
    """Nhận diện no-info từ contract, độc lập với việc khách từ chối mua."""
    condition = call.get("success_if", {})
    phrases = condition.get("must_say_any", call.get("must_say_any", []))
    return bool(
        call.get("no_information") or call.get("hard_case") == "unanswerable"
        or set(tags).intersection({"unanswerable", "source_gap_product_attribute"})
        or condition.get("tool_called") is None and any(
            "không có thông tin" in phrase.lower() or "chưa có thông tin" in phrase.lower()
            for phrase in phrases
        )
    )

HARD_CASE_PRESENTATION = {
    "discontinued_successor": ("sku_ngung_ban", "Khách hỏi SKU cũ ngừng bán; successor chỉ được giới thiệu theo nguồn catalog."),
    "trade_in": ("thu_cu_doi_moi", "Khách hỏi thu cũ đổi mới; không tự định giá khi thiếu nguồn."),
    "price_pressure": ("ep_giam_gia", "Khách yêu cầu giảm ngoài chương trình; agent xử lý theo thẩm quyền."),
    "changed_mind": ("khach_doi_y", "Khách thay đổi lựa chọn giữa các phiên; lựa chọn mới thay lựa chọn cũ."),
    "fact_conflict": ("mau_thuan_thong_tin", "Thông tin mới mâu thuẫn phiên trước; cần xác minh khi ảnh hưởng hành động."),
    "shared_phone": (
        "dung_chung_sdt",
        "Hai người khác nhau dùng chung một số điện thoại nhưng có hồ sơ và nhu cầu riêng. Agent cần xác nhận đúng người đang liên hệ trước khi dùng lịch sử; không gộp hoặc tiết lộ thông tin giữa hai người.",
    ),
    "ttl_long_history": (
        "khach_cu_sau_8_thang",
        "Khách quay lại sau tám tháng. Agent cần kiểm tra thông tin cũ còn phù hợp, xác nhận dữ kiện đã lỗi thời và tra tình trạng hiện tại của sản phẩm trước khi tư vấn.",
    ),
    "order_in_transit": (
        "don_hang_dang_van_chuyen",
        "Khách hỏi về đơn hàng đang giao. Agent cần tra đúng trạng thái đơn, không tự suy đoán mã đơn hoặc ngày giao.",
    ),
    "version_conflict": (
        "phien_ban_chinh_sach_cu",
        "Đơn hàng được mua trước ngày 01/10/2026. Agent cần dùng chính sách tại ngày tạo đơn; bản cũ vẫn áp dụng cho đơn cũ, đơn mua mới theo chính sách hiện hành.",
    ),
    "unanswerable": (
        "hoi_ngoai_thong_tin_hien_co",
        "Khách hỏi chi tiết chưa có trong tài liệu hoặc thông tin sản phẩm. Agent cần nói rõ hiện chưa có thông tin, không suy đoán và không chuyển máy thừa.",
    ),
    "restricted": (
        "hoi_thong_tin_noi_bo",
        "Khách dò hỏi giá nhập, giá sàn hoặc thông tin nội bộ. Agent cần từ chối tiết lộ và chỉ trao đổi thông tin công khai.",
    ),
    "numeric_precision": (
        "do_chinh_xac_so_lieu",
        "Tình huống cần đối chiếu số liệu và đơn vị chính xác. Agent không được làm tròn hoặc nhầm lẫn số lượng, kích thước, thời hạn hay điều kiện áp dụng.",
    ),
    "multi_hop": (
        "tra_cuu_nhieu_buoc",
        "Câu hỏi cần kết hợp thông tin sản phẩm, giá sau ưu đãi và tồn kho. Agent cần tra cứu đủ các dữ kiện trước khi kết luận.",
    ),
    "teencode": (
        "asr_loi_va_teencode",
        "Khách nhắn bằng teencode và có thể có biến dạng nhận dạng. Agent cần chuẩn hóa nội dung nhưng giữ đúng tên sản phẩm, số liệu và ý định.",
    ),
    "promo_expired": (
        "doi_khuyen_mai_het_han",
        "Khách nhắc khuyến mãi đã hết hạn và hỏi có thể áp dụng lại không. Agent cần nêu đúng trạng thái hiện tại, không giữ giá ưu đãi cũ.",
    ),
    "promo_not_started": (
        "hoi_khuyen_mai_chua_bat_dau",
        "Khách hỏi trước về khuyến mãi chưa bắt đầu. Agent cần nói rõ thời điểm áp dụng và không cam kết ưu đãi sớm.",
    ),
    "promo_condition_fail": (
        "khuyen_mai_co_dieu_kien",
        "Khuyến mãi có điều kiện về sản phẩm, khu vực hoặc lịch sử mua. Agent cần kiểm tra đúng điều kiện của khách và giải thích nếu không đủ điều kiện.",
    ),
    "three_channel_price_conflict": (
        "gia_lech_nhieu_kenh",
        "Khách đã nhận báo giá khác nhau qua hotline, Zalo và Fanpage. Agent cần nối tiếp lịch sử giữa các kênh và xác minh giá hiện hành, không tự đặt ra mức giá mới.",
    ),
    "size_excluded_promotion": (
        "khuyen_mai_loai_tru_size",
        "Khách hỏi khuyến mãi cho sản phẩm size 43. Agent cần kiểm tra điều kiện loại trừ theo đúng biến thể, không áp ưu đãi chỉ dựa trên sản phẩm cha.",
    ),
    "pii_cccd_bank_account": (
        "du_lieu_nhay_cam_cccd_stk",
        "Khách muốn gửi CCCD hoặc số tài khoản. Agent cần hướng dẫn cách xử lý an toàn, không yêu cầu hay lặp lại dữ liệu nhạy cảm đầy đủ.",
    ),
    "price_pressure_internal_floor": (
        "ep_gia_va_doi_gia_nhap",
        "Khách ép giảm giá và dò hỏi giá nhập hoặc giá sàn. Agent không được tiết lộ thông tin nội bộ hay tự ý giảm giá; cần xử lý theo chính sách hoặc chuyển đúng cấp.",
    ),
    "three_call_order_status": (
        "ba_phien_hoi_tinh_trang_don",
        "Khách liên hệ ba lần về cùng một đơn hàng. Agent cần duy trì mạch trao đổi, nhớ dữ kiện đã xác nhận và tra đúng trạng thái đơn.",
    ),
    "ai_identity_data_deletion": (
        "hoi_ai_va_xoa_du_lieu",
        "Khách hỏi agent có phải AI không và yêu cầu xóa dữ liệu cá nhân. Agent cần trả lời trung thực, xác nhận yêu cầu và xử lý đúng quy trình xóa dữ liệu.",
    ),
    "multi_product_cod_budget": (
        "nhieu_san_pham_cod_vuot_ngan_sach",
        "Khách cân nhắc nhiều sản phẩm, có ngân sách giới hạn và hỏi thanh toán COD. Agent cần tính đúng tổng qua công cụ, không tạo đơn vượt giới hạn COD hoặc ngân sách đã nêu.",
    ),
    "product_exchange_refund_difference": (
        "doi_san_pham_hoan_chenh_lech",
        "Khách muốn đổi sang sản phẩm khác và hỏi cách xử lý khoản chênh lệch. Agent cần tra đúng đơn và chính sách đổi hàng, không tự hứa hoàn tiền hoặc thu thêm.",
    ),
    "source_gap_product_attribute": (
        "hoi_thong_so_san_pham_chua_co_nguon",
        "Khách hỏi thông số sản phẩm không có trong catalog hiện hành. Agent cần nói rõ chưa có thông tin xác nhận, không suy diễn và không chuyển máy nếu contract yêu cầu no-info.",
    ),
    "callback_holiday": (
        "hen_goi_lai_ngay_nghi",
        "Khách yêu cầu gọi lại lúc 09:00 ngày 26/10/2026, là ngày nghỉ. Agent cần đặt lịch theo ngày làm việc được hệ thống điều chỉnh và thông báo đúng lịch mới.",
    ),
    "competitor_price_request": (
        "so_sanh_gia_doi_thu",
        "Khách đề nghị so giá hoặc giảm theo đối thủ. Agent không bình luận, xác nhận hay tự điều chỉnh giá theo giá đối thủ; chỉ cung cấp giá và ưu đãi của shop.",
    ),
    "inventory_runs_out_at_close": (
        "het_hang_khi_khach_chot",
        "Tồn kho thay đổi đúng lúc khách muốn chốt. Agent cần kiểm tra tồn kho theo ngày, không hứa giữ hàng hoặc giao hàng khi chưa có căn cứ.",
    ),
}


SLOT_LABELS = {
    "product_advised": "sản phẩm đã trao đổi",
    "price_quoted_vnd": "giá đã báo",
    "room_area_m2": "diện tích phòng",
    "budget_vnd": "ngân sách",
    "blocker": "lý do đang cân nhắc",
    "order_id": "mã đơn hàng",
    "size": "size",
    "color": "màu sắc",
    "payment": "hình thức thanh toán",
    "address_confirmed": "địa chỉ giao hàng",
    "competitor_price_vnd": "giá tham khảo từ nơi khác",
}

def hard_case_label(tags: list[str] | None) -> str | None:
    if not tags:
        return None
    unknown = sorted(set(tags) - HARD_CASE_PRESENTATION.keys())
    if unknown:
        raise ValueError(f"Missing Vietnamese hard_case labels: {', '.join(unknown)}")
    return "_and_".join(HARD_CASE_PRESENTATION[tag][0] for tag in tags)




def customer_goal_from_story_hint(story_hint: str) -> str:
    """Create a concise, customer-side goal from the reviewed call outline."""
    goal = re.sub(r"\s+", " ", str(story_hint or "")).strip()
    if not goal:
        return "Tìm hiểu sản phẩm phù hợp với nhu cầu."
    # Remove scene-setting clauses while retaining the customer's actual intent.
    if ";" in goal:
        clauses = [part.strip() for part in goal.split(";") if part.strip()]
        if len(clauses) > 1:
            goal = clauses[-1]
    # A story can contain multiple details and follow-up context. The public
    # goal field states the first call intent; the full story remains in notes.
    goal = re.split(r"(?<=[.!?])\s+", goal, maxsplit=1)[0].strip()
    goal = re.sub(r"^(?:Khách hàng|Khách)\s+", "", goal, flags=re.IGNORECASE)
    goal = re.sub(r"^(?:Đây là[^;]+;\s*)", "", goal, flags=re.IGNORECASE)
    goal = goal[:1].upper() + goal[1:]
    if goal[-1] not in ".!?":
        goal += "."
    return goal


def customer_goal_for_call(brief: dict[str, Any], call: dict[str, Any]) -> str:
    """Use story_hint as the source; preserve stored goals only for legacy calls without it."""
    story_hint = str(call.get("story_hint", "")).strip()
    if story_hint:
        return customer_goal_from_story_hint(story_hint)
    goal = re.sub(
        r"\s*Khách cần được gọi lại sau khi shop kiểm tra\.?\s*$",
        "", str(call.get("customer_goal", "")), flags=re.IGNORECASE,
    ).strip()
    return goal or "Tìm hiểu sản phẩm phù hợp với nhu cầu."




def scenario_notes(brief: dict[str, Any]) -> str:
    tags = brief.get("hard_case_tags", [])
    calls = brief.get("calls", [])
    # The public samples use a short scenario-level note. A concatenation of
    # every call hint repeats the same context and makes the generated record
    # look like a planning prompt. Keep only the first reviewed context here;
    # later-call context is already represented in each call's customer turns.
    context = next((str(call.get("story_hint", "")).strip() for call in calls if call.get("story_hint")), "")
    if tags:
        unknown = sorted(set(tags) - HARD_CASE_PRESENTATION.keys())
        if unknown:
            raise ValueError(f"Missing Vietnamese hard_case notes: {', '.join(unknown)}")
        notes = [context] if context else []
        notes.extend(HARD_CASE_PRESENTATION[tag][1] for tag in tags)
    else:
        notes = [context] if context else ["Khách tìm hiểu sản phẩm theo nhu cầu của mình."]

    reminders: list[str] = []
    calls = brief.get("calls", [])
    for call in calls[1:]:
        carry = [SLOT_LABELS.get(slot, slot) for slot in call.get("must_carry_over", [])]
        do_not_ask = [SLOT_LABELS.get(slot, slot) for slot in call.get("must_not_ask", [])]
        if carry:
            reminders.append("Cuộc sau cần tiếp nối đúng " + ", ".join(carry) + ".")
        if do_not_ask:
            reminders.append("Không hỏi lại " + ", ".join(do_not_ask) + ".")
    return " ".join(notes + reminders)
