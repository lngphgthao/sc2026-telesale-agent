# E2E — Hậu xử lý trên stack thật (TASK-11)

- **Trạng thái:** xong, chờ review. **Ngày:** 2026-12-02, UTC+7. **Thực hiện:** Codex.
- **Commit nền:** `4eb1d140df606c101263568b13b4f5e821778e1e`; I-1 hiện tại là thay đổi chưa commit đã qua REVIEW-10.
- **Giả thuyết:** catalog/QWEN/hậu xử lý thật có làm Stop→final vượt 1 giây dù raw ASR có guard 900 ms?

## Kết luận

120 wave / 180 phiên TCP thật: **0/180 final ≥1 giây**, p95 toàn tập **438.352 ms**, max **941.898 ms**. Đây là Stop gửi→final nhận, chưa gồm click/capture/render trình duyệt.
Hậu xử lý router p95 **90.435 ms**, max 193.521 ms, có chi phí quan sát/ghi JSONL. **Trong môi trường này QWEN không chạy**: auto effective=False, thiếu model và llama-server; không có endpoint QWEN cấu hình.
Chọn **d=80, a=100**. Riêng 30s: d=0/60; không coi số đo độ trễ là bằng chứng mọi cuộc đều hưởng chất lượng offline.

## A — Stack và cấu hình thực tế

- Trước đo có `db` (PostgreSQL), `rest` (PostgREST), `supabase-api` (nginx), `qdrant`. Khởi động thêm backend bằng Compose; frontend không chạy. Bốn dependency giữ nguyên. Không chạy init/download/build model.
- Dùng `compose.yaml` + `compose.gpu.yaml` như stack đã có; image `sc2026-api:gpu`, SHA256 `a4d333eeaf94d2c92fa0fa67974ea8a838a2f3204a6d251bc0cbc4a10b71dc98`. Image cache có trước I-1 nên testing override gắn mã hiện tại read-only, chạy launcher quan sát rồi **app FastAPI/lifespan thật**, không gọi trực tiếp handler thay TCP.
- Một process uvicorn trong Python PID1, `workers=1`, không reload; native worker threads không phải process API thêm. `process.json` ghi argv/RSS, không environment. Docker có 12 logical CPU, tổng RAM khoảng5,67GiB; không đổi quota tài nguyên. ASR provider CPU; BGE-M3 đã warm và loaded `cuda:0` (`startup.jsonl`), RAG combo/BGE bật; không phát tải chat/RAG đồng thời.
- Catalog là **SQL trực tiếp PostgreSQL `public.products`**, đọc sku/name/category qua SQLAlchemy; 40 sản phẩm, cache TTL300s/RLock theo process. Không dùng `reference/catalog/products.json`, không qua HTTP PostgREST cho bước này. Không reset/seed cache; TTL hết tự nhiên trong lượt chạy.
- `ASR_QWEN_ENABLED=auto`, request timeout3s; model/binary/URL đều không có. Không có llama-server inference. Không tự bỏ QWEN hoặc thay config; chỉ phép thử phụ có cờ1 trong process riêng, xem phần B.
- Streaming tail1s, beam4/threads2, chunk≈85ms; offline d int8/beam4/threads4/padding0,2s; OFFLINE=1, K1 không queue, max2 phiên, short≤30s, raw deadline900ms, idle20s/audio120s/wall180s. Giá trị parse thật lưu `effective_safe.json`.
- Client là container Compose riêng, kết nối TCP `ws://backend:8000/api/transcriptions/stream` trên bridge network. Origin lấy đúng allowlist, ticket ký đúng định dạng/HMAC chỉ ở RAM. **Token nội bộ hiện rỗng**, router chấp nhận development mode: không chứng minh ticket endpoint/khóa bắt buộc trong production. Không gọi Next ticket route hoặc đo đường browser/host port.

## B — Thời gian hậu xử lý, catalog và QWEN

Các bảng dùng ms; p50=median, p95=nearest rank ceil(0,95×n), giữ đủ denominator. `server_final.jsonl` là số router gốc; `phases.jsonl` lấy timing trả về từ finalize_segments nguyên trạng.

### B.1 — 180 lần finalize trên API thật

| Pha | n | p50 / p95 / max (ms) |
|---|---:|---:|
| Router postprocess (gồm threadpool/observer) | 180 | 45.596 / 90.435 / 193.521 |
| build_turns | 180 | 8.728 / 28.308 / 129.777 |
| catalog | 180 | 14.216 / 34.241 / 151.508 |
| qwen_correction | 180 | 0.401 / 2.949 / 7.773 |
| entities | 180 | 7.911 / 17.865 / 49.878 |
| callbacks | 180 | 0.014 / 0.024 / 0.076 |
| numeric_text | 180 | 0.760 / 4.350 / 9.068 |

