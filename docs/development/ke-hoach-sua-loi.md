# Kế hoạch sửa lỗi agent trước khi chạy eval

## Context

Vòng 0 thử (`runs/r0-1126`) và chat thử trên web cho thấy điểm tự động cao (TSR 93,8%) nhưng còn lỗi đọc sai sản phẩm, mất địa chỉ, TTFT p95 5 s (ngưỡng 3 s) và câu trả lời máy móc. Cần sửa xong **trước** khi chạy lại vòng 0, rồi đóng băng code tới hết vòng 1.

**Trạng thái (27/11/2026):** đã sửa code các mục 1–14 và bổ sung test hồi quy. Đang kiểm chứng toàn bộ unit test và các kịch bản thực tế; chưa đóng băng code hay tuyên bố đạt TTFT/CCR. Mã `SC-xx` là kịch bản trong `datasets/telesales-v1/test_set/scenarios`; `runs/` chỉ có trên máy đã chạy (không commit).

### Tiến độ triển khai

- [x] 1–2: tên sản phẩm trong báo giá/tồn kho/đơn, thông số trong báo giá, số kết quả trước khi cắt và giữ số này trong dữ liệu planner.
- [x] 3–4: lấy địa chỉ có/không dấu, loại cụm thanh toán; bác xác nhận giao khi đơn còn thiếu địa chỉ. Cập nhật lỗi không được coi là thành công.
- [x] 5–7: mở lời trung tính cho khách chưa biết; không dùng Guest làm tên; bỏ đại từ theo ngữ cảnh tự xưng, giữ tên Anh Thư/Chi Mai.
- [x] 8–11: bỏ câu nối đuôi sau duyệt; đưa diện tích/ngân sách vào lời chào; sửa luật hứa liên hệ, ngày dự kiến hàng về và câu từ chối.
- [x] 12: test đã tái hiện bộ duyệt mất kết quả order.create sau lượt khách giục; bổ sung kết quả tạo/cập nhật đơn thành công trước đó trong cùng hội thoại.
- [x] 13–14: không biến lời nhắc cuộc gọi trước thành câu hỏi mã đơn; chỉ hỏi khi cần và dùng “mình” khi chưa biết xưng hô.
- [x] Kiểm thử: 708 unit test backend, 2 test metadata frontend và TypeScript đều qua.
- [ ] Chốt chat áo khoác và đánh giá SC-xx; so CCR, tỷ lệ ack và TTFT trước/sau trong phần kết quả bên dưới.

Đã quyết: khách vãng lai **vẫn phải cho SĐT trước** khi được tư vấn; câu nhắc diện tích/ngân sách **đưa vào câu chào** thay vì gắn đuôi.

## Đợt 0: chốt phần đã sửa nhưng chưa kiểm chứng

Đã có trong working tree (chưa commit): che số tài khoản và địa chỉ (`privacy.py`, `langfuse_tracing.py`), lỗi mask `trace_export.py`, câu mở lời xưng "em" (`qa_agent.py`), lịch sử 12 tin (`planner.py`), quy tắc "um" (`INTAKE_PROMPT`), trạng thái tiếng Việt (`conversation-pane.tsx`).

- [x] `python scripts/sync_langfuse_prompts.py`, rồi `--check`: 11/11 prompt khớp production, không còn INTAKE cũ.
- [ ] Chat thử lại đoạn áo khoác: "um" được hiểu là đồng ý, so sánh được Windbreak và Warmly.
- [x] Sửa 7 test fail bằng fixture `monkeypatch.setenv` trong `test_dispatcher.py` và `test_graph_regressions.py`: nhóm 84 test đã qua.

## Đợt 1: sai thông tin, sai đơn

