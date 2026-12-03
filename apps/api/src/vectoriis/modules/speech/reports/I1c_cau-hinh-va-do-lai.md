# I-1c — Cấu hình 20s/750ms và đo lại stack thật

- **Trạng thái:** đo/test xong, đạt gate 0 phiên ≥1s; chờ review.
- **Ngày:** 2026-12-02, UTC+7 · **Thực hiện:** Codex · **Commit nền:** `4eb1d140df606c101263568b13b4f5e821778e1e`; chưa commit.

## Kết luận

160 wave / **220 phiên TCP**, **0/220 final ≥1s**, client p95 **587.707ms**, max **746.986ms**. Không bỏ phiên chậm, không warmup ASR/hậu xử lý thêm, không reset catalog/history. Chọn d=98, a=122.
Riêng20s: N1 d=20/20, N2 d=17/40. 25s/30s dùng a/long_audio như cấu hình. Ngưỡng20s chỉ quyết định final offline, **khách vẫn nói tối đa120s/phiên**, không cắt ở20s.

## Hai biến cấu hình và kiểm tra

| Biến | Trước TASK-13 | Sau TASK-13 |
|---|---:|---:|
| ASR_FINAL_SHORT_MAX_S | 30 | 20 |
| ASR_FINAL_RAW_DEADLINE_MS | 900 | 750 |

Chỉ hai biến này đổi trong config.env, thêm hai comment ngắn: audio dài dùng streaming, session cap120s; dành250ms cho hậu xử lý/transport. Không đổi code sản phẩm hay mặc định `StreamSettings()`30s/900ms. Compose env_file cấp đúng20/750 cho process; from_env parse/validate thành short_s20.0/raw_deadline_s0.75 trong effective_settings.json, whitelist hai biến từ /proc/1/environ xác nhận backend PID1 trong backend_process_settings.json. TTL600s/K1/no queue/tail1s/thread/DSP/QWEN giữ nguyên.

### Pytest backend

**307 pass**,1 warning Qdrant local như cũ. Không sửa test/assertion. Các test TTL/seed nhận30s và `replace(StreamSettings(),offline=True)` đang kiểm **mặc định code**30s/900ms, không cấu hình triển khai; giữ nguyên theo phiếu. Test timeout dùng deadline0,12s giả lập như trước. Test config_rejects_unsafe_limits vẫn từ chối1000ms. Không test nào fail do đổi hai biến.
Cụ thể trong test_asr_streaming_final.py: test_slow_sample_expires_and_next_request_probes_at_600s, test_many_normal_samples_and_one_slow_sample_do_not_block_probe, test_empty_history_preserves_seed_and_concurrency_multiplier và test_long_audio_never_calls_offline có mốc30/31s hoặc cấu hình mặc định. Những giá trị này vẫn đúng với default trong code; effective_settings.json và các cell20/25/30 kiểm cấu hình triển khai mới.

### Frontend và parser log

**npm test32 pass**, typecheck exit0. Parser log riêng4 unittest pass: ranh giới5/15/20/30s, ≥1000 đúng bằng ngưỡng, p95 nearest rank, trùng/xung đột/malformed, UUID bị che một phần và không xuất text/ticket. Không sửa frontend hay test backend/frontend hiện có.

## Môi trường và dữ liệu