| Pha, phân nhóm theo lần catalog đầu của phiên | cold n=1, p50/p95/max | warm n=173, p50/p95/max | expired n=6, p50/p95/max |
|---|---:|---:|---:|
| build_turns | 50.136 / 50.136 / 50.136 | 8.360 / 27.831 / 129.777 | 19.045 / 37.272 / 37.272 |
| catalog | 10.959 / 10.959 / 10.959 | 14.216 / 33.868 / 151.508 | 16.888 / 41.527 / 41.527 |
| qwen_correction | 0.229 / 0.229 / 0.229 | 0.402 / 3.539 / 7.773 | 0.392 / 0.519 / 0.519 |
| entities | 49.878 / 49.878 / 49.878 | 7.982 / 17.865 / 28.918 | 6.889 / 12.891 / 12.891 |
| callbacks | 0.076 / 0.076 / 0.076 | 0.014 / 0.024 / 0.035 | 0.015 / 0.017 / 0.017 |
| numeric_text | 0.747 / 0.747 / 0.747 | 0.785 / 4.788 / 9.068 | 0.577 / 1.003 / 1.003 |

`qwen_correction` ở đây chủ yếu kiểm tra enabled, **không phải QWEN inference**. Pha có tên catalog không chứa toàn bộ catalog I/O: build_turns có thể gọi get_products trước. Observer ghi JSONL trong wrapper catalog làm tăng pha này; không trừ chi phí đó khỏi raw latency hoặc dùng nó làm thời gian SQL.

### B.2 — get_products thật, không tính phần ghi JSONL sau lời gọi

| Trạng thái trước call | Số call | p50 / p95 / max (ms) |
|---|---:|---:|
| cold | 1 | 17.900 / 17.900 / 17.900 |
| warm | 353 | 0.002 / 0.003 / 0.053 |
| expired | 6 | 9.019 / 26.970 / 26.970 |

Một finalize có thể gọi catalog nhiều lần; không nhầm số call với số phiên. cold chỉ một mẫu: p95 bằng chính mẫu, không có ý nghĩa dự báo đuôi. expired nghĩa là thấy hết hạn trước khi lấy dữ liệu; caller đồng thời có thể chờ cùng một refresh dưới lock, không mặc định mỗi dòng là một SQL query riêng.

| Catalog ở lần truy cập đầu của phiên | Phiên | Finalize p50/p95/max | Stop→final p50/p95/max | ≥1s |
|---|---:|---:|---:|---:|
| cold | 1 | 121.690 / 121.690 / 121.690 | 312.124 / 312.124 / 312.124 | 0 |
| warm | 173 | 35.157 / 64.410 / 166.802 | 161.541 / 441.656 / 941.898 | 0 |
| expired | 6 | 50.266 / 61.906 / 61.906 | 119.695 / 330.983 / 330.983 | 0 |

### B.3 — Đo phụ không wrapper, catalog PostgreSQL thật

Sau khi TCP kết thúc, `docker compose exec backend` tạo process đo phụ dùng nguyên finalize_segments và DB thật: cùng20 câu ASR S3 hợp lệ/khác nhau như phần0 I-1 ×5 lần. Đây là chữ ASR sẵn có, không sửa ref_text, không thay audio; không phải 100 phiên WebSocket mới. Cache/pool của process này lạnh riêng, không thay cache của app đang phục vụ.

| Chế độ process phụ | Nhóm | n | Finalize p50 / p95 / max (ms) |
|---|---|---:|---:|
| Cấu hình thật auto | cold | 1 | 501.717 / 501.717 / 501.717 |
| Cấu hình thật auto | warm | 99 | 5.637 / 7.648 / 11.861 |
| Cờ QWEN=1, thiếu assets | cold | 1 | 239.949 / 239.949 / 239.949 |
| Cờ QWEN=1, thiếu assets | warm | 99 | 23.895 / 32.056 / 40.777 |

Process phụ không chạy app lifespan/BGE warmup, DB pool/cache riêng, tắt logging trong chính process đo để tránh ghi nội dung. Lần auto cold501.717ms có build_turns461.257ms (gồm lần truy cập catalog đầu); không phải cold này trên API đã warm pool. Không lấy hiệu giữa bảng TCP và bảng phụ làm số overhead quan sát vì khác process, văn bản và mức cạnh tranh.

Thử bật giả định chỉ trong process phụ: enabled=True, `_base_url` trả `QwenUnavailable` sau 0.709 ms. **Không dựng được QWEN inference vì thiếu model/binary**; không tải model theo lệnh cấm. Timing cờ1 chỉ là nhánh thiếu tài nguyên/cooldown, không suy ra latency QWEN thật hoặc timeout3s.

## C — TCP WebSocket, phát đúng nhịp và Stop cùng lúc

