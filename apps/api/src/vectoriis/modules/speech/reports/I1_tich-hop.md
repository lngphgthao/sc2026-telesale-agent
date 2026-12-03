# I-1 – Tích hợp tail, final offline và giới hạn phiên

- **Ngày:** 2026-12-02 · **Người thực hiện:** Codex. Working tree, không commit/đổi nhánh.
- **Phạm vi:** TASK-10 / REVIEW-09; I-2 hoãn. Giữ ScriptProcessor/DSP/resampler, QWEN/catalog hiện tại. Audio>30s dùng streaming; không VAD, watchdog, streaming_final hoặc sửa alias.
- **Môi trường:** Docker sc2026-api:gpu / CPU i5-12450HX, 12 logical CPU, trần thử4GiB/no-swap, mạng tắt, repo read-only trừ testing. Chưa chạy backend cùng BGE-M3/RAG hoặc đo click-to-display qua trình duyệt.
- **Bằng chứng:** `testing/outputs/I1/20261202-I1/`. Cấu hình QWEN auto, request timeout3s; catalog snapshot40 sản phẩm được TASK-10 cho phép. Không lấy đây làm số đo Supabase cold/TTL refresh.

## Kết luận

Phần0: hậu xử lý100 lượt, p95 **12.096ms**, median7.274ms, max76.439ms. QWEN giữ auto nhưng effective=False: container thiếu model và llama-server, không có inference QWEN trong số đo này. Native parity tất cả clip khớp. Đo thật120 wave /180 phiên, chọn d **103/180**, a **77/180**; số final server≥1s: **0**.

**Đạt8 gate trong môi trường thử ghi bên dưới**; chưa chứng minh client click→display<1s hoặc khi QWEN thật được cài/khởi chạy.

## Phần 0 — Đo trước khi sửa

20 text ASR thật khác nhau từ90 take S3 hợp lệ (ưu tiên câu có tên rồi bổ sung câu khác), mỗi text5 lần liên tiếp. Chỉ định ID trong postprocess_before.json; không log/paste nội dung/SĐT vào báo cáo hoặc server log. Gọi finalize_segments nguyên trạng trước sửa (hash pipeline cũ lưu trong environment), một segment C/declared_customer_micro. Giữ QWEN auto và timeout3s, không dùng batch_environment vì helper đó tắt QWEN.

“Lạnh” là lần đầu mỗi text; chỉ lần đầu toàn process là cold import/cache thực, không reset model mỗi lần. Snapshot catalog đã nạp trước đồng hồ nên catalog I/O mạng không được đo. QWEN auto effective=False do model/binary vắng mặt; pha qwen_correction gồm kiểm tra enabled, không được gọi là thời gian inference QWEN. Nếu môi trường sau này có model/binary/URL thì phải đo lại. Ngưỡng p95≥300ms của TASK-10 không được hạ hoặc bỏ qua.

| Nhóm | n | median ms | p95 ms | max ms |
|---|---|---|---|---|
| all | 100 | 7.274 | 12.096 | 76.439 |
| first/text | 20 | 8.543 | 13.165 | 76.439 |
| repeat2–5 | 80 | 7.058 | 10.571 | 12.327 |

| Pha | median ms | p95 ms | max ms |
|---|---|---|---|
| build_turns | 1.271 | 2.695 | 23.908 |
| catalog | 0.002 | 0.005 | 0.009 |
| qwen_correction | 1.795 | 3.472 | 12.791 |
| entities | 3.365 | 5.320 | 38.489 |
| callbacks | 0.006 | 0.010 | 0.312 |
| numeric_text | 0.474 | 0.888 | 1.237 |

## File sản phẩm đã đổi

| File | Thay đổi |
|---|---|
| streaming/recognizer.py | Tail zero trực tiếp native, không đếm mẫu/buffer; finish idempotent, raw_final, snapshot PCM bounded120s, cleanup |
| streaming/finalizer.py (mới) | Config validate khi router import ở startup; d int8 beam4/threads4/pad0,2, cache/warm trước ready; try-acquire K1 queue0; guard0,04+0,026L và M1/1,25 + lịch sử; timeout chỉ bỏ chờ, native giữ slot và thu exception muộn |
| api/routers/transcriptions.py | N2, idle20/audio120/wall180; lỗi1007/1009, ASR_BUSY1013; final a/d + notice; hậu xử lý vẫn thật/nguyên hành vi QWEN; finally cleanup; safe send/close B2; log số liệu không nội dung |
| pipeline.py | B1: hai điểm cùng helper đổi ngày sang Asia/Ho_Chi_Minh, reject naive; không sửa hậu xử lý QWEN/catalog/alias |
| config.env | Thêm11 biến I-1; ASR_FINAL_OFFLINE giữ0 trong khi đo/test; quyết định cuối ghi ở phần8 |
| use-streaming-asr.ts, conversation-pane.tsx | onNotice dùng thông báo hiện có, không làm mất final; stop/resampler/DSP/ScriptProcessor không đổi; không watchdog/event mới |