- Backend FastAPI thật qua compose.yaml + compose.gpu.yaml và testing override compose.i1c.yaml, image sc2026-api:gpu; source hiện tại/models gắn read-only, output riêng. Một process uvicorn, BGE-M3 startup warm/loadedCUDA như stack thật; không tạo tải chat/RAG. Không chạy init/build/download model. Client container riêng trên bridge TCP, Origin hợp lệ, ticket chỉRAM; token nội bộ rỗng/development mode như trước.
- Catalog SQL PostgreSQL public.products40 sản phẩm, TTL300s tự nhiên; không snapshot/seed cache. QWEN setting=auto, effective=False, model/binary/URL không có; không bỏ QWEN hay dựng model giả. Số đo không bao gồm QWEN inference.
- D01 timing-only mono16kHz PCM16→float32, gói1360 mẫu≈85ms, Stop barrier N2. Các file5/15/30s và provenance cũ giữ nguyên. Tạo mới20s/25s đúng prefix PCM từ S1/D01, đối chiếu prefix30s cũ giống từng mẫu; provenance_I1c.json có SHA nguồn/clip, không sửa ref_text/metadata/audio gốc.
- Thứ tự N1:5,15,20,25,30; rồi N2:5,15,20, mỗi cell20 wave; tổng45 phút audio phát thời gian thực trước chi phí setup. Không có smoke/warmup bổ sung hoặc nghỉ để ép TTL. Catalog/history dùng liên tục, có thể tự hết hạn theo thời gian; giữ thứ tự này khi tái lập.
- Tái dùng nguyên observer/client TASK-11: raw timing gồm chi phí ghi JSONL bind mount Windows. Client Stop gửi→final nhận chưa gồm click/capture/render browser. Residual không phải pure RTT. Trước/sau khác thời điểm/độ ấm nên không suy causal chỉ từ thay đổi p95.

## Bảng 8 ô

P50=median; p95=nearest rank ceil(0,95n); đơn vịms. N1 có20 phiên/cell, N2 có40 phiên/cell; đủ20 wave/cell,220 request_id duy nhất,0 lỗi transport.

| Cell | Phiên | Client p50 / p95 / max ms | ≥1s | d / a | Lý do |
|---|---:|---:|---:|---:|---|
| N1/5s | 20 | 191.030 / 241.951 / 377.946 | 0 | 20 / 0 | offline:20 |
| N1/15s | 20 | 408.718 / 602.037 / 687.714 | 0 | 20 / 0 | offline:20 |
| N1/20s | 20 | 543.769 / 602.469 / 655.449 | 0 | 20 / 0 | offline:20 |
| N1/25s | 20 | 94.709 / 105.732 / 114.376 | 0 | 0 / 20 | long_audio:20 |
| N1/30s | 20 | 89.041 / 94.710 / 98.538 | 0 | 0 / 20 | long_audio:20 |
| N2/5s | 40 | 146.965 / 264.354 / 340.348 | 0 | 20 / 20 | offline:20, busy:20 |
| N2/15s | 40 | 110.962 / 134.481 / 624.552 | 0 | 1 / 39 | offline:1, busy:1, budget:38 |
| N2/20s | 40 | 155.662 / 601.774 / 746.986 | 0 | 17 / 23 | busy:6, offline:17, budget:17 |

| Cell | Streaming p95 | Offline-wait p95 | Postprocess p95 | Server total p95 |
|---|---:|---:|---:|---:|
| N1/5s | 58.567 | 132.061 | 81.006 | 240.658 |
| N1/15s | 32.983 | 482.800 | 75.460 | 600.468 |
| N1/20s | 36.394 | 508.168 | 48.096 | 568.718 |
| N1/25s | 69.424 | 0.000 | 42.685 | 104.589 |
| N1/30s | 58.006 | 0.000 | 42.557 | 93.402 |
| N2/5s | 68.335 | 134.814 | 76.630 | 262.950 |
| N2/15s | 37.309 | 0.000 | 98.116 | 132.865 |
| N2/20s | 45.149 | 510.912 | 69.961 | 572.913 |

Ví dụ N2/15s wave2: estimate=737.562ms, 750−streaming≈718.968ms, nên guard chọn budget. Lịch sử mỗi bucket khác nhau; tỷ lệ d không nhất thiết giảm đều theo độ dài. P95 thấp hơn do nhiều final a không chứng minh native decode nhanh hơn; không tính điểm chất lượng offline cho các phiên đã fallback.

### Riêng20s và biên750ms

Seed20s là560ms khi một phiên; còn190ms trước khi tính streaming/dispatch trong hạn750ms. Khi vẫn còn2 phiên active tại lúc chọn, M1,25 thành700ms, chỉ còn50ms trước streaming/dispatch, nên budget fallback ở N2/20 là bình thường; không bypass guard để tăng d.

