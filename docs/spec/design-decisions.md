# Quyết định thiết kế đề xuất

Tất cả quyết định dưới đây có trạng thái **Proposed**, ngày 2026-11-08. Chúng diễn giải đề gốc để có hệ thống đủ M1; không xác nhận nhóm đã thông qua hay repo đã hiện thực. Đề không bắt buộc các vendor nêu ở mục E.

## ADR-001 — Ưu tiên chat và audio offline cho M1

**Bối cảnh:** C.2/D đặt trọng tâm memory và đánh giá, không yêu cầu voice real-time. **Đề xuất:** hoàn tất đường chat + upload audio qua ASR local, dùng cùng harness. **Phương án khác:** voice streaming từ đầu tốn công latency/VAD/TTS trước khi có baseline. **Hệ quả:** demo đơn giản hơn; chưa có barge-in và TTFA, để M2. Kiểm chứng R07/R19/R30.

## ADR-002 — Chọn MCP thay A2A ở bản tối thiểu

**Bối cảnh:** C.3 bắt buộc chọn ít nhất một. **Đề xuất:** ≥2 server, memory và catalog/CRM; có discovery/call thực và lý do chia boundary. **Phương án khác:** ba agent router/memory/sales với state/handoff thật vẫn hợp lệ nhưng tăng orchestration cần chứng minh. **Hệ quả:** dễ kiểm tra contract và memory độc lập; không được gọi một wrapper Python đơn thuần là bằng chứng protocol MCP. Kiểm chứng R20/T13.

## ADR-003 — Ba tầng memory, một giá trị hiệu lực mỗi slot

**Bối cảnh:** C.1 yêu cầu working/episodic/profile và xử lý đổi ý. **Đề xuất:** working theo cuộc, episode theo phiên kết thúc, profile chỉ facts bền vững được xác nhận. **Phương án khác:** đưa toàn transcript vào prompt không giải quyết xung đột và cắt context. **Hệ quả:** cần lifecycle kết thúc phiên và test supersession; chưa cần vector DB hoặc TTL để đủ ba tầng M1. Kiểm chứng R12/R13/R15.

## ADR-004 — Sự thật nghiệp vụ từ tool, memory lưu lịch sử

**Bối cảnh:** C.2 cấm bịa giá/KM; Call Brief phải giữ báo giá đã từng nói. **Đề xuất:** đánh dấu historical quote, chỉ dùng báo giá hiện tại khi có tool evidence; model không là máy tính giá hay kho hàng. **Phương án khác:** lấy giá từ lời agent cũ có thể tiếp tục sai. **Hệ quả:** tool lỗi thì không xác nhận giá mới; không tự thêm quy tắc COD/KM mà đề chưa nêu. Kiểm chứng R17/R18/R23.

## ADR-005 — Evaluator độc lập và paired baseline

**Bối cảnh:** C.4/A.6 yêu cầu công bằng và tái lập. **Đề xuất:** full/baseline cùng bộ test/model/tham số; cờ memory chỉ chặn xuyên phiên, giữ working. **Phương án khác:** đổi model hoặc seed lịch sử khác khiến không quy được cải thiện cho memory. **Hệ quả:** cần isolation, trace thực và audit extractor; không suy pass từ fixture/synthetic trace. Kiểm chứng R22–R25.

## ADR-006 — Knowledge Gap Loop có người duyệt

**Bối cảnh:** C.5 cấm fine-tune và yêu cầu ≥2 feedback, ≥1 loop. **Đề xuất:** outcome + điểm eval; tự ghi gap, duyệt nội dung, tự thêm regression, đo vòng 0/1. **Phương án khác:** Exemplar Bank hợp lệ nhưng phải chống lưu ví dụ hứa sai. **Hệ quả:** cần nguồn sự thật cho nội dung mới; golden set không đổi dù thêm regression. Kiểm chứng R26–R28.

## ADR-007 — Không khóa framework/database từ đề

**Bối cảnh:** mục E chỉ gợi ý công nghệ. **Đề xuất:** chọn stack sau khi đánh giá năng lực chạy local, latency và vận hành; model sẵn, ASR local là constraint. **Phương án khác:** biến combo ví dụ thành yêu cầu cứng gây sai phạm vi. **Hệ quả:** thiết kế logic này triển khai được trên nhiều stack; schema HTTP/DB thực tế phải có tài liệu implementation riêng. Kiểm chứng R19/R31/R34/R36.
