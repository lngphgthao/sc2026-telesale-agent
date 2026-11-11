# Dataset card và kế hoạch dữ liệu

Trạng thái: **đặc tả và mẫu**, chưa phải dataset đã sinh/được chấp nhận. Nguồn R01–R11, R21, R32. Nội dung mẫu chỉ dùng danh tính synthetic hoặc ref, không PII thật.

Cột `a1/a2` trong bảng dataset Markdown được diễn giải là M1/M2 theo thứ tự hai mức; xem S01/S02 trong [requirements.md](requirements.md) về lỗi bố cục và phân cấp chuẩn hóa số. Không sửa file đề.

## Chỉ tiêu và cách đếm

| Thuộc tính | M1 | M2 | Phương pháp chứng minh |
|---|---|---|---|
| Transcript | ≥120 | ≥250 | Một transcript cho một cuộc/session hoàn chỉnh, không đếm mỗi lượt như một cuộc |
| Audio | ≥40 cuộc và ≥1 giờ | ≥100 cuộc và ≥3 giờ | File tồn tại, đo duration, nối với transcript |
| Khách đa phiên | ≥30 | ≥60, có khách ≥3 phiên | Khách phân biệt, mỗi khách ≥2 session ID |
| Khách đa kênh | ≥10 | ≥30 | Cùng khách có cuộc gọi và chat |
| Ngành/miền | 1 ngành, 2 miền | 3 ngành, 3 miền | Nhãn ngành, giọng audio và phân bố |
| Catalog | ≥30 SKU và policy | ≥100 SKU và policy | SKU phân biệt, mô tả quy tắc đếm biến thể |
| Persona | ≥3 loại nêu trong R06 | Thêm hai loại nêu M201 | Nhãn và hội thoại thể hiện hành vi |
| Audio nhiễu | Không bắt buộc | ≥20% | Nhãn loại nhiễu và tỷ lệ |
| ASR eval | ≥20 file | Mở rộng theo phạm vi | Reference đã review, hypothesis từ engine local |

M1 audio dataset ≥40 cuộc khác với mẫu ASR ≥20 file; đạt chỉ tiêu thứ hai không thay thế chỉ tiêu đầu. Đề không bắt buộc một bộ audio BTC hay cộng thêm 20 audio riêng của team. Dataset có thể hoàn toàn LLM + TTS, không bị trừ điểm. Catalog và hội thoại phải cùng miền nghiệp vụ.

## Quy trình đề xuất

1. Lập catalog/policy có nguồn, danh sách persona và phân bố trước khi sinh. Chốt fact có thể kiểm chứng; không dùng lời agent synthetic làm nguồn giá.
2. Tạo nhóm khách đa phiên trước: phiên 1 tư vấn/chưa chốt, phiên 2 tiếp nối; có ca đổi ý/mâu thuẫn. Gắn customer/session/channel để kiểm tra continuity.
3. Sinh transcript với hành vi khách hợp lý; review tiếng Việt, logic giữa phiên, số tiền/SĐT/ngày, rào cản và outcome. Transcript để huấn luyện ngữ cảnh mẫu không được lẫn đáp án vào input eval.
4. TTS hoặc thu có consent và ẩn danh; ít nhất hai miền. Lưu engine/giọng/tham số, đo duration và nối ID. Không gán nhãn miền chỉ từ nơi ở persona.
5. Tạo reference text đã review và normalization độc lập ASR. Giữ ground truth cố định khi so engine/vòng cải tiến.
6. Tách dev và golden test; freeze test trước vòng 0/1. Ghi nguồn và lịch sử thay đổi; kiểm tra trùng lặp và rò rỉ giữa mẫu few-shot với bài test.
7. Đếm **artifact đã chấp nhận**; brief, dry-run, file rỗng và mục tiêu trong config không được cộng thành transcript/audio hoàn chỉnh.

Đây là quy trình sinh đề xuất; đề không bắt buộc dùng prompt/version/tool cụ thể hay số lượng review tay cố định.

## Manifest và scenario mẫu

Manifest logic đề xuất cho mỗi session: `dataset_version`, `customer_ref`, `session_ref`, `channel`, `persona`, `industry`, `transcript_path`, `audio_path`, `audio_duration_seconds`, `voice_region`, `source_type`, `consent_or_synthetic`, `review_status`, `split`, `checksum`. Không lưu SĐT thật vào manifest chia sẻ.

| Nhóm kiểm tra | Nội dung |
|---|---|
| Cấu trúc | ID duy nhất, đường dẫn tồn tại, timestamp thứ tự, session thuộc khách |
| Phân bố | Toàn bộ chỉ tiêu phía trên, xuất cả tử số/mẫu số |
| Nội dung | Tiền/SKU/size/màu/policy có nguồn; persona biểu hiện đúng |
| PII/quyền sử dụng | Không raw PII; consent nếu thu thật; provenance nếu sinh |
| Đánh giá | Nhãn chấm khai báo trước; không đưa vào prompt khách/agent |

Scenario logic theo phụ lục B:

```json
{
  "scenario_id": "EXAMPLE-CONTINUITY",
  "persona": "khach_do_du_hoi_nguoi_nha",
  "customer_ref": "SYNTHETIC-CUSTOMER-A",
  "calls": [
    {
      "customer_goal": "Tìm sản phẩm phù hợp rồi hỏi người nhà",
      "facts_established": {"room_area_m2": 25, "blocker": "can_hoi_nguoi_nha"},
      "expected_outcome": "hen_goi_lai"
    },
    {
      "days_later": 2,
      "customer_goal": "Quay lại mua sản phẩm đã tư vấn",
      "must_carry_over": ["room_area_m2", "blocker"],
      "must_not_ask": ["room_area_m2"],
      "success_if": {"tool_called": "order.create"},
      "ground_truth_facts": {}
    }
  ]
}
```

Đây chỉ là minh họa cấu trúc, chưa đủ chạy/chấm: cần input khách, SKU/giá và assertion args lấy từ catalog đã chọn. Đề cho phép tự thiết kế format. Không coi `facts_established` là lịch sử đã chạy thật; phải thu được từ phiên trước hoặc công bố fixture riêng.

## Hạn chế phải công bố khi nộp

Synthetic text/TTS có thể dễ hơn khách thật; phân bố persona/giọng/độ dài có thiên lệch; transcript sạch chưa chứng minh ASR tốt; test giá tĩnh chưa chứng minh freshness. Mô tả rõ phần chưa có audio, mẫu bị loại, coverage và quyền sử dụng. Không báo đạt từ số file kế hoạch sinh.
