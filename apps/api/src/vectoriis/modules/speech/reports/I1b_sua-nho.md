# I-1b — Hết khóa ước lượng offline và bỏ thông báo fallback thường

- **Trạng thái:** sửa code/test xong; chưa đạt tiêu chí E2E 0 phiên ≥1s; chờ review.
- **Ngày:** 2026-12-02 (UTC+7) · **Thực hiện:** Codex · **Commit nền:** `4eb1d140df606c101263568b13b4f5e821778e1e`, chưa commit I-1/I-1b.

## Kết luận

Đã sửa đúng hai điểm TASK-12. Toàn backend **307 pass**, frontend **32 pass**, typecheck **exit0**. E2E ba cell ×20 wave =60 wave/100 phiên, **1/100 phiên ≥1s**, max **1062.550ms**. N1/30s d=0/20; chưa đạt kỳ vọng d>0. Giữ nguyên900ms; không xóa mẫu chậm hoặc chạy lại để chọn số đẹp.

## Nguyên nhân và thay đổi

- Lịch sử cũ chỉ lưu elapsed/max100 mẫu và không có tuổi: một outlier làm budget chặn mọi lần mới, nên không tự học lại. finalizer nay lưu `(monotonic_at_completion, service_elapsed)`; `HISTORY_TTL_S=600.0`. Trong khóa lịch sử, loại các mẫu tuổi≥600s trước khi tính max/p95. Khi hết lịch sử quay về seed; không ép chạy nếu seed/raw budget/K1 không cho phép.
- Giữ seed0,04+0,026L, multiplier M1/1,25, observed×1,1, max/p95 cũ, raw deadline900ms, semaphoreK1/no queue và job timeout vẫn giữ slot đến lúc native xong. Lịch sử được append timestamp dưới cùng lock, nên thứ tự dùng để purge an toàn; không thêm thread/timer/config mới.
- `finish_microphone`: chỉ `forced_reason in {wall_limit,audio_limit}` có message giới hạn như cũ. Các final còn lại không có key message, giữ mode/fallback_reason/model và log số liệu. Hook frontend giữ nguyên onNotice, không cần sửa sản phẩm frontend. Lỗi ASR_BUSY/ASR_IDLE/INVALID_AUDIO/AUDIO_LIMIT và B2 giữ nguyên.
- Diff mới so với đầu TASK-12: chỉ2 file sản phẩm finalizer.py/transcriptions.py và3 file test hiện có. Các diff I-1 cũ không phải sửa mới; patch hai file trước/sau task lưu product.patch. Code đo/báo cáo mới ở testing/i1_integration; config.env/compose.yaml/model/audio/ref không sửa.

## Kiểm tra unit và frontend

| Kiểm tra | Kết quả |
|---|---|
| Focused ASR final/limits | 48 pass |
| Toàn backend apps/api/tests | 307 pass,1 warning Qdrant local như cũ |
| npm test | 32 pass |
| npm run typecheck | exit0 |

Thêm25 case backend: slow1,134s → budget trước hạn, fake clock đúng600s → estimate về seed và job d được nhận, áp dụng cả5/15/30s; mẫu hết hạn bị loại khỏi max/p95;40 mẫu thường0,7–0,84s +1 chậm vẫn nhận probe; seed/M không đổi khi lịch sử rỗng;9 reason không sinh message và vẫn log/giữ mode/model. Test timeout/K1/no queue có từ trước vẫn pass. Test frontend giữ case thông báo giới hạn/lỗi và thêm8 fallback im lặng. Fake clock chỉ thay namespace clock của finalizer, không freeze clock event loop.

## E2E trước/sau trên stack thật

Compose GPU/DB40 sản phẩm/TTL300s thật, một process uvicorn, BGE-M3 loadedCUDA, QWEN auto effectiveFalse vì thiếu model/binary/URL. Nguồn timing D01 mono16kHz5/15/30s, float32/1360 mẫu/85ms; TCP bridge, Origin hợp lệ, ticket chỉRAM, token nội bộ rỗng như TASK-11. Không browser/mic/render/chat đồng thời. Cùng observer TASK-11 nên server/phase timings bao gồm chi phí ghi JSONL Windows.
TASK-12 chạy N1/30s đầu tiên sau backend startup, rồi N2/5s, N2/15s. TASK-11 cũ chạy N1/30s sau80 wave5/15s; mẫu đầu TASK-12 có catalog lạnh và đường hậu xử lý ASR chưa được warm bằng các ô5/15s, nên không coi đây là cặp đo warmup giống nhau hoặc quy hồi quy tốc độ cho TTL. Không warmup thêm/xóa mẫu đầu để làm đẹp số.