Nguồn là file timing5/15/30s đã có từ S1/D01, mono16kHz PCM16→float32 little-endian, gói1360 mẫu≈85ms, gói cuối ngắn tương ứng. Giữ SHA/provenance cũ trong data/timing/provenance.json; không dùng mic thu trực tiếp, không chấm WER mới. Mỗi cell20 wave, N2 có40 phiên, tổng120 wave/180 phiên. Không tăng tốc replay. Đồng hồ client perf_counter; Start/Stop barrier cho N2; thứ tự5→15→30, N1→N2, giữ cache/model/history admission liên tục.

| Cell | Wave / phiên | Client p50 / p95 / max (ms) | ≥1s | d / a | Lý do | p95 max theo wave |
|---|---:|---:|---:|---:|---|---:|
| N1/5s | 20 / 20 | 179.991 / 295.661 / 312.124 | 0 | 20 / 0 | offline:20 | 295.661 |
| N2/5s | 20 / 40 | 133.385 / 212.263 / 223.186 | 0 | 20 / 20 | busy:20, offline:20 | 220.092 |
| N1/15s | 20 / 20 | 347.273 / 495.244 / 874.191 | 0 | 20 / 0 | offline:20 | 495.244 |
| N2/15s | 20 / 40 | 214.334 / 457.897 / 480.230 | 0 | 20 / 20 | busy:20, offline:20 | 468.062 |
| N1/30s | 20 / 20 | 94.955 / 118.377 / 941.898 | 0 | 0 / 20 | timeout:1, budget:19 | 118.377 |
| N2/30s | 20 / 40 | 138.207 / 227.954 / 251.698 | 0 | 0 / 40 | budget:40 | 239.409 |

### C.1 — Tách server và phần chênh TCP/WebSocket

| Cell | Streaming p95 | Offline wait p95 | Postprocess p95 | Server total p95 | Residual p50/p95/max |
|---|---:|---:|---:|---:|---:|
| N1/5s | 61.708 | 156.481 | 59.082 | 294.143 | 1.321 / 4.804 / 7.968 |
| N2/5s | 56.656 | 117.168 | 49.322 | 209.997 | 1.964 / 5.129 / 10.040 |
| N1/15s | 29.655 | 425.816 | 64.068 | 494.537 | 1.260 / 6.679 / 6.908 |
| N2/15s | 40.384 | 359.407 | 64.774 | 455.950 | 2.081 / 3.453 / 10.977 |
| N1/30s | 68.958 | 0.000 | 47.416 | 116.027 | 1.475 / 2.350 / 13.484 |
| N2/30s | 80.522 | 0.000 | 105.990 | 226.617 | 1.764 / 2.907 / 3.038 |

Residual toàn tập p50/p95/max=1.676 / 4.804 / 13.484 ms, min=-3.266 ms. Đó là client-total trừ router-total theo request_id: gồm TCP, dispatch ASGI, lịch client và quy ước server log sau send; **không phải phép cô lập network RTT**. Giữ cả số âm nhỏ. Các p95 không cộng được với nhau; offline_ms là thời gian chờ của request, không phải service của native job tiếp tục sau timeout.
N2 Stop spread p50/p95/max=0.083 / 0.224 / 0.295 ms. Packet scheduling lateness max=15.157 ms; không tính latency final từ Stop dự kiến để che trễ gửi. Thời gian load model trước ready không nằm trong Stop→final.

### C.2 — Các phiên chậm nhất (không ghi chữ nhận dạng)

| N / audio / wave / lane | Stop→final | mode/reason | streaming / offline / postprocess | Catalog |
|---|---:|---|---:|---|
| 1 / 30s / 1 / 0 | 941.898 | a/timeout | 49.639 / 851.048 / 38.681 | warm |
| 1 / 15s / 8 / 0 | 874.191 | d/offline | 43.315 / 791.425 / 36.904 | warm |
| 1 / 15s / 2 / 0 | 495.244 | d/offline | 24.188 / 425.816 / 43.541 | warm |
| 2 / 15s / 11 / 1 | 480.230 | d/offline | 32.071 / 396.856 / 49.709 | warm |
| 2 / 15s / 14 / 0 | 468.062 | d/offline | 31.587 / 358.300 / 76.155 | warm |

Lượt30s đầu thử d rồi timeout theo raw deadline; native job vẫn giữ slot tới lúc xong. Sau đó history/estimate30s khiến các lượt budget fallback sớm. Không reset history để ép d hay làm đẹp tỷ lệ. Khác I-1 cũ (socket RAM/catalog snapshot): không quy nguyên nhân nhân quả cho BGE chỉ từ hai lượt khác thời điểm/môi trường.

## D — Quyết định I-2 và giới hạn kết luận