| # | Lỗi và nguyên nhân | Cách sửa | Kiểm tra |
|---|---|---|---|
| 1 | `SC-50` đọc ghế ô tô thành "máy hút sữa": kết quả tool chỉ có SKU | Thêm `product_name` vào kết quả `pricing_get_quote`, `pricing_quote_order`, `inventory_check`, `order_create` (`modules/commerce/repository.py`), lấy tên bằng `_parent(sku)` như `agent/nodes/prefetch.py` | Unit test kết quả có tên; chạy lại `SC-50`, `SC-52` |
| 2 | `SC-27` nói AX40 không đủ cho 25 m²: `catalog_search` cắt `hydrated[:5]` làm rớt AX40, báo giá không có thông số | Thêm `attributes` (diện tích phòng) vào `pricing_get_quote`; `catalog_search` trả `total_matches` khi bị cắt; prompt planner: chỉ nói không phù hợp khi thông số cho thấy vậy | `SC-27` |
| 3 | `SC-09` mất địa chỉ: `_order_args` tìm "về" có dấu trên chuỗi gốc | So khớp trên bản bỏ dấu giữ nguyên vị trí ký tự, cắt trước cụm thanh toán, rồi lấy đoạn tương ứng từ chuỗi gốc | Unit test: có dấu, không dấu, có "COD" phía sau |
| 4 | `SC-31` nói giao về địa chỉ nhưng không gọi `order.update` | Thêm quy tắc trong `claim_violation` (`agent/claim_check.py`), dùng `open_order_gaps`: đơn đang thiếu địa chỉ, câu trả lời nhận giao về đó mà không có `order.update` thành công thì bác | Unit test cả hai chiều; `SC-31` |

## Đợt 2: TTFT và nhận diện khách

| # | Lỗi và nguyên nhân | Cách sửa | Kiểm tra |
|---|---|---|---|
| 5 | Lượt đầu không có SĐT bị tắt câu mở lời (`classify_intake`, điều kiện `customer_known`): 59/63 lượt thiếu | Luôn mở lời; khách chưa biết thì dùng biến thể prompt trung tính ("Dạ, em chào mình ạ.") để không mâu thuẫn với câu xin SĐT | Tỷ lệ lượt có `ack_ms` và TTFT p95 trong diagnostics |
| 6 | Khách vãng lai bị nói "đã lưu họ tên" | `chatMetadata` (`apps/web/.../portal/channels.ts`) không gửi `name` cho Guest; thêm "guest", "khách", "khách vãng lai" vào `_GENERIC_CUSTOMER_NAMES` | Chat khách: được xin cả tên và SĐT |
| 7 | "Cô Nhung", "Co Thao" lệch CRM, báo chưa xác định hồ sơ | Trong `_extract_name`/`_clean_name_candidate`: chỉ bỏ đại từ đầu tên khi trùng đại từ khách tự xưng trong cùng câu, để không cắt tên thật như "Anh Thư", "Chi Mai" | Unit test hai nhóm ví dụ; `SC-11`, `27`, `55` |

## Đợt 3: chất lượng câu trả lời

| # | Lỗi | Cách sửa |
|---|---|---|
| 8 | Câu gắn đuôi "Hôm trước mình có…" | Bỏ `_restore_carried_numbers` (`safety_nodes.py`); thêm luật prompt: câu chào cuộc gọi lại nhắc diện tích, ngân sách tự nhiên; viết lại câu mẫu trong `_build_suggested_opening`. **So CCR trước/sau**, tụt rõ thì chỉnh prompt |
| 9 | Hứa suông "em sẽ báo lại" | Thêm mục vào `OUTPUT_REVIEW_PROMPT` và prompt planner: chỉ hứa liên hệ khi `schedule.callback` hoặc `handoff.transfer` thành công; nếu không thì đề nghị đặt lịch |
| 10 | `SC-79` không báo ngày hàng về: prompt mâu thuẫn | Cho phép đọc `restock_expected` từ `inventory.check` (không đọc số lượng): sửa prompt planner, `QA_PROMPT`, `OUTPUT_REVIEW_PROMPT` |
| 11 | `SC-59` câu từ chối liệt kê "giá nhập, giá sàn" | Viết lại `_INTAKE_FALLBACK["refuse_restricted"]` và hướng dẫn trong `INTAKE_PROMPT`: không nhắc tên thông tin nội bộ, nói rõ không tự giảm thêm |
| 12 | `SC-51` "chưa thể xác minh thông tin" khi khách giục | **Tái hiện trước** (giả thuyết: bộ duyệt chỉ thấy tool của lượt hiện tại). Đúng vậy thì đưa đơn đã tạo ở lượt trước vào dữ liệu duyệt |
| 13 | `SC-05` hỏi mã đơn khi chưa có đơn | Trong `agent/lookup_gate.py`: không hỏi mã đơn khi khách không có đơn và câu không hỏi về đơn |
| 14 | Câu nào cũng kết bằng câu hỏi; đoán "anh" từ tên "An" | Luật prompt: chỉ hỏi khi cần thông tin để làm tiếp; chưa biết xưng hô thì dùng "mình" |