|20s|d/a|Admission margin proxy min/p50/max|Raw margin proxy khi d: min/p50/max|Final margin min (ms)|
|---|---:|---:|---:|---:|
|N1/20s|20/0|129.488 / 163.461 / 166.871|181.320 / 278.733 / 325.437|344.551|
|N2/20s|17/23|-36.803 / 2.609 / 19.207|89.936 / 269.165 / 334.688|253.014|

Admission proxy=750−streaming_ms−estimate_ms; raw proxy=750−streaming_ms−offline_wait_ms. Đây là chênh từ các pha log, **không phải đồng hồ deadline nội bộ chính xác**, còn dispatch/bookkeeping; giữ số âm nếu có. Final margin=1000−client latency là số đo client. Khi d không được chọn, offline_wait=0 không có nghĩa decode d nhanh. Nếu timeout, native có thể vẫn chạy và giữ slot sau final.

### Các phiên ≥1s và pha chậm

|N/audio/wave/lane|Client ms|reason|Streaming / offline-wait / postprocess ms|Catalog|
|---|---:|---|---:|---|
|Không có|—|—|—|—|

P95 hậu xử lý router toàn tập=85.035ms; residual client−server p50/p95/max=1.775 / 41.497 / 57.692ms. N2 Stop spread max=2.013ms, pacing lateness max=37.738ms. Các percentile không cộng được với nhau.

## Đọc log vận hành sau vài ngày

Từ root repo, PowerShell; --since 72h chỉ là ví dụ cửa sổ3 ngày (Docker chỉ giữ được log chưa bị rotate/mất khi recreate container):

```powershell
$script="apps/api/src/vectoriis/modules/speech/testing/i1_integration/asr_log_summary.py"
docker compose logs --timestamps --since 72h --no-color backend | Select-String "asr_stream_final request_id=" | ForEach-Object { $_.Line } | python $script
# Nếu cần lưu JSON tổng hợp, tạo thư mục output trước rồi thêm:
# ... | python $script --json apps/api/src/vectoriis/modules/speech/testing/outputs/I1c/usage_summary.json
```

Script in số final, phân bố độ dài ≤5,5–15,15–20,20–30,>30 theo n/share% (cận trên gồm dấu bằng); d/a vàd%, các reason; p95 total_stop_ms và số ≥1000; sent=True/False riêng. Đây là **server nhận Stop→send/log**, không phải client/browser latency, không phải mọi cuộc đã bắt đầu. Phiên mất kết nối trước final không có trong mẫu; sent=False vẫn nằm trong tổng nhưng có số đếm riêng. Báo malformed/conflict; không echo dòng lỗi, không lưu transcript/URL/ticket. Không archive log backend chưa lọc.
Thử pipeline thật phát hiện privacy filter sản phẩm có thể che12 chữ số trong UUID thành [PRIVATE_n]. Không sửa logger: parser nhận UUID che một phần, báo redacted_id_final_events, dedup UUID đầy đủ; ID đã che chỉ dedup dòng giống hệt bằng fingerprint. Dùng --timestamps để fingerprint có thời gian tuyệt đối, giữ cùng format khi nối các lần export; không thể đảm bảo dedup ID đã che nếu đổi format export. Bản parser ban đầu bỏ sót1 dòng đã được sửa và thêm test, không loại dòng đó khỏi kết quả.
Đọc reason: offline=chọn d; long_audio=>20s chủ động dùng a, không phải cắt phiên; busy=slotK1 bận; budget=ước lượng không vừa thời gian còn lại; timeout=đã thử d nhưng hết hạn raw rồi dùng a. Tỷ lệ d thấp do budget/busy không tự có nghĩa lỗi nhận dạng hay mất audio; phải đọc cùng phân bố độ dài và điều kiện tải.
Đã thử trên stdout Docker thật lọc `asr_stream_final` của chính lượt này, lưu actual_asr_final.log và production_log_summary.json; đối chiếu đủ220 final/0 malformed, cùng mode/reason/server p95 với server_final.jsonl. Script cũng hỗ trợ --input FILE hoặc --format jsonl cho file numeric observer; không cần import backend/cài thêm thư viện.