1. **Hậu xử lý thật:** p95 router=90.435 ms, không có QWEN inference; B.3 bổ sung process không wrapper với DB pool/cache lạnh riêng, không cô lập chính xác overhead. Catalog TTL/cold trên API không làm final vượt1s ở các mẫu đã đo.
2. **Mục tiêu trong lượt đo:** đạt với 0/180 phiên≥1s, max=941.898 ms. Điều kiện: QWEN vắng, DB nội bộ này, một API process, N≤2, BGE warm nhưng không tải chat/RAG đồng thời, bridge TCP một máy; không là cam kết mọi hoàn cảnh/production/browser.
3. **I-2:** chưa có bằng chứng cần bỏ QWEN/snapshot catalog chỉ để sửa độ trễ quan sát ở cấu hình này. Nếu yêu cầu cam kết cứng dưới1s cả khi QWEN bật, DB chậm hoặc tải khác, vẫn cần duyệt I-2 về hậu xử lý có ngân sách/fallback; chưa có số inference để duyệt bỏ QWEN dựa trên chất lượng/latency. Không tự triển khai I-2.
4. **Ngân sách900ms:** raw timeout có thể tiêu gần hết900ms rồi mới hậu xử lý và gửi mạng, nên không tự bảo đảm SLA1s. Nếu chỉ hiệu chỉnh budget, ngưỡng phải dành phần đo hậu xử lý + dispatch/network + dự trữ; đây là đề xuất cần đo lại, không sửa env. Với30s, fallback giữ latency nhưng không mang chất lượng d; giảm raw deadline tiếp sẽ không khôi phục chất lượng offline30s. Catalog snapshot chưa là nút thắt ở số đo DB này. Khi bổ sung QWEN assets, phải đo lại và duyệt nhánh mic trước khi suy rộng kết quả.
Ví dụ dự trữ bảo thủ từ max đã thấy: 1000−193.521−13.484−20≈772.995ms cho raw, tức khoảng770ms để đưa ra đo lại nếu cần thêm biên. Đây **không phải cấu hình đã qua nghiệm thu**, các max không nhất thiết đồng thời, và giảm raw budget vẫn không chặn được QWEN/SQL không có deadline. Không thay900ms trong task này.

## Sai khác, hạn chế và nghiệm thu

- Backend thật/DB thật/TCP thật, nhưng launcher quan sát và source mount thay CMD uvicorn/image code cũ; function output/setting/cache logic nguyên trạng. Observer có ghi file vào bind mount Windows, tăng latency. Không suy số đo này thành uninstrumented SLA.
- Có một smoke5s và một kết nối setup lúc backend chưa listen, lưu riêng smoke/ và setup_connection_refused.jsonl; không tính vào120 wave. Client chính đợi readiness trước khi chạy; không loại phiên chậm/lỗi trong ma trận. Full summarizer assert đủ180 unique IDs,20 wave/cell,0 lỗi transport và join đủ server/phase.
- Một máy, timing audio cắt từ nguồn có sẵn; không thu mic thật, không render/click browser, không đi qua frontend proxy/Internet/TLS, không tải RAG/chat đồng thời, không soak nhiều giờ. N2 p95 vừa pooled40 phiên vừa max20 wave. Catalog cold n1; expiry số mẫu nhỏ. Không giả định QWEN thiếu tài nguyên có chi phí như QWEN thật.
- Không chạy lại toàn pytest/npm vì không sửa sản phẩm/frontend; có2 kiểm thử thống kê/guard bộ đo trên Linux và AST parser. Sandbox Windows từ chối tempfile ở lần unit-test đầu; chạy Linux pass, không nới test. Kiểm SHA256232 file source/config trước/sau và scan bí mật trong audit.json; model/audio/data kiểm mtime từ trước lúc đo (không có content hash trước task).

## Đầu ra và tái lập

- Code: testing/e2e_stack/{server,client,postprocess,summarize,report,audit,test_summarize}.py, compose.measure.yaml, README.md.
- Kết quả: testing/outputs/E2E/20261202-stack/. JSON số liệu không chứa transcript/ticket/API key. summary.json, joined_rows.json, client.jsonl, server_final.jsonl, phases.jsonl, catalog_calls.jsonl; startup/process/effective_safe; hai postprocess JSON; audit.json.
- Lệnh chính/tái lập/cleanup trong [README bộ đo](../testing/e2e_stack/README.md). Chạy summary ở chế độ đầy đủ sau120 wave; report dựng từ JSON, không chép số thủ công. Sau đo dừng/xóa riêng container backend đo, giữ bốn dependency như trước. Không build/deploy/commit hay đổi nhánh; config/compose/product/audio/ref/model nguyên trạng. Bước tiếp theo: review TASK-11 và người dùng quyết có cần I-2 với điều kiện vận hành rộng hơn không.
