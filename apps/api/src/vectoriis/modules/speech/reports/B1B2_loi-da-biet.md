# B1/B2 – Minh họa hai lỗi đã biết

- **Trạng thái:** xong kiểm thử minh họa; chưa sửa sản phẩm.
- **Ngày:** 2026-12-02 · **Người thực hiện:** Codex.
- **Commit:** `4eb1d140df606c101263568b13b4f5e821778e1e` · **Môi trường:** Docker sc2026-api:gpu, Python, catalog snapshot, QWEN tắt.
- **Giả thuyết:** ngày UTC chưa đổi sang Việt Nam; error handler có thể gây lỗi phụ khi socket đã đóng.

## Kết luận

Cả hai lỗi tái hiện trên code hiện tại. B1: cùng thời điểm01:00 Việt Nam16/10/2026, đầu vào UTC khiến call_date=15/10 và “mai gọi lại” ra16/10 thay vì17/10. B2: lỗi receive lúc peer đã đóng làm nhánh except Exception gửi error vào socket đóng, RuntimeError phụ thoát handler. Chưa áp dụng cách sửa.

## B1 – Test ngày và callback thật

`pipeline.finalize_segments` thật, một segment khách “mai gọi lại”, catalog snapshot40 sản phẩm như btc_run. Không sửa datetime hay attach_callbacks để ép kết quả. Đây là phrase tối giản kiểm thử, không sửa ref_text của dữ liệu.

| recorded_at (cùng thời điểm) | call_date sản phẩm | callback.date | confirmation |
|---|---|---|---|
| 2026-10-15T18:00:00+00:00 | 2026-10-15 | 2026-10-16 | unconfirmed |
| 2026-10-16T01:00:00+07:00 | 2026-10-16 | 2026-10-17 | unconfirmed |

Router tạo recorded_at bằng datetime.now(timezone.utc). finalize_segments lấy datetime.fromisoformat(recorded_at).date() trực tiếp; transcribe_file cũng có phép lấy ngày chưa đổi múi giờ. Vì vậy khung00:00–06:59 giờ Việt Nam có thể lấy ngày UTC hôm trước. Cùng timestamp biểu diễn với +07:00 đã cho kết quả đúng, tách nguyên nhân khỏi ASR. Callback vẫn unconfirmed; test không biến một đề xuất thành lịch hẹn đã xác nhận.

**Sửa tối thiểu được đề xuất, không áp dụng:** chuyển capture aware bằng `.astimezone(ZoneInfo("Asia/Ho_Chi_Minh"))` trước `.date()` tại cả hai nơi tính call_date; giữ recorded_at gốc làm bằng chứng. Tránh chỉ đổi cách tạo timestamp ở router vì đường upload/caller khác vẫn có thể gửi UTC. Từ chối datetime naive theo hợp đồng thay vì ngầm lấy timezone máy. Test tích hợp sau sửa cần thêm biên23:59/00:00 Việt Nam và offset UTC/+07 cho cùng instant.

## B2 – Test error handler với socket đã đóng

Socket giả có cùng async accept/receive/send_json/close và headers/query_params; gọi `stream_transcription` thật, recognizer thật. Sau ready, receive ném RuntimeError “transport failed after peer closed”; send_json của socket đóng ném “Cannot call send once a close message has been sent”. Nhánh except Exception không bọc send_json nên RuntimeError phụ thoát ra. D_B1B2.json giữ response đã gửi và escaped_error. Test chứng minh nhánh generic, không giả định mọi disconnect đều lỗi: đã chạy50 phiên riêng bằng message websocket.disconnect bình thường, handler trả về an toàn. Nhánh except WebSocketDisconnect cũng return theo code đọc, nhưng không dùng exception đó trong50 lượt.

**Sửa tối thiểu được đề xuất, không áp dụng:** đặt thao tác thông báo lỗi/close vào helper best-effort, kiểm trạng thái kết nối nếu có, và vẫn bắt RuntimeError/WebSocketDisconnect hoặc lỗi transport khi send/close do có race sau kiểm state. Log lỗi xử lý gốc phía server, không để lỗi thông báo che nó. Dùng finally cho cleanup tham chiếu/session nếu cần; không gọi finish/offline khi client đã ngắt. CatalogUnavailableError cũng gửi không bọc nên cần dùng cùng helper. Không bắt CancelledError để nuốt hủy task.

## Kiểm thử và tái lập

- `testing/e08_load/test_known_bugs.py`:2 unittest kiểm hành vi lỗi hiện tại (assert lỗi tái hiện), không phải test xác nhận bản sửa đã pass.
- `run.py --phase D --out <OUTPUT-container>` cũng chạy assertion và lưu D_B1B2.json.
- Dùng cùng Docker mounts/env ở README.md, đổi phần script cuối thành:

```sh
-m unittest vectoriis.modules.speech.testing.e08_load.test_known_bugs -v
```

## Hạn chế và đầu ra

Test B2 dùng transport giả để tạo lỗi xác định, không tái hiện mạng kernel/TCP/WebSocket server thật. B1 kiểm pipeline/hậu xử lý thật, không nhận dạng lại audio. Code sản phẩm không sửa, không commit, không tích hợp. Output `testing/outputs/E08/20261202-task07/D_B1B2.json` và unittest.log; sửa tối thiểu chỉ là mô tả chờ giai đoạn duyệt.
