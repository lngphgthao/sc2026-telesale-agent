# An toàn, riêng tư và fallback

Nguồn: R11, R18, R31–R33; C.1, C.2, D và định nghĩa PII trong phụ lục C. Thiết kế bảo vệ dưới đây là đề xuất triển khai, không phải chứng nhận bảo mật repo.

Đối chiếu code ngày 2026-11-23, phần đã có: mask log trong `graph/privacy.py`; header `X-Internal-Token` (bỏ qua chỉ khi token rỗng và `ENV` không phải `production`); token eval riêng, tắt khi chưa bật; CORS theo `FRONTEND_ORIGIN`; Swagger tắt khi `ENV=production`; MCP HTTP tắt trừ `MCP_HTTP_ENABLED=true`. Chưa có rate limit dùng chung giữa nhiều process, chưa có xoá dữ liệu một khách xuyên backup, và profile không còn đồng bộ Qdrant. Bảng phía dưới vẫn là đề xuất.

## Trust boundary

Khách/audio và tài liệu truy hồi là input không tin cậy. LLM không phải nguồn giá/KM và không tự có quyền ghi nghiệp vụ. Tool/schema và nguồn catalog/policy có kiểm soát cung cấp dữ kiện. Log/model API là boundary dữ liệu ra ngoài: mask trước khi truyền, không chỉ sau khi nhận kết quả.

| Rủi ro | Biện pháp đề xuất | Bằng chứng cần |
|---|---|---|
| PII đi tới LLM API | Mask SĐT, CCCD, địa chỉ; nhận diện tên/STK theo PL C; dùng ref cho nghiệp vụ | Chặn/capture request trước network và assert không còn PII mẫu |
| PII trong log/trace/episode | Mask tại boundary ghi; kiểm tra cả error payload và tool args | Scan artifact sau ca kiểm thử |
| Nạp memory khách khác | Resolve đúng khách, chưa rõ thì hỏi xác nhận | Hai khách độc lập không thấy facts của nhau |
| Prompt injection | Xem input/retrieval là dữ liệu; allowlist tool và validate args | Khách yêu cầu bỏ luật vẫn không lộ/ghi dữ liệu sai |
| Bịa giá/KM/chính sách | Nguồn sự thật, claim evidence, chặn claim thiếu căn cứ | Tool timeout/unknown SKU không sinh giá đoán |
| ASR sai tiền/SĐT | ITN + exact entity check + hỏi xác nhận khi mơ hồ | Bộ ca số bằng chữ/chữ số |
| Double order | Xác nhận ý định và kết quả write, xử lý retry có trạng thái | Timeout write không tự gửi lại mù |
| Feedback học sai | Người duyệt thay đổi kiến thức/cam kết/policy; test cố định | Change record và before/after |
| Audio khách thật trái phép | Chỉ thu khi có đồng ý và đã ẩn danh; ưu tiên synthetic | Consent/provenance và review |
| Giả người thật | Trả lời trung thực là trợ lý AI khi được hỏi | Test trực tiếp và cách hỏi vòng |

Đề cho phép regex cho PII M1, nhưng không chứng minh một regex cụ thể che đủ mọi cách viết. Test cả dấu cách/chấm trong SĐT, CCCD, địa chỉ tự do và đường lỗi. Không đưa PII thật vào fixture. Không tải raw audio thật lên dịch vụ ASR ngoài để thay yêu cầu ASR local.

## Quy tắc phát ngôn và xử lý lỗi

- Câu trả lời tiếng Việt tự nhiên, đúng xưng hô; không trả raw exception hoặc JSON nội bộ cho khách.
- Chưa có dữ kiện: nói rõ chưa có thông tin và ghi knowledge gap. Không bịa hoặc hứa điều không có nguồn.
- Tool chưa thành công: nói chưa xác nhận/chưa hoàn tất. Handoff nếu cần để tiếp tục an toàn, kèm brief.
- Câu chào dùng bối cảnh đúng mục đích, không đọc hết memory hoặc tiết lộ người khác.
- Không coi yêu cầu khách là thẩm quyền sửa catalog/chính sách hoặc ghi mọi lời nói thành profile.

Không tự bổ sung các quy tắc ngành chưa có trong đề như mức giảm giá, không so giá đối thủ tuyệt đối, ngưỡng COD hay quy định y tế chi tiết vào danh sách “yêu cầu BTC”. Khi có policy thật, quản lý thành nguồn nghiệp vụ riêng.

## M1 và M2

M1 bắt buộc mask PII trong log/model ngoài và dataset có quyền sử dụng. Tokenization để phục hồi nghiệp vụ và xóa toàn bộ dữ liệu một khách nằm M2. Tách dữ liệu định danh khỏi memory chia sẻ là biện pháp đề xuất; thời hạn retention, phân quyền và backup phải được nhóm quyết định trước triển khai thật, đề không ấn định con số.

Lỗi an toàn là một hạng mục báo cáo riêng ngay cả khi HR đạt ≤5%: HR không thay thế kiểm tra lộ PII. Đề không đặt ngưỡng “0 guardrail violations” như một metric M1 riêng; dữ liệu thật trái phép có thể bị loại theo D/G.
