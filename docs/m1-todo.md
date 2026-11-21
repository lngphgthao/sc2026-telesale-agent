# TODO M1 — SUDO CODE 2026

Cập nhật: 2026-11-17. Nguồn: [đề chính thức](../SUDO%20CODE%202026%20-%20Đề%20Bài%20Dự%20Án%20Cuối%20Kì.md), đối chiếu [planner](../backend/src/graph/nodes/planner.py), tài liệu và một số artifact hiện có. Đây là checklist nghiệm thu; ô chưa đánh dấu không đồng nghĩa chưa có implementation. Chưa chạy lại ứng dụng, ASR hay benchmark trong lần tổng hợp này.

## 1. Ưu tiên xử lý

| Ưu tiên | Việc | Điều kiện hoàn tất |
|---|---|---|
| P0 | Audit nhãn trace, hoàn tất cặp full/baseline trên bộ test đủ M1 | Report tái lập, đủ coverage, nhãn đã kiểm, không còn kết luận dựa vào run chưa qualified |
| P0 | Giảm độ trễ phản hồi | Call Brief ≤5s; TTFT p95 ≤3s; Total Latency p95 ≤8s |
| P0 | Kiểm kê và hoàn tất corpus/audio | Có manifest chứng minh toàn bộ quota dữ liệu bên dưới |
| P0 | Nghiệm thu continuity, đổi ý, tool, PII và fallback | Hai phiên thật dùng cùng hồ sơ; trace/output chứng minh từng hành vi |
| P0 | Chứng minh tích hợp MCP | ≥2 server, bắt buộc memory; discovery/call/read-write chạy được và trình bày rõ đường tích hợp của harness |
| P0 | Đo cải tiến vòng 0 → vòng 1 | ≥2 nguồn feedback; ≥1 cơ chế; có người duyệt; cùng bộ test giữ nguyên |
| P1 | Hoàn tất web, demo và hồ sơ nộp | Website chạy được, video 5–8 phút, slide ≤15, báo cáo ≥10 lỗi thật |

### Bằng chứng hiện tại cần lưu ý

- [Public run 20261117-011924](../runs/public-20261117-011924/summary.md): 7 scenario, 3 ca khó; full và baseline đều hoàn tất 52/52 lượt. Chưa đủ bộ test M1 ≥20 kịch bản đa phiên + ≥5 ca khó.
- Run này ghi RQR baseline/full 32,1%/11,8%, CCR 14,3%/57,1%, TSR 85,7%/100%, HR giá/KM 11,1%/0%. **Chỉ là số tạm**: `Qualified for metrics: False`, nhãn cần audit.
- Cùng run: TTFT p95 12.069ms, Total p95 20.893ms, Call Brief p95 1.521ms. Thống kê sau loại warmup còn 49 lượt; kết luận hiệu năng còn tạm theo protocol của runner. Mẫu này vượt ngưỡng TTFT/Total.
- [Manifest testset-v4-openai-20261117-202233](../runs/testset-v4-openai-20261117-202233/full.run.json) đang ghi `interrupted` tại lúc đọc; không dùng như bằng chứng benchmark hoàn chỉnh.
- [Assessment 08/11](repo-assessment.md) và [tiến độ 10/11](btc-progress.md) là nguồn tham khảo lịch sử. Knowledge Gap Loop hiện đã có [implementation và hướng dẫn](knowledge-gap-loop.md); cần cập nhật bằng chứng thay vì giữ kết luận cũ “chưa có loop”.

## 2. Dữ liệu và xử lý tiếng Việt — C.1, D

- [ ] Kiểm kê dữ liệu trong checkout và nơi lưu ngoài repo trước khi sinh thêm; xuất manifest, nguồn/cách sinh, phân bố và hạn chế.
- [ ] ≥120 hội thoại transcript hoàn chỉnh; không lấy số lượt khách trong scenario thay số hội thoại.
- [ ] ≥40 cuộc có audio, tổng thời lượng ≥1 giờ.
- [ ] ≥30 khách phân biệt có ≥2 cuộc gọi; ≥10 khách có cả cuộc gọi và chat.
- [ ] ≥1 ngành hàng, giọng ≥2 miền; catalog ≥30 SKU và chính sách giá/KM/đổi trả/ship.
- [ ] ≥3 persona: cần hỏi người nhà; so giá; đã mua gọi lại đổi size/khiếu nại.
- [ ] ASR local chạy được với file ghi âm; báo cáo WER/CER trên ≥20 file và độ chính xác riêng số tiền/SĐT. Chốt model/config và đường xử lý được đo.
- [ ] Chuẩn hóa teencode, viết tắt, không dấu, Việt–Anh; xác minh output trên ví dụ thực.
- [ ] Trích xuất intent, sản phẩm, size/màu, giá đã báo, hẹn gọi lại, người quyết định, kết quả cuộc gọi.
- [ ] Che SĐT/CCCD/địa chỉ ở log và dữ liệu gửi model ngoài; kiểm cả lỗi/provider/tool trace. Audio thật phải ẩn danh và có đồng ý.