## Kết luận vận hành, hạn chế và việc còn lại

Gate quan sát đạt: 0/220 phiên≥1s. Không có bằng chứng cần mở I-2 chỉ để xử lý latency trong điều kiện đo này; tiếp tục lấy log sử dụng thật trước khi quyết.
Đánh đổi: >20s không còn final offline, nhưng vẫn nhận streaming/tail1s đến120s; không suy tỷ lệ d/a hoặc p95 từ clip lặp thành phân bố người dùng thật. Một máy, timing từ D01, không mic/render/TLS/Internet/chat tải đồng thời hoặc soak nhiều ngày. QWEN vắng, DB cục bộ; khi môi trường thay đổi phải đo lại. Công cụ log sẵn sàng, dữ liệu dùng thật sau vài ngày vẫn chưa có trong task này.

## Đầu ra / tái lập

- config.env: đúng hai biến và hai comment. Không sửa source/test sản phẩm, compose.yaml, model, audio/metadata/ref gốc; không I-2/commit/đổi nhánh. Source/config/assets kiểm trước/sau ở audit.json (hash source; size/mtime assets cũ, models mountRO).
- testing/i1_integration/: i1c_prepare.py, i1c.py, i1c_report.py, i1c_audit.py, compose.i1c.yaml, asr_log_summary.py, test_asr_log_summary.py. data/timing mới20s.wav,25s.wav,provenance_I1c.json; file cũ giữ nguyên.
- outputs/I1c/20261202-I1c/: client/server_final/phases/catalog_calls JSONL; effective_settings/backend_process_settings/environment/startup; joined_rows/summary; test logs; config_delta/config_task13.patch/protected_before/assets_before/audit; actual_asr_final.log/production_log_summary.json/log_validation.json. Không ghi nội dung nhận dạng hay ticket/khóa.

```powershell
$override="apps/api/src/vectoriis/modules/speech/testing/i1_integration/compose.i1c.yaml"
docker compose -f compose.yaml -f compose.gpu.yaml -f $override up -d --no-deps backend
docker compose -f compose.yaml -f compose.gpu.yaml -f $override run --rm --no-deps --entrypoint python backend -m vectoriis.modules.speech.testing.i1_integration.i1c
$out="apps/api/src/vectoriis/modules/speech/testing/outputs/I1c/20261202-I1c" # đổi khớp output mới trong measurement bind nếu tái đo
docker compose logs --timestamps --no-color backend | Select-String "asr_stream_final request_id=" | ForEach-Object { $_.Line } | Set-Content "$out/actual_asr_final.log" -Encoding utf8
python apps/api/src/vectoriis/modules/speech/testing/i1_integration/asr_log_summary.py --input "$out/actual_asr_final.log" --json "$out/production_log_summary.json"
docker compose -f compose.yaml -f compose.gpu.yaml exec -T backend python -m vectoriis.modules.speech.testing.i1_integration.i1c_report --out /measurement
docker compose -f compose.yaml -f compose.gpu.yaml -f $override stop backend
docker compose -f compose.yaml -f compose.gpu.yaml -f $override rm -f backend
```

Lần đo độc lập cần output mới và đổi measurement bind trong testing override, không append vào220 phiên đã chốt. i1c_prepare.py chỉ dùng một lần để đổi30/900→20/750 và chụp baseline; không chạy lại bước đổi config khi tái đo. Nếu checkout chưa có hai clip mới, i1c.py --prepare-audio trong container gắn repo tại /app sẽ tạo chúng từ S1/D01 và từ chối ghi đè file đã có. Generator ghi báo cáo vào output, host copy sang reports/I1c_cau-hinh-va-do-lai.md. Sau đo dừng/xóa riêng backend đo, giữ4 dependency như trước; config20/750 vẫn giữ theo duyệt.