Đường upload/file chỉ chạm hai phép lấy ngày B1. Không import testing vào sản phẩm. Nhận final >30s chỉ a, không gọi VAD. Buffer offline không chứa tail/pad; số mẫu thật và duration giữ nguyên. Quota/slot là theo một process, chưa có phối hợp nhiều worker và không tăng worker/đổi Compose.

## Kiểm tra bắt buộc 1–4 — Parity native

| Tập/mode | Số clip | Trùng text | WER % | TailDel % |
|---|---|---|---|---|
| S1/current | 4 | 4 | 14.683153 | 75.000000 |
| S1/a | 4 | 4 | 14.064915 | 0.000000 |
| S1/d | 4 | 4 | 10.355487 | 0.000000 |
| S2/current | 28 | 28 | 24.516129 | 96.428571 |
| S2/a | 28 | 28 | 13.709677 | 0.000000 |
| S2/d | 28 | 28 | 9.516129 | 0.000000 |
| S3/a | 90 | 90 | 17.262970 | 0.000000 |
| S3/d | 90 | 90 | 10.554562 | 0.000000 |

current chạy tail0/offline0; a chạy tail1; d gọi hàm sản phẩm decode_offline trực tiếp để so chất lượng, không lách quota của router. S3 dùng đúng90 ID còn lại, không sửa selected/ref/audio; tất cả so raw text cache E01/E05/E06. Nguồn E01 S1=20261201-151716, S2=short-20261201-151805; E05=20261201-224132; E06=20261202-095555. accuracy_summary.json/accuracy_*.json giữ từng kết quả. Đánh giá a/d độc lập không phải chất lượng chính sách trộn thực tế.

## Kiểm tra 5–6 — Admission, độ bền, B1/B2

Các test sản phẩm test_asr_streaming_final.py / test_asr_streaming_limits.py / test_asr_callback_timezone.py kiểm hai Stop try-acquire, native job giả2s timeout nhưng không nhả slot/không tạo job thứ hai; gói rỗng/lẻ/NaN/oversize/cross120s, đúng120s không tính zero vào duration, phiên3 bị từ chối, idle20/wall180 dùng clock giả; B1 hai timezone và naive; B2 socket đóng không có exception phụ. Không giữ assertion cũ “phải lỗi” của test minh họa làm tiêu chí bản sửa.

50 lần disconnect sau5 warmup với handler/model thật: RSS **280.367188→280.378906MiB**, tăng **0.011719MiB** (trần5MiB); wrapper session còn sống **0**, quota cuối **0**. Đây là test ngắn, không chứng minh không leak native nhiều giờ; socket giả, không TCP. Chi tiết disconnect.json.

## Kiểm tra 7 — Phát thực và hậu xử lý thật

N1/N2 ×5/15/30s,20 wave/cell, tổng120 wave/180 phiên. Producer độc lập gửi1360 mẫu/85ms theo absolute clock, Stop cùng mốc từng wave. Timestamp t0 **tại server nhận Stop**, cuối là send_json(final) của router; không phải click browser, TCP hay tổng queue trước server nhận Stop. Gọi finalize_segments thật, không mock; catalog snapshot, QWEN auto như Phần0. Test bật offline=1 rõ ràng trong tiến trình thử, không đổi mặc định config để lách gate. Hậu xử lý không bị bỏ qua hoặc cutoff theo I-2.

| Cell | Phiên | p50 ms | p95 ms | max ms | d | a | >=1s |
|---|---|---|---|---|---|---|---|
| N1/5s | 20 | 182.013 | 394.211 | 677.759 | 20 | 0 | 0 |
| N2/5s | 40 | 143.512 | 221.182 | 320.479 | 20 | 20 | 0 |
| N1/15s | 20 | 325.581 | 420.860 | 454.008 | 20 | 0 | 0 |
| N2/15s | 40 | 116.609 | 412.810 | 710.459 | 20 | 20 | 0 |
| N1/30s | 20 | 721.496 | 796.634 | 828.376 | 20 | 0 | 0 |
| N2/30s | 40 | 79.222 | 800.159 | 827.450 | 3 | 37 | 0 |