## 3. Bộ nhớ và harness — C.1, C.2

Đã có nền tảng trong [graph](../backend/src/graph/), [memory](../backend/src/memory/) và [tools](../backend/src/tools/tool_repository.py); các việc còn lại là kiểm chứng và sửa những ca không đạt.

- [ ] Working giữ đúng ngữ cảnh hiện tại; Episodic tóm tắt từng cuộc; Profile giữ sự thật bền vững xuyên phiên.
- [ ] Chỉ ghi thông tin hữu ích có bằng chứng; khách đổi ý thì giá trị mới thay thế giá trị cũ, lần đọc sau không dùng hai giá trị mâu thuẫn.
- [ ] Nhận diện khách quay lại qua SĐT, không nạp nhầm hồ sơ.
- [ ] Call Brief có khách/lần gọi, sản phẩm và giá/KM từng báo, rào cản, hành động tiếp theo; nạp trước tư vấn và ≤5s.
- [ ] Lời mở đầu xác nhận tiếp nối; không hỏi mở các thông tin đã có. Xác nhận chỉ khi cần.
- [ ] Agent gọi được ≥3 tool có schema rõ ràng, bao phủ CRM/catalog/inventory/order; giá và KM có bằng chứng từ tool.
- [ ] Chạy đủ vòng nhận thức → truy hồi → lập kế hoạch → tool → quan sát → ghi nhớ; giải thích khi nào cần tool.
- [ ] Tái hiện tool timeout, ASR rác, LLM sai định dạng; có lời phản hồi hữu ích và handoff kèm brief khi cần.
- [ ] Giải thích nội dung đưa vào prompt, quy tắc cắt khi dài và giới hạn bước; không mất nhu cầu đang chờ xử lý.
- [ ] Chat text và xử lý audio offline chạy được với ≥1 phiên demo; hội thoại tiếng Việt tự nhiên, trả lời trung thực khi khách hỏi có phải AI.

### TODO riêng cho planner

Tham chiếu: [planner](../backend/src/graph/nodes/planner.py). Các điểm dưới là mục cần nghiệm thu/rà soát, chưa phải kết luận bug toàn hệ thống.

- [ ] Kiểm prompt nhận đúng lịch sử, Call Brief, facts hiện tại và tool evidence; kiểm `must_not_ask` không gây hỏi lại hoặc xác nhận lặp.
- [ ] Kiểm cắt prompt: giới hạn ký tự mặc định hiện bằng 0; cấu hình giới hạn phù hợp provider và thử context dài, giữ đủ cặp tool-call/result.
- [ ] Rà nhất quán quy tắc đặt hàng: prompt vừa yêu cầu quote/stock hiện tại, vừa yêu cầu gọi `order.create` đầu tiên khi khách chốt. Thử thiếu quote, đổi giá và thiếu địa chỉ; chốt rõ hành vi ở planner/tool boundary.
- [ ] Rà guest mode: comment nói bỏ business tools khi hết lượt nhận diện, nhưng đoạn chọn `active_tools` chỉ kiểm `reply_only`. Kiểm chặn ở tool execution trước khi kết luận an toàn hoặc sửa.
- [ ] Thử `price_mismatch`: báo giá hệ thống, hỏi xác nhận; không tạo lại đơn trong cùng lượt, không báo thành công khi tool thất bại.
- [ ] Thử hết 10 bước và hết deadline: phản hồi phải phản ánh đúng tác vụ chưa hoàn tất. Rà câu fallback chung “đã ghi nhận” có bỏ sót yêu cầu khách không.
- [ ] Kiểm provider lỗi/quota, lookup repair, output sai định dạng và handoff có brief; không phát thông tin chưa qua kiểm tra.
- [ ] Đo thời gian từng phase; kiểm batch quote/stock, tránh đọc và lập kế hoạch lặp để giảm TTFT/Total.

## 4. MCP hoặc A2A — C.3

