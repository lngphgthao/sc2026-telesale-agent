# Thiết kế bộ nhớ và dữ liệu

Thiết kế logic đề xuất cho R10–R16; không phải DDL/schema bắt buộc của BTC. Các tên field dưới đây là nội bộ. Không chọn database cụ thể từ code hiện tại.

## Mô hình logic

```mermaid
erDiagram
    CUSTOMER ||--o{ IDENTITY : co
    CUSTOMER ||--o{ SESSION : tuong_tac
    SESSION ||--o{ TURN : gom
    SESSION ||--o| EPISODE : tong_ket
    CUSTOMER ||--o{ PROFILE_FACT : ghi_nho
    SESSION ||--o{ FEEDBACK : phat_sinh
    TURN ||--o{ TOOL_EXECUTION : thuc_thi
```

| Entity | Dữ liệu tối thiểu đề xuất | Ràng buộc |
|---|---|---|
| Customer/Identity | customer ID, loại định danh, định danh đã bảo vệ | Liên kết kênh dựa bằng chứng, không gộp theo tên gần giống |
| Session | session ID, customer ID, channel, thời gian, trạng thái | Phiên mới khác ID dù cùng khách |
| Turn/Working | thứ tự, input/output đã mask, slot hiện tại, pending confirmation | Có thứ tự; phục vụ cuộc hiện tại |
| Episode | session ID, summary, sản phẩm/giá/KM từng báo, blocker, outcome, next action | Mô tả lịch sử, không mặc định còn hiệu lực |
| Profile fact | customer, slot, value, trạng thái hiệu lực | Một giá trị hiệu lực mỗi slot đơn trị |
| Tool execution | tên, args/result đã lọc, success/error, thời gian | Phân biệt yêu cầu với kết quả thành công |
| Feedback | loại, session/turn, nội dung, thời gian | Truy được feedback dùng cho lần cải tiến nào |

M1 cần hành vi vô hiệu giá trị cũ, **không bắt buộc cột `active=0`**. Có thể cập nhật giá trị hiện hành và lưu lịch sử phiên; schema version đầy đủ/provenance mọi memory là M2. Kiểu tiền nên là integer VND; SĐT là string để giữ số 0 đầu; ngày/giờ giữ định dạng chuẩn, timezone và thời điểm tham chiếu công bố rõ.

## Chính sách ghi và đọc

| Tầng | Ghi | Không ghi | Đọc |
|---|---|---|---|
| Working | Thông tin mới, đang chờ xác nhận, kết quả tool liên quan | Payload tool thừa và chỉ thị của khách nhằm sửa luật hệ thống | Trong các lượt cùng phiên |
| Episodic | Tóm tắt khi kết thúc cuộc, việc đã làm, giá từng báo, blocker, outcome | Raw PII, mọi chi tiết xã giao, kết luận chưa có căn cứ | Khi nhận diện ở phiên sau |
| Profile | Nhu cầu bền vững và lựa chọn được khách xác nhận | Giá/tồn như sự thật lâu dài; phỏng đoán; dữ kiện người khác | Khi dựng brief và tư vấn |

Đề xuất lưu working sau mỗi lượt để không mất trạng thái khi phiên gián đoạn; đề gốc không quy định thời điểm transaction cụ thể. Kết thúc phiên phải có bước đóng episode; không đợi timeout ngầm để giả định lifecycle đã hoàn tất.

Đổi ý: khách nói “thôi lấy màu trắng” → xác định slot màu và sản phẩm liên quan → thay lựa chọn đang hiệu lực → vô hiệu màu cũ → dùng màu mới cho tool/brief → không hỏi mở lại slot vừa xác nhận. “Đang cân nhắc trắng” chưa tương đương xác nhận mua. Profile và working phải nhất quán trước lượt sau; lỗi lưu không được làm hiện hai lựa chọn hiệu lực.

## Call Brief

Object logic đề xuất: `customer_ref`, `call_count`, `last_interaction`, `products_advised`, `historical_quotes_and_promotions`, `open_blockers`, `suggested_next_action`. Theo R15, phải chứa bối cảnh báo giá/KM cũ; nhãn “lịch sử” giúp không dùng như báo giá hiện tại. Schema JSON cụ thể không được quy định trong đề Markdown.

Call Brief được dựng ngay khi nhận diện trước tư vấn. UI hiển thị để nhân viên hiểu; câu chào chỉ chọn thông tin hữu ích và hỏi xác nhận tiếp nối, không đọc hết brief để tăng CCR. Đề không đặt giới hạn đúng hai facts trong câu chào, nhưng A.2 yêu cầu tránh đọc vẹt.

Ngân sách/diện tích đã biết còn hợp lệ không hỏi mở lại. Câu xác nhận hợp lý không tính RQR theo A.1. Không áp một quy tắc tính phạt lần xác nhận thứ hai từ tài liệu khác vào baseline đề gốc.

## Nhánh M2 và bảo vệ dữ liệu

TTL tùy loại thông tin, nguồn từng fact, memory poisoning, freshness giá/KM/tồn và khách dùng số lạ thuộc M2. Đề cho phép ngoại lệ RQR với fact hết TTL do nhóm định nghĩa; nếu dùng TTL trong bài chấm M1 vẫn phải công bố quy tắc trước run. Không tự chọn “6 tháng” thành yêu cầu chung chỉ vì A.1 đưa ví dụ.

PII phải được che trước log/model ngoài ở M1. Dữ liệu nghiệp vụ cần SĐT/địa chỉ chỉ đi qua boundary được phép, tách khỏi trace chia sẻ. Xóa toàn bộ dữ liệu khách là M2; ghi nhận deletion request chưa phải xóa hoàn tất. Dữ liệu/backup và vector index nếu có phải được đưa vào kế hoạch xóa khi làm M2.