| Cell | Trước: p50/p95/max ms | Trước d/a; ≥1s | Sau: p50/p95/max ms | Sau d/a; ≥1s | Lý do sau |
|---|---:|---|---:|---|---|
| N1/30s | 94.955 / 118.377 / 941.898 | 0/20; 0 | 95.601 / 967.779 / 1062.550 | 0/20; 1 | timeout:2, budget:18 |
| N2/5s | 133.385 / 212.263 / 223.186 | 20/20; 0 | 158.240 / 275.865 / 472.838 | 20/20; 0 | busy:20, offline:20 |
| N2/15s | 214.334 / 457.897 / 480.230 | 20/20; 0 | 232.972 / 524.185 / 556.361 | 20/20; 0 | busy:20, offline:20 |

### Phục hồi TTL thật

Sau wave2 N1/30s (budget, estimate1557.332ms), client nghỉ **610.564s giữa các phiên**. Wave3 sau đó: estimate **820.000ms**, mode/reason **a/timeout**, Stop→final **967.779ms**. Không restart backend, không sửa clock/history/env; đơn vị tuổi mẫu tính từ native hoàn tất. Đợi610s sau budget là thêm vào wall phép đo, không tăng tốc hoặc kéo dài audio. Unit test chứng minh ngưỡng chính xác600s; live wait không chứng minh lần đầu có thể thử tại đúng mốc600s.
Probe sau TTL đã được admission và thực sự đợi job, nhưng native vẫn không xong trong raw deadline nên trả a/timeout. Đây không còn là chặn bởi lịch sử cũ; mẫu chậm mới có thể gây budget tạm thời tiếp và cũng sẽ hết hạn600s. Nếu d=0 trong ô này thì chưa đạt kỳ vọng có final offline d>0, dù admission đã phục hồi và bằng chứng hết khóa vẫn rõ.

### Phiên từ1 giây trở lên

| N / audio / wave / lane | Client ms | reason | streaming / offline-wait / postprocess ms | Catalog |
|---|---:|---|---:|---|
| 1 / 30s / 1 / 0 | 1062.550 | timeout | 48.752 / 850.339 / 159.906 | cold |

## Nghiệm thu và giới hạn

- Fix TTL và notice có unit chứng minh; **chưa đạt** gate độ trễ 0 phiên≥1s. Không coi tests pass là SLA pass. Guard900ms chỉ chặn raw; hậu xử lý sau raw vẫn chưa bounded (I-2 hoãn), observer cũng thêm chi phí. Không đủ dữ liệu để quy lỗi latency cho TTL hoặc suy backend không observer chắc chắn vượt/đạt.
- Probe được admission không bảo đảm d hoàn tất trong deadline: nếu máy vẫn chậm, có thể timeout/budget lại đến khi mẫu hết hạn lần kế. TTL giải quyết khóa vĩnh viễn, không bảo đảm mọi request dùng d. N2/30s seed×M vẫn vượt budget như cũ; không bypass để mở slot. Không giảm900ms/bỏQWEN/làmI-2 trong task này.
- Giữ sample≥1s và mọi fallback, không thay config, không thêm warmup hậu xử lý sản phẩm để làm đẹp lượt đầu. Một máy,3 timing clip, catalogue cold/TTL tự nhiên, chưa mic/render/tải chat/soak dài. So sánh trước/sau khác thời điểm, không là thí nghiệm kiểm soát causal về tốc độ.
- Bước tiếp theo: review diff nhỏ và phép đo. Nếu cần xử lý gate latency chưa đạt, người dùng duyệt phạm vi khác; không tự mở sang I-2.

## Đầu ra và chạy lại

- Kết quả: testing/outputs/I1b/20261202-I1b/; pytest-full.log, npm-test.log, typecheck.log; client/server_final/phases/catalog_calls JSONL, ttl_wait.jsonl; joined_rows.json, summary.json, i1b_summary.json, product.patch, protected_before.json/audit.json. Không ghi transcript/ticket/khóa.
- Code đo: testing/i1_integration/i1b.py, i1b_report.py, i1b_audit.py, compose.i1b.yaml; tái dùng testing/e2e_stack/client.wave/server. Dùng output mới cho lần chạy độc lập, không append vào bộ100 phiên hiện tại.

```powershell
$override="apps/api/src/vectoriis/modules/speech/testing/i1_integration/compose.i1b.yaml"
docker compose -f compose.yaml -f compose.gpu.yaml -f $override up -d --no-deps backend
docker compose -f compose.yaml -f compose.gpu.yaml -f $override run --rm --no-deps --entrypoint python backend -m vectoriis.modules.speech.testing.i1_integration.i1b
docker compose -f compose.yaml -f compose.gpu.yaml exec -T backend python -m vectoriis.modules.speech.testing.i1_integration.i1b_report --out /measurement
docker compose -f compose.yaml -f compose.gpu.yaml -f $override stop backend
docker compose -f compose.yaml -f compose.gpu.yaml -f $override rm -f backend
```

Nguồn repo gắn read-only nên generator ghi báo cáo vào output/I1b_sua-nho.md; bản nộp copy sang reports/I1b_sua-nho.md trên host. Sau đo dừng/xóa riêng backend đo, giữ4 dependency đang có. Không commit/đổi nhánh.