- [ ] Chốt hướng và lý do chọn; repo hiện có [MCP module](../backend/src/mcp_servers/__init__.py).
- [ ] Nếu chọn MCP: ≥2 server, bắt buộc `mcp-memory`; server còn lại catalog hoặc CRM. Chạy discovery, gọi tool, đọc/ghi memory và kiểm lifecycle/lỗi kết nối. Nêu rõ khác biệt giữa đường gọi in-process và đường MCP thực tế.
- [ ] Nếu chọn A2A: đủ Router, Context & Memory, Sales Advisor; chứng minh chia sẻ trạng thái/chuyển giao thật và một tình huống tách agent có ích. Không cần làm cả hai hướng để đạt M1.

## 5. Đánh giá và baseline — C.4, phụ lục A/B

Đã có [runner/evaluator và hướng dẫn](../eval/README.md).

- [ ] Chốt ≥20 kịch bản đa phiên, mỗi kịch bản 2–3 cuộc, kỳ vọng từng cuộc rõ ràng; thêm ≥5 ca khó: đổi ý, mâu thuẫn, KM hết hạn, thiếu tài liệu.
- [ ] Kiểm assertion thành công, `must_not_ask`, `must_carry_over`, nguồn giá/chính sách; audit nhãn suy ra từ trace.
- [ ] Full và baseline không-memory chạy cùng bộ test, cùng cấu hình so sánh được; cô lập dữ liệu, không rò ký ức giữa hai bên.
- [ ] Một lệnh đánh giá in bảng chỉ số; lưu trace, manifest, cấu hình/model và lệnh tái lập.
- [ ] Báo đủ RQR, CCR, TSR, HR, WER/CER kèm độ chính xác số tiền/SĐT.
- [ ] RQR giảm tương đối ≥40% so baseline; TSR ≥70%; HR về giá ≤5%. Không có ngưỡng CCR/WER/CER cụ thể trong bảng yêu cầu M1.
- [ ] Đo riêng Call Brief ≤5s, TTFT p95 ≤3s, Total p95 ≤8s; công bố protocol và cỡ mẫu. Không lấy metric tạm của run chưa qualified làm kết quả nghiệm thu.
- [ ] Phân tích ≥10 trường hợp sai thật: input, output/tool, kỳ vọng, nguyên nhân, cách sửa và hạn chế còn lại.

## 6. Feedback và cải tiến — C.5

Tận dụng [Knowledge Gap Loop hiện có](knowledge-gap-loop.md), không cần xây thêm cơ chế để đủ số lượng M1.

- [ ] Chứng minh thu ≥2 nguồn feedback; có thể chọn outcome cuộc gọi và điểm eval, gắn được với session/gap.
- [ ] Chạy thật chuỗi câu chưa trả lời được → gap → người duyệt nguồn/nội dung → áp dụng tài liệu → sinh regression test → lần sau truy xuất được.
- [ ] Quy định thay đổi nào cần người duyệt, lưu người duyệt/nguồn/phiên bản; không fine-tune.
- [ ] Đo vòng 0 và vòng 1 trên cùng golden set giữ nguyên; lưu snapshot thay đổi và bảng chênh lệch. Test mới từ gap nằm riêng để không làm đổi bộ so sánh.

## 7. Website, demo và sản phẩm nộp — C.6, F

- [ ] Web có chat, Call Brief khi khách quay lại, timeline bộ nhớ; kiểm end-to-end với backend/DB thật.
- [ ] Demo cuộc 1: tư vấn, giá + KM, khách hẹn hỏi người nhà; kết thúc phiên và lưu bộ nhớ.
- [ ] Demo cuộc 2 vài ngày sau: cùng khách, nạp brief, xác nhận tiếp nối, không hỏi lại thông tin đã có và chốt đúng đơn.
- [ ] Chạy script đánh giá trực tiếp, hiện so sánh baseline.
- [ ] Kiểm hướng dẫn cài/chạy và seed dữ liệu từ môi trường sạch trong [README](../README.md).
- [ ] Nộp dataset + mô tả; kiến trúc/vòng lặp harness/bộ nhớ/tools/quyết định thiết kế.
- [ ] Nộp báo cáo baseline + trước/sau cải tiến + ≥10 lỗi thật; video 5–8 phút; website; slide tối đa 15.
- [ ] Bổ sung ước tính chi phí/cuộc, tác động kinh doanh và cách mở rộng khách/ngành/kênh để trả lời tiêu chí G.

Chỉ chuyển sang M2/bonus sau khi có bằng chứng hoàn tất các cổng M1. Voice real-time, diarization, TTL, xóa dữ liệu và A/B không phải việc cần bổ sung chỉ để đủ M1 theo đề gốc; vẫn giữ các contract nghiệp vụ/BTC bổ sung đang áp dụng cho repo.
