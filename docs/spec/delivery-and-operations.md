# Kế hoạch triển khai, vận hành và bàn giao

Đề xuất từ R19, R22, R28–R36 và mục E/F/G. Đây là runbook mục tiêu; lệnh implementation hiện tại nằm ở README repo và `eval/README.md`, không lấy chúng làm yêu cầu đề gốc.

## Kế hoạch bám thứ tự bốn tuần gợi ý

| Giai đoạn | Kết quả phải có | Cổng kiểm chứng |
|---|---|---|
| 1 — Dữ liệu | Nhóm khách đa phiên, schema memory, ASR local/ITN | Đếm dataset, chuẩn hóa tiền/SĐT, quyền sử dụng |
| 2 — Harness | Tool có schema, memory, identity, brief, MCP hoặc A2A | T01/T03/T10/T13, hai phiên nối được |
| 3 — Đánh giá | Golden set, một lệnh, paired baseline, metric đầu tiên | R21–R25 có artifact thực |
| 4 — Cải tiến/bàn giao | Feedback loop, vòng 1, UI/demo, báo cáo/video/slide | R26–R36, checklist nộp |

Đây là lộ trình gợi ý từ đề, không gán deadline lịch mới cho nhóm. Có thể làm tài liệu và test sớm song song, nhưng không dành đường găng cho M2 khi M1 chưa ổn.

## Runbook môi trường mục tiêu

1. Cài runtime/dependency đúng version mà implementation khai báo; tạo cấu hình từ template, không chứa secret thật trong repo.
2. Chuẩn bị catalog/policy/dataset đã ẩn danh, ASR model local, database trống cho demo và không gian eval riêng.
3. Chạy script khởi tạo dữ liệu theo README; xác minh số customer/SKU và kênh. Không reset DB dùng thật để chạy baseline.
4. Khởi động memory/catalog MCP, harness và UI; kiểm tra health, tool discovery và một lượt chat/audio.
5. Chạy test chức năng trước benchmark. Chốt model/tham số và test snapshot trước vòng đo.
6. Chạy paired full/baseline bằng một lệnh mục tiêu; lưu version, trace, bảng và lỗi. Nếu chưa có một lệnh điều phối toàn bộ, ghi đây là gap implementation.
7. Chạy feedback loop/vòng 1; giữ golden set nguyên; xuất báo cáo, kiểm tra artifact không PII.

Khi lỗi: thiếu model local thì dừng đường audio với thông báo rõ; thiếu catalog thì không báo giá đoán; persistence lỗi thì không công nhận memory đã lưu; server MCP chưa lên thì chưa kết luận đạt C.3. Các lệnh clean/reset chỉ được tác động không gian demo/eval đã xác minh, không bảng ứng dụng đang sử dụng.

## Demo trực tiếp và storyboard video 5–8 phút

| Mốc đề xuất | Nội dung | Bằng chứng cần hiện |
|---|---|---|
| 0:00–0:40 | Nỗi đau khách quay lại và mục tiêu | Bốn case, chọn bài toán trọng tâm |
| 0:40–2:00 | Cuộc 1 khách mới: nhu cầu, tool giá/KM, hỏi người nhà | Tool result, working/episode/profile và outcome |
| 2:00–3:30 | Cuộc 2 vài ngày sau: cùng khách, brief, xác nhận tiếp nối, chốt | Không hỏi mở slot cũ, order thành công |
| 3:30–4:15 | File audio qua ASR local và một ca khó/fallback | Engine local, transcript/normalization, không bịa |
| 4:15–5:15 | Chạy script eval trực tiếp | Full/baseline, A.6 và cách đọc chênh lệch |
| 5:15–6:30 | Feedback vòng 0/1, hạn chế, kiến trúc MCP/A2A | Nguồn feedback, duyệt, thay đổi và kết quả thực |

Thời lượng là phân bổ đề xuất, tổng video phải trong 5–8 phút. Chuẩn bị sẵn môi trường/dataset để lệnh eval chạy trực tiếp; kết quả cũ phải ghi nhãn rõ nếu dùng để giải thích, không giả vờ là run đang xem. Kịch bản hai cuộc phải chạy agent thật, không phát transcript soạn sẵn thay execution.

## Outline slide, tối đa 15 trang

1. Bài toán và mục tiêu; 2. Phạm vi M1; 3. Dataset/phân bố/quyền sử dụng; 4. ASR/chuẩn hóa; 5. System diagram; 6. Harness và fallback; 7. Memory và đổi ý; 8. Call Brief/continuity; 9. MCP hoặc A2A và lý do; 10. Bộ test/metric/baseline; 11. A.6; 12. Feedback vòng 0/1; 13. Phân tích lỗi/hạn chế; 14. Chi phí/mở rộng/tác động; 15. Demo link và kết luận bằng chứng.

Đây là outline nội dung, chưa phải file slide đã xuất. Không điền số trước khi có run đủ điều kiện.

## Chi phí, tác động kinh doanh và mở rộng

Ước tính chi phí/cuộc = token input × đơn giá input + token output × đơn giá output + embedding/tool/API có phí + chi phí ASR/compute/storage được phân bổ. Ghi đơn vị tiền, ngày lấy giá, assumptions, có/không tính setup và ASR local; token mỗi phiên có memory có thể tăng dù số lượt giảm. Không có giá provider trong đề nên không đưa con số giả.

Tác động có thể ước tính từ lượt hỏi lại/thời gian xử lý giảm và số cuộc cần chốt; gọi đó là mô hình ước tính, không là conversion doanh thu thực nghiệm. Nếu mở rộng khách/kênh/ngành, nêu index theo customer, cô lập session, adapter kênh và catalog/policy theo ngành; benchmark lại khi tăng tải. Đề chỉ yêu cầu demo một phiên M1, không tự hứa production SLA.

## Checklist nộp theo F

- [ ] Repo/README có cài đặt, chạy, seed, test và lệnh đánh giá tái lập.
- [ ] Dataset đạt số lượng/phân bố, có mô tả cách sinh, hạn chế và xử lý PII.
- [ ] Tài liệu có sơ đồ hệ thống/harness, memory, tools và lý do thiết kế.
- [ ] Báo cáo có năm nhóm metric M1, A.6, baseline, trước/sau và ≥10 lỗi thật.
- [ ] Website có chat, Call Brief lúc quay lại và memory timeline, chạy được.
- [ ] Video 5–8 phút gồm hai cuộc theo C.6 và chạy eval trực tiếp.
- [ ] Slide ≤15 trang, mọi số có nguồn artifact.
- [ ] Có ước tính chi phí/cuộc, khả năng mở rộng và tác động kinh doanh cho tiêu chí G.

Những ô trống là việc phải thu bằng chứng sau; việc tạo bộ tài liệu này không tự đánh dấu hoàn thành sản phẩm nộp.