Nguồn timing_rows.json/timing_summary.json, realtime.log và verify_server.log. Native service riêng ghi asr_offline_job; request log có audio_s/mode/reason, streaming_ms/offline_ms/postprocess_ms/estimate_ms/total_stop_ms/active_sessions. Với job timeout offline_ms là thời gian caller đã chờ; service_ms trong log native là thời gian thật tới khi job hoàn tất. Không diễn giải service_ms một mình là Stop→final.

## Kiểm tra 8 — Toàn test

Backend: **282 passed**, exit0; frontend **32 pass**, exit0; npm run typecheck exit0. Nguồn pytest-full.log/npm-test.log/typecheck.log và command_status.json. Test hook mới chạy logic hook thật với React/socket doubles, không phải kiểm browser giao diện bằng mắt.

Thiết lập lần đầu: Docker Desktop đang tắt nên đã khởi động đúng bản cài user. Frontend thiếu node_modules: npm ci --ignore-scripts theo lockfile (không sửa lock/package.json), cache đặt trong outputs/I1; npm test cần quyền chạy child process vì sandbox EPERM, đã chạy lại bình thường. Lượt pytest đầu để tmp trong repo làm test wheel cô lập vẫn tìm được config.env ở ancestor; giữ log pytest-full-repo-temp.log rồi chạy lại toàn suite với /tmp/i1-pytest ngoài repo, không sửa test/assertion hay paths.py để qua.

## Cách đọc log lượt nói thật

Sau khi triển khai/restart mã đã duyệt (TASK-10 không tự deploy), từ repo chạy PowerShell:

```powershell
docker compose logs --no-color backend | Select-String 'asr_stream_final'
```

Mỗi dòng có audio_s (độ dài PCM khách), mode=a/d, reason=disabled/long_audio/budget/busy/timeout/offline_error/empty/offline hoặc giới hạn; các *_ms là từng bước. Lọc audio_s để biết lượt thường5/15/30 hay dài hơn30s; đếm mode để lấy tỷ lệ d. So estimate_ms với offline_ms khi hoàn tất và native service_ms khi timeout. Diff cuối bổ sung sent=True/False: sent=False là socket đã mất/đóng, không đếm là final giao thành công; các wave thành công trong benchmark đều có timestamp send. total_stop_ms≥1000 là vi phạm thời gian server, phải báo chứ không loại dòng. request_id là UUID ngẫu nhiên; log không ghi raw text, PCM, SĐT hoặc transcript. Log test dùng fixture không phải bằng chứng lượt nói thật đã thu mới.

## Tái lập và giới hạn

Code đo ở testing/i1_integration/{postprocess_before,run,report}.py. postprocess_before chỉ dùng trước sửa; không chạy lại và gọi là số đo “trước” sau khi đã đổi pipeline. run.py --phase accuracy|disconnect|timing (verify=disconnect rồi timing); source mount read-only, testing writable, --env-file config.env, PYTHONPATH=/app/apps/api/src và PYTHONDONTWRITEBYTECODE=1. Thư mục output cố định phiên này; đổi khi đo lại để không ghi đè chứng cứ. Chạy report.py local với --root để tổng hợp, không inference lại.

Chưa đo full backend+BGE-M3/RAG, catalog cold/TTL, QWEN inference khi model/server có mặt, mạng thật/browser click-to-display, AudioWorklet hoặc nhiều người/micro. Chỉ quota theo một process. I-2 giữ nguyên hoãn; không nới yêu cầu dưới1s thành chỉ p95<1s. Nếu sau này QWEN/catalog làm chậm, giữ hành vi và chờ người dùng quyết I-2, không tự tắt QWEN.

## Quyết định cấu hình, việc còn lại

Mặc định hiện tại **ASR_FINAL_OFFLINE=1**. Giữ tail/B1/B2/giới hạn khi cờ0. Không commit, đổi nhánh hoặc deploy; bàn giao người dùng/review diff. Trạng thái8 gate và quyết định bật chỉ chốt sau khi tất cả lệnh kiểm tra hoàn tất; không suy pass từ một subset.

Sau khi8 gate pass đã bật mặc định1 theo TASK-10, rồi smoke fresh process cả on/off: default-on-smoke.log trả d, default-off-smoke.log với env override0 trả a/reason=disabled. File preflight của loader và mức INFO cho telemetry không đổi thuật toán nhận dạng; smoke mới chạy trên diff cuối. protected_check.json xác nhận671 file ngoài phần sản phẩm được phép sửa giữ nguyên (gồm toàn bộ raw/S3/metadata/ref/scorer đã khóa); Compose/resampler/package-lock không đổi.