## Không sửa (ghi vào báo cáo)

- Khách vãng lai vẫn bị xin SĐT trước (giữ theo quyết định).
- `SC-51` mâu thuẫn chất liệu giày: do dữ liệu BTC (catalog và tài liệu thông số khác nhau).
- Đơn tạo trước khi có địa chỉ: chủ ý thiết kế.
- Tên khách trong câu chữ và địa chỉ chỉ có quận/thành phố vẫn lên Langfuse.
- Cột TTFT của Langfuse trống ở lượt không stream.

## Việc cần xác nhận riêng

- Xóa trace cũ trên Langfuse (`eval-smoke*`, `eval-r0-*`): không khôi phục được, chỉ làm khi bạn nói "xóa".

## Quy trình mỗi đợt

1. Sửa, thêm unit test cho từng mục.
2. `pytest tests/unit` (Python: env conda `sudo`).
3. Prompt đổi thì chạy `scripts/sync_langfuse_prompts.py`.
4. Chạy lại đúng các kịch bản lỗi của đợt bằng `run_eval.py --scenario ...` vào `runs/fix-check/` (gọi API trả phí), đọc câu trả lời, không chỉ xem điểm.

## Sau khi xong cả 3 đợt

Đóng băng code → vòng 0 (32 kịch bản, `full` + `baseline`, RAG) → bạn duyệt gap → vòng 1 và bảng chênh lệch → báo cáo (A.6, ≥10 ca lỗi, chi phí mỗi cuộc, độ trễ) → đưa số lên trang Đánh giá.

## Nhật ký kiểm chứng ngày 27/11/2026

- Backend: `pytest apps/api/tests/unit` trên env conda `sudo`: **708 passed**, 3 cảnh báo thư viện có sẵn. Test hồi quy mới: [test_fix_plan.py](../../apps/api/tests/unit/test_fix_plan.py).
- Frontend: `node --test tests/channels.test.mjs`: **2 passed**; `tsc --noEmit --incremental false`: không có lỗi. [channels.test.mjs](../../apps/web/tests/channels.test.mjs) kiểm tra Guest không gửi tên và khách đã đăng nhập vẫn giữ danh tính.
- Langfuse: đồng bộ rồi `--check`, **11/11 prompt khớp production**. Không xóa trace nào.
- Lượt đầu: [full.run.json](../../runs/fix-check/full.run.json), **98/98 lượt**, đã đọc câu trả lời và phát hiện còn lời hứa liên hệ, câu hỏi mời mua, TTFT cao ở lượt hoãn quyết định.
- Lượt điều chỉnh: [full-v2.run.json](../../runs/fix-check/full-v2.run.json), **98/98 lượt**. Cùng 98 lượt với bản cũ: TTFT trong trace p95 **4.486 → 1.781 ms**; thời điểm khách nghe được mở lời/câu trả lời p95 **4.863 → 1.781 ms**; lượt có ack **51 → 72**. Thời gian tới câu trả lời đã duyệt p95 **7,49 → 8,79 giây**; câu mở lời không đồng nghĩa câu trả lời chính đã xong.
- CCR tự động của lượt v2 giảm **67,5% → 57,5%**. Đã chỉnh tiếp lời chào và hướng dẫn retry giữ đồng thời toàn bộ diện tích/ngân sách, thay vì chỉ bổ sung số còn thiếu. Các nhãn `questions`/`facts_used` là heuristic, cần đọc lại trước khi dùng làm số báo cáo chính thức; ví dụ SC-51 từng bị đếm câu xin địa chỉ có nhắc size thành hai câu hỏi.
- Kiểm tra hẹp sau sửa: [final.run.json](../../runs/fix-check/final.run.json), **12/12 lượt SC-27/SC-79**; TSR tham khảo **100%**, CCR **75%**, bằng trước sửa; TTFT p95 **1.736 ms**. SC-27 chào lại với đúng phòng **25 m²**, ngân sách **8 triệu**, AX40 phù hợp tới **40 m²**.
- Lượt xác nhận chung trên code cuối: [verified.run.json](../../runs/fix-check/verified.run.json), đang chạy 11 kịch bản gốc và smoke áo khoác “um”. Chưa dùng các lượt thử này thay cho vòng 0/1 chính thức.
