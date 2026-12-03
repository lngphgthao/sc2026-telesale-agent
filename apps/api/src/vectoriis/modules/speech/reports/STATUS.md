# STATUS — Streaming ASR thử nghiệm

Cập nhật lần cuối: 2026-12-02 (REVIEW-08, Claude)

## Bảng trạng thái

| Mã | Nội dung | Giai đoạn | Trạng thái | Báo cáo | Kết luận ngắn |
|---|---|---|---|---|---|
| A | Dữ liệu S1/S2/S4, `common/`, kiểm thử simulator | A | xong (có điều kiện, xem REVIEW-01) | [A](A_du-lieu-va-cong-cu.md) | Parity 3/3; S2 chưa nghe xác nhận; S4 thiếu |
| E01 | Baseline streaming và offline | B | xong | [E01](E01_baseline.md) | S2: streaming WER 24,5% / TailDel 96%; offline 10,2% / 0% |
| E02 | Tail padding server | C | xong | [E02](E02_tail_padding.md) | Chọn 1s; S2 WER 13,71%, TailDel 0%, TailIns 0 |
| E03 | Decoding / threads | C | xong | [E03](E03_decoding.md) | Giữ beam 4 / threads 2; beam 8 không cải thiện S2 |
| E04 | Kích thước chunk | C | xong | [E04](E04_chunk.md) | Final text khớp cả 5 mức chunk; giữ 85ms |
| E05 | Hai lượt: final offline | D | xong | [E05](E05_two_pass.md) | S2 (a) 13,71% → (d) 9,52%; p95 30s 0,780s; dài dùng VAD/fallback |
| S3 | Baseline giọng thật, thường/nhanh | E | xong | [S3](S3_baseline.md), [Xác nhận loại](S3_user_confirmed_invalid.json), [SKU](E07_ten-san-pham.md) | Người dùng đã loại 10; 90 hợp lệ là bảng chính, 100 giữ đối chiếu |
| E06a | Flush khi Stop | E | xong | [E06a](E06a_flush.md) | a/d: mốc 150ms đạt tương đương 400ms; lợi ích nhỏ |
| E06b | AudioWorklet | E | xong | [E06b](E06b_audioworklet.md) (REVIEW-08: đạt) | 52 cặp hợp lệ; giữ ScriptProcessor; 1 worklet không âm thanh do người dùng xác nhận |
| E06b-lite | Kiểm tra khung từ metadata | E | xong | [E06b-lite](E06b_rot-khung.md) | 110 take, 10962 interval: không thấy mất block; delivery p99 91,3ms, max 93,2ms |
| E06c | Cấu hình DSP | E | xong | [E06c](E06c_dsp.md) | Giữ mặc định; chưa tốt hơn đa số câu ở cả a/d |
| E06d | Đầu câu | E | xong | [E06d](E06d_dau-cau.md) | Chưa xác nhận H6/ready; HeadDel đầy đủ không đổi |
| E06e | Kiểm tra resampler | E | xong | [E06e](E06e_resampler.md) | Giữ; streaming WER 14,064915% ở cả hai nhánh |
| E07 | SKU/hậu xử lý và hotwords | F | xong | [E07](E07_ten-san-pham.md) | S3 hợp lệ: a 0/12, d 4/12 SKU; hotwords khả thi nhưng không đạt tiêu chí, không áp dụng |
| E08 | Tải và độ bền | F | xong | [E08](E08_tai-do-ben.md) | 1062/1062 text khớp; đề xuất N1/K1 cho final≤1s, 30s max0,838s qua3 lượt; chưa đo toàn backend; REVIEW-07 đạt (tính lại khớp) |
| E09 | Endpointing (tùy chọn) | – | không làm trừ khi được yêu cầu | – | |
| B1/B2 | Lỗi múi giờ, lỗi send sau khi đóng socket | I | xong I-1, đã review (chưa commit/deploy) | [I-1](I1_tich-hop.md), [Minh họa cũ](B1B2_loi-da-biet.md) | Đã sửa hai điểm lấy ngày và safe send/close; test hành vi đã sửa pass |
| G | FINAL_RECOMMENDATION.md | G | xong | [Đề xuất cuối](FINAL_RECOMMENDATION.md) | I-1 thực hiện tại TASK-10; các mục I-2 hoãn |
| H | Người dùng duyệt | H | xong phần I-1 | [TASK-10](tasks/TASK-10_tich-hop-I1.md) | Duyệt I-1/mục1,2,5,6; I-2 hoãn; không tự bỏ QWEN/watchdog/VAD |
| E2E | Hậu xử lý và TCP WebSocket trên stack thật | I | xong, chờ review | [E2E](E2E_hau-xu-ly-may-that.md) | 120 wave/180 phiên, 0 final≥1s, max941,898ms; postprocess p95 90,435ms gồm observer; QWEN vắng; 30s d0/60 |
| I-1b | TTL ước lượng offline + bỏ notice fallback thường | I | sửa/test xong; E2E chưa đạt | [I-1b](I1b_sua-nho.md) | TTL600s có probe thật;307 backend/32 frontend/typecheck pass;1/100 phiên≥1s, N1/30s d0/20; không đổi900ms |
| I-1c | Cấu hình20s/750ms và log vận hành | I | xong, chờ review | [I-1c](I1c_cau-hinh-va-do-lai.md) | 8 ô/220 phiên,0≥1s,p95 587,707ms/max746,986ms;20s d20/20 N1 và17/40 N2; script log thật sẵn |
| I | Tích hợp vào sản phẩm | I | xong I-1, đã review (chưa commit/deploy) | [I-1](I1_tich-hop.md) | 8 gate pass trong môi trường đo; 180 phiên max0,828s server; offline mặc định1 sau test; chưa deploy, I-2 hoãn |

Trạng thái dùng một trong các giá trị: `chưa làm`, `đang làm`, `xong`, `dừng`, `cần người dùng`.

## Câu hỏi mở cho người dùng

- [x] Audio D01–D04: `D:/Sudo/FinalProject/Testing/SC2026/runs/asr/audio` (người dùng cung cấp).
- [ ] Tùy chọn: nghe/xác nhận biên S2 và bổ sung đủ 60 clip; REVIEW-01 cho phép dùng 28 clip provisional, không chặn E02–E04.
- [x] S3 đã có 60 take nhãn number-ending trong tập 100, E06a chấm riêng; chưa xác nhận lời đọc.
- [ ] Có audio bộ 152 cuộc TTS kèm timestamp (bộ dùng ở `experiments/asr_K_*`) không, nằm ở đâu?
- [x] S3 đã thu: p1/laptop, 110 script và 62 worklet. TASK-08: người dùng xác nhận S3_12/fast không âm thanh; S3_19/fast, S3_21/normal, S3_25/fast đọc đúng. Sáu take audit-only còn chưa xác nhận, không chặn bảng 52 cặp.
- [x] Người dùng đã nghe và xác nhận loại cả 10 take: S3_user_confirmed_invalid.json; không sửa ref hoặc thay take. Bảng mới dùng 90 hợp lệ.
- [x] Người dùng chốt final hiển thị dưới1s sau Stop,1–2 cuộc đồng thời, chỉ giọng khách/mỗi cuộc một phiên; offline không kịp dùng streaming ngay (TASK-09).
- [x] Người dùng duyệt I-1 tại TASK-10 (mục1,2,5,6); hoãn I-2 gồm watchdog/VAD tăng dần/bỏ QWEN cho mic.

## Phiếu giao việc

| Phiếu | Phạm vi | Trạng thái | Review |
|---|---|---|---|
| [TASK-01](tasks/TASK-01_giai-doan-A-va-E01.md) | Giai đoạn A + E01 | xong | [REVIEW-01](reviews/REVIEW-01.md): đạt có điều kiện |
| [TASK-02](tasks/TASK-02_E02-E03-E04.md) | Sửa công cụ + E02, E03, E04 | xong | [REVIEW-02](reviews/REVIEW-02.md): đạt |
| [TASK-03](tasks/TASK-03_E05-hai-luot.md) | Biên tail 0,8–1,5s + E05 hai lượt | xong | [REVIEW-03](reviews/REVIEW-03.md): đạt |
| [TASK-04](tasks/TASK-04_cong-cu-thu-am.md) | Công cụ thu âm S3 + E06e resampler | xong | [REVIEW-04](reviews/REVIEW-04.md): đạt, sửa chọn take |
| [TASK-05](tasks/TASK-05_cham-S3-E06.md) | Chấm S3: baseline, nói nhanh, E06a/c/d | xong | [REVIEW-05](reviews/REVIEW-05.md): đạt |
| [TASK-06](tasks/TASK-06_ten-san-pham-hotwords-khung-audio.md) | SKU/hậu xử lý, E07 hotwords, E06b-lite | xong | [REVIEW-06](reviews/REVIEW-06.md): đạt |
| [TASK-07](tasks/TASK-07_E08-tai-do-ben-va-loi-da-biet.md) | E08 tải/độ bền + B1/B2 | xong | [REVIEW-07](reviews/REVIEW-07.md): đạt |
| [TASK-10](tasks/TASK-10_tich-hop-I1.md) | Tích hợp I-1 vào hệ thống thật | xong | [REVIEW-10](reviews/REVIEW-10.md): đạt; 282 backend/32 frontend/typecheck pass |
| [TASK-13](tasks/TASK-13_chinh-cau-hinh-va-do-lai.md) | Chỉnh SHORT_MAX 20s/RAW_DEADLINE 750ms và đo lại | xong | [I-1c](I1c_cau-hinh-va-do-lai.md):307 backend/32 frontend/typecheck pass;0/220≥1s; [REVIEW-13](reviews/REVIEW-13.md): đạt |
| [TASK-12](tasks/TASK-12_sua-khoa-uoc-luong-va-thong-bao.md) | Sửa nhỏ I-1: khóa ước lượng offline + thông báo fallback | thực hiện xong; chưa đủ nghiệm thu E2E | [REVIEW-12](reviews/REVIEW-12.md): hai bản sửa đạt; gate 1s chưa đạt do ngân sách 900ms/30s, đề xuất chỉnh cấu hình |
| [TASK-11](tasks/TASK-11_do-hau-xu-ly-may-that.md) | Đo hậu xử lý và TCP WebSocket stack thật | xong | [REVIEW-11](reviews/REVIEW-11.md): đạt; [báo cáo](E2E_hau-xu-ly-may-that.md) |
| [TASK-09](tasks/TASK-09_final-recommendation.md) | FINAL_RECOMMENDATION (giai đoạn G) | xong | [REVIEW-09](reviews/REVIEW-09.md): đạt, đề xuất tách I-1/I-2 |
| [TASK-08](tasks/TASK-08_audioworklet.md) | So sánh AudioWorklet vs ScriptProcessor | xong | [REVIEW-08](reviews/REVIEW-08.md): đạt; giữ ScriptProcessor |

## Nhật ký bàn giao

### 2026-12-02 — Claude (review TASK-08)
- REVIEW-08: đạt. Tự chấm lại 52 cặp: current 15,846/10,308%, d 9,385/8,154% (khớp); 56 lần nhảy đồng hồ worklet đều trước nút Ghi ≥1,05s. Kết luận: giữ ScriptProcessor. Lưu ý: xác nhận 4 take do người dùng nói trực tiếp với Codex (tôi không nghe trong hội thoại này). Còn lại: người dùng xem diff I-1 và commit/triển khai; sau vài ngày dùng thật đọc log quyết I-2.

### 2026-12-02 — Codex (TASK-08 hoàn tất và cập nhật xác nhận người dùng)
- Khóa cách chọn take trước ASR: worklet lấy bản mới nhất theo created_at/id, không chọn theo điểm. 62 worklet thành 60 slot; ghép với script hợp lệ đã chốt được 53 cặp. Chạy mới 678 inference current/a/d trên S3 và flush0; script khớp E06 cũ 318/318.
- Người dùng xác nhận S3_12/fast không có âm thanh: loại đúng cặp này ở cả hai route, bảng chính còn 52 cặp (27 normal/25 fast). S3_19/fast, S3_21/normal, S3_25/fast đọc đúng: giữ nguyên lỗi ASR. Không sửa selection lock trước ASR, raw/ref/metadata hoặc kết quả inference; user_confirmation.json và paired_analysis_set.json lưu phép lọc sau xác nhận. Sáu take nghi vấn còn lại chỉ audit vì script counterpart invalid, chưa tự loại theo WER.
- Script/worklet: WER S3 a 15,846154%/10,307692%; d 9,384615%/8,153846%. Bootstrap cluster 5000 lượt: chênh d -1,230769 điểm %, CI95 [-3,419003;+0,887773]. Khác lần đọc và tốc độ, không suy tác động nhân quả của route. Giữ ScriptProcessor; không đổi sản phẩm.
- Frame toàn bộ: script 10962 interval, delivery max93,2ms; worklet5585 interval,max96ms. Không gap input counter; 56 bước render startup worklet đều trước Ghi ít nhất1045ms, recording/tail không thấy render step. Counter tích lũy không chứng minh liên tục từng quantum/hardware, chưa stress main thread. Báo cáo đủ head/tail, flush0 và theo tốc độ.
- Code e06b_frames; builder yêu cầu route rõ khi dữ liệu trộn, e06_s3 giữ chọn script. Ba unit test pass. Outputs E06b/20261202-worklet; báo cáo E06b_audioworklet.md. Audit bảo vệ raw/scorer/selected và source sản phẩm; không commit/tích hợp/config/model/ref_text. Tiếp theo review kết quả và giới hạn đối chứng; không còn ASR job bắt buộc đang chạy.

### 2026-12-02 — Claude (giao TASK-08)
- Người dùng đã thu AudioWorklet: 62 take worklet (kỳ vọng 60) và 110 take script trong data/S3/raw. Chưa báo take đọc sai. Giao TASK-08 cho Codex.

### 2026-12-02 — Claude (review TASK-13)
- REVIEW-13: đạt. Tính lại 220 phiên TCP thật: 0 phiên ≥1s, max 747ms, p95 588ms, d 98/a 122; config.env chỉ đổi hai biến (20s/750ms). Lưu ý: khi 2 cuộc cùng hoạt động, final offline 15s gần như tắt (1/40) do hệ số M=1,25 chưa đo. I-1 sẵn sàng để người dùng xem diff và commit; TASK-08 (AudioWorklet) và log dùng thật chờ người dùng.

### 2026-12-02 — Codex (TASK-13 hoàn tất, chờ review)
- config.env chỉ đổi ASR_FINAL_SHORT_MAX_S30→20 và ASR_FINAL_RAW_DEADLINE_MS900→750, thêm2 comment lý do; byte transform/hash xác minh mọi phần khác giữ nguyên. Không sửa code/test sản phẩm hay mặc định StreamSettings30/900. from_env parse được20/.75, whitelist từ /proc/1/environ xác nhận chính backend PID1. Phiên vẫn tối đa120s; >20s chỉ đổi final sang streaming/tail1s, không cắt audio ở20s.
- Toàn backend307 pass (1 warning Qdrant local như cũ), frontend32 pass/typecheck exit0. Không sửa assertion. Các test30/31s,seed0,82 và constructor StreamSettings đang mô tả default code, không deployment config; giữ nguyên và ghi rõ tên test trong báo cáo. Parser riêng4 unittest pass, không cộng lẫn vào307.
- Tạo mới timing20s.wav/25s.wav từ đúng PCM16 prefix S1/D01, đối chiếu prefix30s cũ trùng từng mẫu; provenance_I1c.json mới có SHA nguồn/clip. File5/15/30s, provenance/ref/metadata/audio gốc giữ nguyên. Models/source mountRO. Stack Compose GPU thật, một API process, BGE-M3 loadedCUDA, DB catalog40/TTL300s tự nhiên, QWEN auto effectiveFalse vì thiếu model/binary/URL; không bỏ QWEN. Không thêm ASR/postprocess warmup, không smoke, không reset history/cache hoặc xóa mẫu chậm.
- Đo TCP đúng85ms,8 ô ×20 wave =160 wave/220 phiên,0 lỗi transport,0/220 final≥1s; client p95 587,707ms/max746,986ms. N1 audio5/15/20/25/30: p95 lần lượt241,951/602,037/602,469/105,732/94,710ms; d/a20/0,20/0,20/0,0/20,0/20. N2 audio5/15/20: p95 264,354/134,481/601,774ms; d/a20/20,1/39,17/23. Tổng d98/a122; reason offline98,long_audio40,busy27,budget55. Không suy chất lượng offline cho122 fallback hoặc diễn giải p95 thấp do fallback là decode nhanh hơn.
- Riêng20s: seed560ms M1,700ms khi active>1; biên admission phụ thuộc streaming/history. Raw margin proxy min khi d: N1 181,320ms,N2 89,936ms (750−streaming−offline_wait, chưa gồm dispatch); final client margin min344,551/253,014ms. N2/15 sau sample đầu estimate737,562ms > phần còn lại≈718,968ms nên budget nhiều; giữ nguyên guard, không đổi M/seed/750ms để tăng d. Bảng report đủ từng ô p50/p95/max,server streaming/offline-wait/postprocess p95 và count≥1s.
- Công cụ asr_log_summary.py standalone/std lib nhận pipeline PowerShell hoặc file log; nhóm≤5,5–15,15–20,20–30,>30, n/share%,d/a/d%,reason,p95 total_stop_ms và count≥1000, sent status. Chỉ log final, không đại diện mọi session bắt đầu, không phải browser latency. Thử đúng stdout Docker của220 final:0 malformed/duplicate/conflict,mode/reason/server p95 khớp observer (server p95546,321ms). Privacy filter có thể che12 digits trong UUID: parser hỗ trợ partial PRIVATE tokens,5 final bị che vẫn đủ mẫu; UUID đầy đủ dedup theoID, đã che dedup fingerprint dòng với--timestamps, không sửa logger. Không echo text/ticket/dòng lỗi;4 test biên/privacy/dedup pass. Lệnh72h sẵn trong báo cáo; lưu numeric log đã lọc, không archive log backend chưa lọc.
- Code mới testing/i1_integration/: i1c_prepare.py,i1c.py,i1c_report.py,i1c_audit.py,compose.i1c.yaml,asr_log_summary.py,test_asr_log_summary.py. Báo cáo I1c_cau-hinh-va-do-lai.md; outputs/I1c/20261202-I1c gồm220 raw numeric/joined/summary,process/settings/test logs,config_task13.patch/config_delta,source/assets baseline/audit,actual_asr_final.log/production_log_summary/log_validation. Bảo vệ271 file source/test/config: chỉ config.env đổi đúng transformation;1.397 asset cũ size/mtime giữ nguyên, chỉ3 asset timing mới;scan bí mật không phát hiện. Không compose.yaml/model/ref_text/audio/metadata gốc/commit/đổi nhánh/I-2.
- Đã dừng/xóa riêng backend đo, giữ db/rest/supabase-api/qdrant như trước; config20/750 vẫn giữ. Không còn phép đo bắt buộc chạy. Gate đạt trong điều kiện đo: QWEN vắng, DB nội bộ,N≤2,BGE warm không chat/RAG đồng thời; một máy/D01 replay,không mic/render/TLS/Internet/soak nhiều ngày. Không suy tỷ lệ clip lặp thành phân bố user thật hoặc cam kết SLA mọi hoàn cảnh. Còn chờ review và log vài ngày dùng thật để quyết I-2; script sẵn, chưa có dữ liệu dùng thật trong task này. TASK-08 vẫn chờ thu worklet.

### 2026-12-02 — Claude giao TASK-13
- Người dùng hỏi vì sao đổi ngưỡng; đã giải thích ngưỡng không giới hạn thời lượng nói. Chọn: đổi cấu hình (SHORT_MAX 20s, RAW_DEADLINE 750ms), đo log thực tế rồi quyết I-2. Giao TASK-13.

### 2026-12-02 — Claude (review TASK-12)
- REVIEW-12: hai bản sửa đạt (TTL 600s phục hồi thật sau 610s; thông báo fallback chỉ cho giới hạn phiên). Gate <1s chưa đạt: lượt 30s được thử lại mất 829–851ms rồi timeout, cộng hậu xử lý → 968–1063ms (1/100 ≥1s). Khuyến nghị cấu hình: ASR_FINAL_SHORT_MAX_S 30→20, ASR_FINAL_RAW_DEADLINE_MS 900→750, rồi đo lại. Chờ người dùng duyệt.

### 2026-12-02 — Codex (TASK-12 sửa/test xong; E2E chưa đạt, chờ review)
- Chỉ sửa2 file sản phẩm: finalizer.py lưu (monotonic completion timestamp, elapsed), HISTORY_TTL_S600, purge mẫu tuổi≥600s trong history lock trước max/p95; seed/M/1,1/budget900ms/K1/no queue/giữ slot timeout nguyên trạng. transcriptions.finish_microphone chỉ có key message với forced wall_limit/audio_limit; fallback khác không message, giữ reason/mode/model/log. Không sửa hook frontend, onNotice vẫn giữ để báo giới hạn; lỗi khác giữ nguyên.
- Thêm25 case backend trong2 test hiện có: fake clock cả5/15/30s chứng minh chặn trước hạn, đúng600s về seed và nhận job d; loại mẫu khỏi max/p95; normal/outlier và seed/M không đổi. Param9 reason kiểm final không message, vẫn log/model/mode; timeout/K1/limit/B2 test cũ pass. Frontend test hiện có thêm8 fallback silent, vẫn giữ limit/error. Focused48 pass; full backend307 pass (1 warning Qdrant local cũ), frontend32 pass, typecheck exit0. Không đổi tiêu chí test cũ để né lỗi.
- Chạy thật Compose GPU + DB40/TTL300s, BGE CUDA warm, QWEN auto effectiveFalse,900ms như TASK-11;60 wave/100 phiên TCP (N1/30,N2/5,N2/15, mỗi cell20 wave),0 lỗi transport. N1/30 d0/a20, timeout2/budget18; p50/p95/max95,601/967,779/1062,550ms,1/20≥1s. N2/5 d20/a20, p50/p95/max158,240/275,865/472,838ms,0/40≥1s. N2/15 d20/a20,232,972/524,185/556,361ms,0/40≥1s. Không bỏ mẫu đầu hoặc chạy lại để chọn kết quả đẹp.
- TTL live: wave1 a/timeout, wave2 budget estimate1557,332ms; client nghỉ610,564s giữa các phiên, không restart/backend clock/history reset. Wave3 estimate820ms (seed), native job được admission, vẫn a/timeout967,779ms vì máy chưa xong offline trong budget. Chứng minh hết khóa lịch sử cũ; chưa đạt kỳ vọng final d>0 trên N1/30. Mẫu chậm mới lại tạo budget tạm thời và cũng sẽ hết600s; TTL không bảo đảm native đủ nhanh.
- Phiên≥1s: N1/30 wave1 cold, streaming48,752ms + offline wait850,339ms + postprocess159,906ms, total server1061,151ms/client1062,550ms. Guard raw900ms vẫn đúng; hậu xử lý sau raw chưa bounded, observer ghi JSONL cũng thêm chi phí. TASK-12 chạy N1/30 đầu tiên sau startup, khác TASK-11 đã warm qua80 wave5/15; không suy causal rằng TTL gây hồi quy hoặc backend không observer chắc chắn vượt/đạt. Không warmup thêm để che mẫu cold; không hạ770ms/bỏQWEN/làmI-2.
- Đầu ra: reports/I1b_sua-nho.md; testing/outputs/I1b/20261202-I1b/ có raw numeric rows/phase/server logs, ttl_wait, summary/joined/i1b_summary, test logs/checks, product.patch trước/sau TASK-12, source hashes/audit. Testing/i1_integration thêm i1b.py, i1b_report.py, i1b_audit.py, compose.i1b.yaml; dùng lại observer/client TASK-11 không sửa file cũ. Chỉ3 test file thay đổi ngoài2 file sản phẩm, không sửa frontend sản phẩm. Bảo vệ270 source/test/config: đúng5 file được phép đổi;1.397 model/audio/data không mtime mới (giới hạn: không content hash trước task); scan bí mật không phát hiện. Không config/compose.yaml/model/ref/audio/metadata/ref_text/commit/đổi nhánh.
- Đã dừng/xóa riêng backend đo, giữ4 dependency db/rest/supabase-api/qdrant như trước. Không còn phép đo chạy. Kết luận: fix và unit tests xong, gate E2E0≥1s và kỳ vọng N1/30 d>0 chưa đạt; chưa đủ nghiệm thu TASK-12 toàn bộ. Bước tiếp theo: review diff nhỏ và số đo, người dùng quyết phạm vi xử lý latency khác nếu cần; không tự mở I-2. TASK-08 vẫn chờ thu.

### 2026-12-02 — Claude giao TASK-12
- Người dùng duyệt sửa cả hai: lỗi khóa cứng ước lượng offline và thông báo fallback chỉ ghi log. Giao TASK-12.

### 2026-12-02 — Claude (review TASK-11)
- REVIEW-11: đạt. Tính lại 180 phiên TCP thật: 0 phiên ≥1s, max 941,9ms, p95 438,4ms. Hậu xử lý thật p95 90ms (QWEN không chạy trên máy này). I-2 chưa cần. Phát hiện lỗi khóa cứng ước lượng offline (sau một lượt 30s chậm, ước lượng 1.247ms chặn mọi lượt 30s sau và không tự hồi phục) → đề xuất sửa nhỏ (TASK-12). Còn chờ quyết định thông báo fallback.

### 2026-12-02 — Codex (TASK-11 hoàn tất, chờ review)
- Khởi động backend thật qua compose.yaml + compose.gpu.yaml, giữ config hiện tại/OFFLINE1; dùng override trong testing để gắn mã I-1 hiện tại read-only và launcher quan sát. Không init/build/download hay sửa image/model/config/code sản phẩm. BGE-M3 warm/loaded CUDA; RAG combo/BGE bật nhưng không tải chat/RAG; một process uvicorn đã xác nhận container thật.
- Catalog SQL trực tiếp PostgreSQL public.products40 sản phẩm, TTL300s, không snapshot/seed/reset cache. QWEN auto effectiveFalse vì thiếu model/binary/URL; process phụ cờ1 trả QwenUnavailable, không dựng được inference và không suy timing timeout3s. Token nội bộ rỗng/development mode: đúng Origin, ticket ở RAM, chưa chứng minh auth production/Next ticket route.
- TCP WebSocket bridge thật: N1/N2 ×5/15/30s ×20 wave =120 wave/180 phiên, 0 lỗi transport, 0/180 final≥1s. Client Stop gửi→final nhận p95 438,352ms/max941,898ms. P95 cell N1(5/15/30)=295,661/495,244/118,377ms; N2=212,263/457,897/227,954ms. N1/30 max941,898ms là a/timeout; không giấu bằng p95. d80/a100: offline80,busy40,budget59,timeout1; riêng30s d0/60 vì timeout đầu rồi history budget. Không đồng nhất đạt latency với được dùng offline.
- Router postprocess p95 90,435ms/max193,521ms gồm observer/file I/O; pha trả về và log server được join đủ180 ID. Get_products call cold1=17,900ms, warm353 p95 0,003ms, expired6 p95/max26,970ms. Sáu phiên hết TTL đều dưới1s, max330,983ms. Cold/expired truy cập đầu có thể nằm trong build_turns, không hiểu nhầm pha catalog là toàn bộ SQL. Residual client−server p95 4,804ms/max13,484ms, không coi là pure RTT; giữ số âm nhỏ do quy ước log sau send. N2 Stop spread max0,295ms; pacing late max15,157ms.
- Sau TCP đo thêm cùng20 text ASR S3 hợp lệ ×5 trong process riêng với DB thật, không wrapper/snapshot: auto warm99 p95 7,648ms/max11,861ms; cold1 total501,717ms (pool/cache mới, khác API đã warm). Cờ QWEN1 warm99 p95 32,056ms chỉ nhánh thiếu assets/cooldown, không inference. Không trừ chênh giữa các bảng để suy overhead vì khác process/tải/văn bản.
- Kết luận: đạt Stop→final trong điều kiện đo (QWEN vắng, DB nội bộ, N≤2, một API process, BGE warm không chat/RAG đồng thời). Chưa có bằng chứng cần bỏ QWEN/snapshot để sửa latency hiện tại; nếu cần SLA cứng khi QWEN/DB chậm thì vẫn cần duyệt I-2 bounded postprocessing. Raw900ms không tự dành đủ hậu xử lý/mạng; khoảng770ms chỉ là phương án tính biên để đo lại, không thay cấu hình và không triển khai I-2.
- Code testing/e2e_stack/: server.py, client.py, postprocess.py, summarize.py, report.py, audit.py, test_summarize.py, compose.measure.yaml, README.md. Outputs/E2E/20261202-stack; báo cáo E2E_hau-xu-ly-may-that.md. Bộ tổng hợp assert20 wave/cell/180 unique ID;2 unit test Linux pass, AST7 file pass. Windows tempfile bị sandbox từ chối ở lượt test đầu, không nới test; toàn pytest/npm không chạy lại vì không sửa sản phẩm/frontend.
- SHA256232 file source/config giữ nguyên;1.397 file model/audio/data không có mtime mới từ trước lúc đo (giới hạn: không hash nội dung trước task); scan bí mật trong code/kết quả/báo cáo không phát hiện. Giữ riêng smoke5s/setup connection refused trước readiness; không trộn vào120 wave hoặc loại phiên chậm trong ma trận. Chưa đo mic/click/render/browser/Internet/TLS, soak dài hoặc tải chat đồng thời. Dừng/xóa riêng backend đo, giữ db/rest/supabase-api/qdrant như trước. Không commit/đổi nhánh/tích hợp/I-2. Bước tiếp theo: review TASK-11 và quyết yêu cầu vận hành rộng hơn; TASK-08 vẫn chờ thu worklet.

### 2026-12-02 — Claude giao TASK-11
- Người dùng chọn đo lại hậu xử lý trên máy thật trước khi triển khai (quyết I-2). Giao TASK-11. Câu hỏi thông báo fallback đang chờ người dùng.

### 2026-12-02 — Claude (review TASK-10)
- REVIEW-10: đạt. Đọc toàn bộ diff (đúng phạm vi I-1), tính lại 180 phiên: 0 phiên ≥1s (max 0,828s), d 103/a 77; chạy lại frontend 32/32 pass + typecheck. Cần lưu ý: hậu xử lý đo không có QWEN/Supabase thật nên phải đo lại ở máy triển khai; thông báo fallback hiện mỗi lần; chưa đo click→hiển thị. Chưa commit/deploy.

### 2026-12-02 — Codex (TASK-10 I-1 hoàn tất, chờ review diff)
- Phần0 đo trước sửa:20 text ASR S3 thật/khác nhau ×5 lần, finalize_segments nguyên trạng với catalog snapshot40 sản phẩm; QWEN giữ auto/timeout3s nhưng effectiveFalse vì container thiếu model và llama-server. Hậu xử lý median7,274ms/p95 12,096ms/max76,439ms. Không tự bỏ QWEN; không suy số đo này cho QWEN đang inference hoặc catalog cold/TTL.
- Sản phẩm: tail1s trực tiếp native, finish idempotent/snapshot bounded/không tăng duration; finalizer d int8 beam4/threads4/pad0,2, cache/warm, K1 try-acquire queue0, guard ngân sách900ms và giữ slot tới khi native xong. Router quota2, idle20/audio120/wall180, gói lỗi1007/oversize1009, ASR_BUSY1013, safe send/close B2, cleanup và telemetry số liệu. >30s dùng a, không VAD. Pipeline B1 đổi ngày Asia/Ho_Chi_Minh ở cả hai điểm và reject naive. Frontend chỉ onNotice/thông báo hiện có, stop/DSP/resampler/ScriptProcessor nguyên trạng.
- Native parity: E01 current32/32; E05 a/d mỗi mode32/32; E06 S3 hợp lệ a/d mỗi mode90/90, tổng276/276 text trùng. S2 a/d WER13,709677/9,516129%; S3 a/d17,262970/10,554562%. Không sửa scorer/GT/audio/ref/selected hoặc danh sách10 ID.
- Admission/độ bền: test hai Stop nativepeak≤1, không queue; job giả2s có fallback trước hạn, giữ slot/không late final; phiên3 từ chối; idle/wall clock giả, boundary120s và gói lỗi; B1/B2 bản sửa pass.50 disconnect thật với socket giả: RSS280,367188→280,378906MiB (+0,011719), session sống0, quota0.
- Phát đúng nhịp85ms trong Docker qua handler/hậu xử lý thật: N1/N2 ×5/15/30s ×20 wave =120 wave/180 phiên. p95 server N1(5/15/30s)=394,211/420,860/796,634ms; N2=221,182/412,810/800,159ms; max toàn tập828,376ms,0/180 final≥1s. Chọn d103/180, a77/180; N2/30s d3/40, a37/40, không che số fallback bằng điểm offline độc lập. Đây là server nhận Stop→send final bằng transport RAM/socket giả, không browser click/TCP hoặc full backend+BGE-M3/RAG.
- Toàn backend pytest282 pass; frontend npm test32 pass và typecheck exit0. Lượt pytest đầu tmp nằm trong repo làm test wheel vẫn nhìn thấy config ancestor; giữ log cũ, đổi /tmp ngoài repo đúng giả định test rồi chạy lại toàn suite, không sửa test cũ/paths.py. Npm ci theo lockfile; Node child process cần thoát sandbox EPERM. Loader preflight missing-file/telemetry INFO được kiểm trên diff cuối.
- Giữ ASR_FINAL_OFFLINE=0 trong suốt đo/gate, chỉ bật1 sau khi đủ8 mục pass theo phiếu. Smoke fresh process default1 trả d và override0 trả a/disabled; tail/B1/B2 vẫn giữ khi lui. Chưa commit/đổi nhánh/deploy; không I-2/AudioWorklet/alias/VAD/compose.671 file bảo vệ ngoài phần sản phẩm được phép sửa giữ nguyên; giữ thay đổi ngoài phạm vi đã có trước.
- Đầu ra: testing/i1_integration/{postprocess_before,run,report}.py, README.md; outputs/I1/20261202-I1; reports/I1_tich-hop.md. Code đổi đúng bảng TASK-10 +3 file unit mới và1 frontend test. Không còn phép đo bắt buộc đang chạy; người dùng/review kiểm diff trước triển khai, xem hướng dẫn đọc log trong báo cáo để biết độ dài lượt nói thật. I-2 và TASK-08 vẫn hoãn.

### 2026-12-02 — Người dùng duyệt H, Claude giao TASK-10
- Người dùng duyệt tách tích hợp: **I-1 trước**; I-2 (VAD tăng dần, watchdog client, bỏ QWEN cho mic) hoãn. Chưa chắc độ dài lượt nói thực tế nên I-1 có log đo.
- Giao TASK-10 (tích hợp I-1; lần đầu được sửa code sản phẩm; không commit).

### 2026-12-02 — Claude (review TASK-09)
- REVIEW-09: đạt. Số liệu chất lượng/tải khớp JSON gốc. Khuyến nghị tách tích hợp: I-1 (tail, final d một slot không hàng đợi, giới hạn, B1/B2, cờ lui) rồi I-2 (VAD tăng dần, watchdog client, bỏ QWEN cho mic) sau khi đo. Cần đo thời gian hậu xử lý (`finalize_segments`) ở đầu I-1. Chờ người dùng duyệt H và trả lời độ dài lượt nói của khách.

### 2026-12-02 — Codex (TASK-09: giai đoạn G hoàn tất, chờ duyệt H)
- Tạo FINAL_RECOMMENDATION.md từ REVIEW-01…07, báo cáo E01–E08/B1B2 và code/config hiện tại. Chỉ đọc JSON sẵn có để đối chiếu số đếm, không chạy thí nghiệm/ASR mới; không chỉnh báo cáo lịch sử để xóa hạn chế.
- Tóm tắt dùng90 S3 hợp lệ làm bảng chính, phân biệt view S3 post400 và flush0; S2 giữ28 provisional. Giữ số mẫu/denominator, WER/NumAcc/TailDel đúng nguồn, không hứa chất lượng mode d cho toàn chính sách trộn có fallback.
- Theo quyết định người dùng/REVIEW-07: đề xuất tối đa2 phiên streaming (2 cuộc chỉ khách), K1 offline toàn server, queue0. Bận/dự kiến trễ trả a ngay; hai Stop30s có thể cùng fallback. Ngưỡng seed0,04+0,026L, M1/1,25 và lịch sử service được ghi rõ là chính sách mới cần test, không là kết quả E08. Raw deadline900ms/server send950ms, candidate a + watchdog client950ms để kiểm mục tiêu hiển thị<1s.
- Audio≤30s ưu tiên d khi được admission; >30s dùng c chỉ khi span đã chuẩn bị, từng vùng sau merge≤30s và đủ ngân sách tổng. Đề xuất VAD incremental cần gate parity/CPU, chưa sẵn thì long dùng a. Bỏ đề xuất chờ4s của E05 theo yêu cầu mới; không chạy whole-buffer dài hoặc làm worker hủy native ở bản đầu. Job native quá hạn vẫn giữ K tới khi kết thúc.
- Giữ tail1s, beam4/threads2/chunk≈85ms, resampler/DSP mặc định; không thêm thu sau Stop, hotwords/prebuffer. AudioWorklet chưa quyết, chờ TASK-08. B1 sửa hai điểm lấy ngày; B2 safe send/close; mic bỏ QWEN theo lời gọi/snapshot catalog trước ready, bounded hậu xử lý có fallback raw. Tất cả chỉ là đề xuất, code sản phẩm chưa đổi.
- Có bảng thay đổi từng file/hàm, module finalizer mới dự kiến, cấu hình mới (ASR_FINAL_OFFLINE để lui về a), RAM/CPU quan sát và dự trữ đề xuất tách riêng; lưu ý Compose không có memory limit và backend/BGE-M3 chưa đo cùng. Kế hoạch sau tích hợp có exact-text/metric gates, N2/deadline/late-slot/50 disconnect/B1B2 đã sửa/UI một final, toàn pytest/npm test/typecheck. Không tự chốt Docker sizing từ RSS ASR riêng.
- G xong; H chờ6 lựa chọn ở mục8, I chưa làm. Chỉ tạo reports/FINAL_RECOMMENDATION.md và sửa reports/STATUS.md; không sửa sản phẩm/reference_eval.py/audio/metadata/ref_text, không commit/tích hợp. Giữ thay đổi ngoài phạm vi có sẵn.

### 2026-12-02 — Claude (review TASK-07)
- REVIEW-07: đạt. Tính lại gate A (1062/1062 khớp) và các cell B chính: khớp. Đọc đề xuất N=1/K=1 là kết quả của tiêu chí final ≤1s, không phải giới hạn sản phẩm; hướng đúng là admission: một final offline tại một thời điểm, còn lại dùng streaming final.
- Người dùng chốt: final < 1s, 1–2 người đồng thời. Giao TASK-09 (FINAL_RECOMMENDATION). AudioWorklet (TASK-08) chờ người dùng thu.

### 2026-12-02 — Codex (TASK-07 hoàn tất, chờ review)
- Gate A: StreamingSession/load_recognizer thật, một recognizer chung/stream riêng theo thread. 90 S3 hợp lệ +28 S2, current/a/d chạy tuần tự354 lượt rồi N2/4/8:1062/1062 final text trùng. Không có trường hợp phải dừng vì lệch; offline recognizer chung cũng qua.
- B: producer độc lập đúng nhịp85ms vào transport RAM, consumer một thread/phiên; không replay nhanh.36 wave N1/2/4/8 ×5/15/30s ×K1/2/4,135 phiên. Stop cùng mốc dự kiến; đo cả backlog streaming+tail1, hàng đợi semaphore, offline d pad0,2. Thêm2 wave30s N1/K1 vì quan sát dao động N1/K2=1,023s. Tổng38 wave/137 phiên, text không lệch N1/K1 cùng audio. Lưu timestamp thực, changed partial, send lag/server queue, service RTF, CPU/RSS.
- Đề xuất bảo thủ N1/K1 khi ưu tiên final d≤1s cho audio≤30s: ba lượt30s0,7147/0,8376/0,8185s. N2/30s: K1/2/4 p95 lần lượt1,6915/1,3888/1,3944s; N8/30s lên6,1086/5,4833/5,3750s. Partial hiển thị p95 gộp N1/2/4/8=37,8/53,6/64,6/83,0ms; không suy N8 có thể final offline dưới1s. K4/N8/30s RSS sampled1520,8MiB. Chưa đo TCP/UI/hậu xử lý hoặc toàn backend/BGE-M3, không coi đây là SLA.
- Môi trường i5-12450HX/12 logicalCPU, Docker Desktop5,67GiB, compose không có memory/cpu limit. Worker riêng từng cell trần4GiB/no-swap, không quota CPU; không đổi giới hạn Desktop hoặc dừng db/rest/qdrant. Đề xuất idle20s, audio max120s/wall max180s, hàng đợi offline hữu hạn và fallback streaming nếu không còn ngân sách; thread decode đã chạy phải giữ slot tới khi kết thúc. Các guard chưa áp dụng.
- C:50 disconnect giữa chừng sau5 warmup, handler thật/socket giả cùng event loop;0 lỗi, weakref Python session còn sống0, RSS279,578→279,766MiB (+0,188). Chưa thấy rò rỉ trong50 lượt, không chứng minh native leak dài hạn. Burst5s producer0,0976s; slow mỗi gói1s span57,9995s; final cùng text baseline5s. Odd/NaN/empty error+close1011, >64000byte close1009.
- C120s phát thực: wall120,028s, stream finish0,0265s; RSS288,855→288,879MiB gần phẳng, PCM nạp sẵn. Router guard đúng120s rồi vượt1mẫu close1009 kiểm bằng counter double riêng. VAD19 vùng có vùng57,912–98,274 (40,362s), guard sau merge kích hoạt fallback streaming, không chạy offline toàn buffer/vùng quá30s.
- D:2 unittest pass (minh họa hành vi lỗi hiện tại). B1 cùng instant UTC18h15/10 ↔ VN01h16/10: call_date15/10 và “mai gọi lại”16/10 thay vì17/10, callback vẫn unconfirmed. B2 generic error gửi socket giả đóng làm RuntimeError phụ thoát. Báo cáo mô tả ZoneInfo trước date ở cả2 điểm và helper send/close best-effort; chưa sửa sản phẩm.
- Code testing/e08_load/{run,summarize,test_known_bugs}.py, README.md; outputs/E08/20261202-task07/ có raw text/timestamp/resource/log, complete/confirmation_complete/checks/integrity. Hai báo cáo E08_tai-do-ben.md và B1B2_loi-da-biet.md. Hash674 file đầu vào/sản phẩm giữ nguyên; không sửa reference_eval.py/audio/metadata/ref_text, không commit/đổi nhánh/E09/tích hợp. Giữ thay đổi ngoài phạm vi có sẵn.
- Không còn phép đo bắt buộc đang chạy; bàn giao review TASK-07. TASK-08/AudioWorklet vẫn theo phiếu riêng, chưa làm trong phiên này.

### 2026-12-02 — Claude (review TASK-06, giao TASK-07)
- REVIEW-06: đạt. Chấm lại 90 take và tính lại khung từ metadata: khớp. E07: hotwords khả thi nhưng không có lợi, không áp dụng. E06b-lite: không thấy rớt khung.
- Phát hiện ngoài phạm vi: nhận diện SKU sau ASR chỉ đúng 4/12 trên giọng thật, và 4/6 ngay cả trên câu kịch bản gốc (alias thiếu). Không thuộc kế hoạch này.
- Giao TASK-07: E08 (đúng đắn song song, tải, độ bền) + minh họa B1/B2.

### 2026-12-02 — Codex (TASK-06 hoàn tất, chờ review)
- Phần A tái dùng ASR, gọi finalize_segments thật theo router một segment khách; catalog snapshot40 sản phẩm, QWEN tắt, không Supabase. S1 a/d SKU3/4 và4/4; entity22/29 và27/29. GT text control26/29, SKU3/4, không phải trần toán học. Giữ nguyên raw_text riêng.
- S3 chính90 take theo xác nhận nghe của người dùng: còn12 take tên sản phẩm, a đúng/sai/thiếu=0/0/12, d=4/0/8. Đối chiếu100: a0/0/20, d6/1/13. Không còn take hợp lệ Senko/RunLite; không suy yếu điểm model từ các take người đọc sai. Ref sáu câu qua hậu xử lý chỉ tìm4/6 SKU, cho thấy giới hạn alias/đơn vị độc lập với ASR.
- SKU d dưới gate90% nên chạy đầy đủ B. Probe sherpa-onnx2.0.3 a/d đều khả thi, pretokenized BPE54 cụm phủ40SKU, roundtrip đúng, không OOV/ignored warning; không giả lập SentencePiece probability. Sweep score1/1,5/2 cả d rồi a trên100S3+4S1+28S2:792 lượt mới, thêm28 baseline d/S2 pad0,2=820, cộng2 probe decode.
- D trên90: SKU vẫn4/12, WER10,5546%→10,8229/11,0018/11,3596%; không áp dụng hotwords. A score2 SKU1/12 nhưng WER/NameCER tăng. S3 âm tính78 và S2 âm tính từ vựng21 không thấy trọn tên chèn/FalseSKU; S1 không có whole-call âm tính nên FalseIns N/A, thêm kiểm SKU ngoài scope GT (0) với giới hạn rõ trong báo cáo. Bảng100 chỉ đối chiếu, không dùng quyết định.
- E06b-lite đọc đủ110 metadata/11072 callback/10962 interval: input counter liên tục, delivery p99/max91,3/93,2ms, không interval>128ms. Render step error tuyệt đối p95/max5,333/13,333ms; drift toàn take max16ms. Chưa có bằng chứng mất callback block, không chứng minh không mất trước callback hoặc suy AudioWorklet.
- Code e07_names/{postprocess,hotwords,probe_passthrough,evaluate,report}.py và e06b_frames/run.py. Outputs E07/20261202-103712, E06b/20261202-103722; báo cáo E07_ten-san-pham.md và E06b_rot-khung.md. task06_checks.json xác nhận665 file bảo vệ và hash code sản phẩm không đổi,32 nhóm metric và invariant khớp. Giữ thay đổi ngoài phạm vi có sẵn; không commit/đổi nhánh, không E08.
- Không còn phép đo bắt buộc đang chạy. Tiếp theo: review TASK-06; nếu cần tăng coverage thì thu Senko/RunLite hợp lệ, xem xét alias có bằng chứng theo nhiệm vụ mới. AudioWorklet và E08 vẫn chưa làm.

### 2026-12-02 — Claude (người dùng xác nhận take nghi vấn)
- Người dùng đã nghe: S3_01/S3_08 (preset 0) file thu lỗi không có âm thanh; 8 take còn lại do người đọc đọc sai. Ghi tại `S3_user_confirmed_invalid.json`.
- Bảng 90 take (bỏ 10 take này) là bảng hợp lệ. Rút lại nhận định "tên sản phẩm là điểm yếu của model". Hạ ưu tiên hotwords; TASK-06 đã được bổ sung mục CẬP NHẬT.
- Câu hỏi mở "ai thu S3" đã xong.

### 2026-12-02 — Claude (review TASK-05, giao TASK-06)
- REVIEW-05: đạt. Chấm lại khớp. Giọng thật: WER thường 19,0% → 12,5%, nhanh 21,7% → 14,7% với final offline; NumAcc nhanh 72% → 94%.
- Điểm yếu còn lại: tên sản phẩm. Cần đo ở cấp SKU (hậu xử lý catalog) trước khi quyết định hotwords.
- Giao TASK-06: SKU/entity, E07 hotwords, E06b-lite (rớt khung từ metadata).

### 2026-12-02 — Codex (TASK-05 hoàn tất phần chấm)
- Sửa quy tắc lựa chọn trong e06_s3/selection.py: thời gian Stop–Start ≥1.5s và RMS active ≥0.003, sau đó take mới nhất đúng DSP. Đây là loại gần im lặng, không xác nhận có lời. Chốt selected.json 100 take trước ASR; S3_03/preset0 chọn 20261201T165850_19cc011bbf6944969f5b09bfaaa61779 thay take 1.0106875s. Thời gian ngắn nhất trong tập chốt 1.8986875s.
- Chạy builder trong Docker, giữ span từ kịch bản, tạo manifests 100 take cho từng view tại output; không sửa raw/metadata/ref. Docker Desktop ban đầu tắt, đã khởi động đúng bản cài theo tài khoản; sửa tên module select.py thành selection.py để không che stdlib trước khi ASR bắt đầu.
- Chạy thật 1760 lượt ASR Docker CPU: d/S3 100 take trước, rồi current/a, 4 view flush x 3 mode, head_cut a/d, greedy/beam8 trên 30 quiet nhanh. Code e06_s3/{selection,run,summarize,report}.py và README.md. Output E06/20261202-095555.
- Baseline đủ 30 thường: current/a/d WER 19.021739/19.021739/12.500000%; 30 nhanh: 21.739130/21.739130/14.673913%. NumAcc nhanh 72.222222% → 94.444444% với d. Greedy/beam4/beam8 nhanh: 21.739130/21.739130/20.652174%; beam8 bớt 4 lỗi từ, d vẫn tốt hơn.
- Flag 10 take WER d/S3 >40%, không tự bỏ khỏi bảng chính. Tất cả bảng có sensitivity bỏ cùng 10 ID; báo cáo nghi vấn có ref/hyp/file/link nghe raw và view đã chấm. 8 take liên quan tên sản phẩm, 2 take DSP preset0 S3_01/S3_08 WER100%; chưa nghe nên chưa xác nhận là đọc sai.
- E06a: mốc flush tối thiểu đạt tương đương 400ms trên cả all/number-ending và sensitivity: current 250ms, a/d 150ms. A 0→150 chỉ bớt 1 từ, TailDel 2→2%; d bớt 1 từ, TailDel 4→3%, NumAcc không đổi. Không kết luận flush càng lâu càng tốt.
- E06c: giữ DSP mặc định; preset3 WER a/d 16.0/10.4% so default 42.4/36.8% nhưng chỉ thắng 4/10 và 5/10 câu. Default chịu ảnh hưởng hai take WER100%; có sensitivity theo cặp câu chung. Không đổi cấu hình theo số tổng bị nhiễu.
- E06d: HeadDel all100 S3/head_cut không đổi a4% và d2%; sensitivity a0→1.111111% (1/90), d0→0. Chưa đủ kiểm chứng H6. E06b chưa đo, không có take Worklet.
- Báo cáo: S3_baseline.md (8 ví dụ, H1/H2/H3/H5/H6), E06a_flush.md, E06c_dsp.md, E06d_dau-cau.md, S3_take_nghi_van.md. analysis_tables.json có 96 hàng metric đầy đủ/sensitivity; summary.json và conclusions.json lưu số liệu/quyết định.
- integrity.json xác nhận toàn bộ raw/metadata/câu mẫu/scorer giữ nguyên. Không sửa sản phẩm, không commit/đổi nhánh, không làm E07. Hạn chế một người/micro, quiet/fan trộn đợt, DSP khác lần đọc, click ước tính được ghi trong cả 5 báo cáo.
- Tiếp theo/cần người dùng: nghe 10 take nghi vấn, đặc biệt hai take preset0 WER100%; chưa tự sửa ref hoặc thay take sau khi thấy điểm. Người review kiểm tra TASK-05 và quyết định bước tiếp theo.

### 2026-12-02 — Claude (review TASK-04, giao TASK-05)
- REVIEW-04: đạt. candidate_selection chọn nhầm take 1,01s của S3_03/preset 0; take đúng là 20261201T165850.
- Giao TASK-05: chốt tập take, chấm S3 giọng thật, E06a/c/d. E06b chưa có dữ liệu AudioWorklet.

### 2026-12-02 — Codex (bản bổ sung S3 đã đúng)
- Có thêm 4 take, tổng 110; đủ 100/100 slot đúng DSP. Chọn S3_01 preset0 take 20261201T171029_2d28209b300f4df5bb6e8e7114430c7c, EC/NS on, AGC mặc định/getSettings on; không cần thu thêm.
- Take cuối S3_01 lúc 00:11:08 UTC+7 vẫn NS/AGC off, loại khỏi ứng viên preset0 và giữ nguyên file. Đã cập nhật danh sách 100 ứng viên và manifest 110 take/view.
- Chưa nghe/ASR để xác nhận lời đọc; S3 đang làm ở bước kiểm tra nội dung, không còn thiếu slot do cấu hình.

### 2026-12-02 — Codex (kiểm tra sau khi người dùng thu S3)
- Có 106 take / 100 slot danh nghĩa, tổng raw 810.945250s; baseline quiet 63 take và DSP fan 43 take, đều p1/laptop; 6 take ghi lại.
- Tất cả WAV/metadata/frame count/RMS/marker/prefix flush kiểm tra đạt; hậu Stop ít nhất 605.333333ms; không file thiếu hoặc toàn zero.
- Hai take sai DSP: S3_01 preset0 NS/AGC đều off (chưa có bản thay thế); S3_17 preset1 bản ghi lại AGC off, nhưng bản trước đúng. Có 99/100 slot đúng DSP.
- Cần người dùng thu bổ sung S3_01 / fast / preset mặc định / p1 / laptop / fan: EC on, NS on, AGC không khai báo. Không cần đọc lại cả đợt.
- Đã dựng các manifest S3/flush0/150/250/400/head_cut (106 take mỗi view); giữ tất cả raw và metadata nguyên trạng. Danh sách ứng viên theo metadata và audit ở outputs/S3/20261202-recording-check/.
- Chưa nghe/chạy ASR, chưa xác nhận lời đọc đúng kịch bản hoặc chấm E06a–d. Không sửa code sản phẩm, không commit.

### 2026-12-01 — Codex (TASK-04 hoàn tất, chờ người dùng thu S3)
- Tạo web_lab/server.py, index.html, recorder.mjs, capture-worklet.js, resample16k.mjs, s3_script.json, build_manifest.py, browser_smoke.mjs, selftest.py, HUONG_DAN_THU_AM.md. Server chỉ phục vụ trang/lưu WAV, cổng 8765, không ASR.
- Kịch bản 30 câu (8 SĐT / 6 giá / 4 mã-size / 6 sản phẩm / 6 thường), 10 câu subset DSP, 16 câu kết thúc bằng số. Ma trận thu rút gọn hai đợt theo TASK-04, không bắt buộc đủ ma trận PLAN ngay.
- Micro mở trước Ghi, giữ prebuffer; sau Stop thu ≥600ms; lưu raw 16k mono và bộ đếm mẫu product thực, finish riêng, callback timing, constraints/getSettings, peak/RMS/clipping. Ba WAV flush bổ sung dùng chung native callbacks và điểm bắt đầu resampler, tránh lệch pha do crop raw. Mỗi take có sáu file, ID độc nhất/exclusive write.
- Selftest cuối Chrome headless với micro giả: ScriptProcessor/AudioWorklet đều đạt; hậu Stop 645.333/650.667ms. Builder sinh đủ S3/flush0/150/250/400/head_cut; prefix 19107 mẫu bit-exact giữa baseline và flush trì hoãn. Nút Hủy và hàng đợi DSP 40 câu kiểm tra được.
- Đã xóa đúng file giả khỏi data/S3 và giữ fixture trong outputs/E06e/20261201-230848/ready_ui. Chưa dùng micro vật lý, chưa có S3 thật, chưa chạy ASR giọng thật hoặc ma trận DSP.
- E06e: đưa D01–D04 48k qua TypeScript thật bằng Node, chunk 4096 + finish, so với ffmpeg 16k. JS-copy bit-exact TS, thêm kiểm tra 16k/44.1k/48k và chunk invariance. Chạy thật 16 lượt inference Docker CPU: streaming hai nhánh đều 91/647 lỗi (WER 14.064915%); offline ffmpeg 65/647 (10.046368%), product 64/647 (9.891808%). Giữ resampler; không khẳng định product hơn ffmpeg từ một lỗi từ.
- Code E06e: e06e_resampler/run.py, resample.mjs; outputs/E06e/20261201-230848. Báo cáo E06e_resampler.md, S3_cong-cu-thu-am.md, hướng dẫn có lệnh PowerShell chạy server/build manifest.
- Cần ghi rõ: mốc click là render-clock estimate, ScriptProcessor sai số cấp buffer; sample counters thực giao được giữ riêng. Không có timestamp âm học/ASR-ready thật; không coi selftest là dữ liệu S3.
- Không sửa file sản phẩm/reference_eval.py, không commit/đổi nhánh, không tạo giọng TTS thay người thật, không làm E07. Giữ nguyên thay đổi ngoài phạm vi có từ trước.
- Tiếp theo/cần người dùng: review TASK-04 rồi chuẩn bị Chrome/Edge, Python, một micro default của Windows và phòng yên tĩnh; thu đợt 1 (~15 phút) rồi đợt 2 (~15 phút), tùy chọn người/micro thứ hai hoặc nơi ồn. Đọc HUONG_DAN_THU_AM.md.

### 2026-12-01 — Claude (review TASK-03, giao TASK-04)
- REVIEW-03: đạt. Chấm lại 10 ô accuracy, khớp. (d) S2 WER 9,52% so với 13,71% streaming.
- Lưu ý: offline toàn buffer 120s tốn ~4,5 GB RAM, không dùng cho audio dài; đề xuất bỏ worker hủy được ở bản đầu.
- Giao TASK-04: công cụ thu âm S3 + E06e. Sau đó cần người dùng thu âm thật.

### 2026-12-01 — Codex (TASK-03 hoàn tất, chờ review)
- Bước 1 chạy tail 0,8/1/1,2/1,5s trên S1/S2 bằng sweep.py; bổ sung cuối E02_tail_padding.md, không xóa nội dung cũ. Tail 0,8s cho final/metric bằng 1s; 1,2/1,5s thêm một từ cuối ở S2. Giữ tail 1s làm mốc đã chốt.
- Bước 2 chạy thật 5 mode x (4 S1 + 28 S2) = 160 lượt accuracy. Gate (a) khớp E02 tail1 từng text, WER S2 13.709677419354838%.
- WER S2: (b) 10.161290%, (c) 10.322581%, (d) 9.516129%, (b-t2) 10.161290%. (d) giảm 30.588235% tương đối so với streaming, tốt nhất accuracy.
- Timing bắt buộc đủ 60 trial: a/b/b-t2/c x 5/15/30/60/120s x 3. Đo thêm (d) 12 trial ở 5/15/30/60s: p95/max 30s 0.779891s. p95 n=3 là max, không phải production SLA.
- Audio timing chỉ trong testing/data/timing, không có GT và không sửa manifest. 60s cũng phải nối S1 vì từng file đều ngắn hơn 60s; ghi rõ provenance.
- Tiến trình nhiều model dừng tại b120. Xác nhận OOMKilled ở worker 4GiB và khi lặp trong cùng worker 5GiB. Hoàn tất 120s bằng worker riêng, b/b-t2 mỗi trial một tiến trình 5GiB/no-swap; giữ toàn bộ kết quả dở và trạng thái Docker. B120 median 6.960992s, max 9.573141s; RSS cao nhất trong trial hoàn tất 4683276 KiB (~4,47GiB); mẫu RSS cuối trước một lần OOM 5086968 KiB. C120 max 3.415389s, RSS 905740 KiB.
- Đề xuất hai lượt: partial streaming; ≤30s final (d) offline beam 4/threads 4, padding 0,2s hai đầu, deadline 1,0s. >30–120s dùng (c) deadline 4s chỉ khi vùng VAD sau merge ≤30s; nếu vùng quá dài/lỗi/timeout thì giữ streaming final. Cần worker có thể hủy/tái tạo, cache model. Chưa triển khai server hoặc kiểm chứng tải song song.
- Code mới: e05_two_pass/{run,tail_boundary,make_timing,long_worker,extra_timing,finalize,report}.py, resume_long.ps1, README.md; common/offline_vad.py. Sửa common/offline_ref.py thêm threads tùy chọn, mặc định 4.
- Outputs: E02/20261201-223948 và E05/20261201-224132 (UTC+7); báo cáo E05_two_pass.md có đủ bảng accuracy/timing, 5 ví dụ, ngưỡng/fallback và lệnh tái lập. integrity_check.json xác nhận GT/scorer/manifest không đổi.
- Không sửa sản phẩm/reference_eval.py, không commit/đổi nhánh; không làm E06. Giữ các thay đổi ngoài phạm vi có từ trước.
- Tiếp theo: người review kiểm tra TASK-03. Không còn phép đo bắt buộc đang chạy; kết luận còn giới hạn dữ liệu S2 provisional, replay unpaced và thiếu server end-to-end/tải nhiều phiên.

### 2026-12-01 — Claude (review TASK-02, giao TASK-03)
- REVIEW-02: đạt. Chạy lại test_metrics (3/3) và score.measure trên 7 cấu hình × S1/S2, khớp báo cáo.
- Chốt streaming: beam 4 / threads 2 / chunk 85ms / tail 1,0s (S2 WER 13,71%).
- Giao TASK-03: kiểm tra tail 0,8/1,2/1,5s + E05 (final offline hai lượt, độ trễ theo độ dài, RAM).

### 2026-12-01 — Codex (TASK-02 hoàn tất, chờ review)
- Sửa score.py: thêm TailIns (tổng và mean từ chèn cuối), NameCER trên vùng tên căn chỉnh; giữ nguyên WER/CER/tie-break E01. Thêm 3 kiểm thử ngữ nghĩa, tất cả đạt.
- Tạo common/sweep.py, annotate_spans.py, experiment_report.py, test_metrics.py và common/README.md; tạo e02_tail_padding/run.py, e03_decoding/run.py, e04_chunk/run.py.
- Sửa e01_baseline/run.py lấy commit thực tế qua --commit hoặc Git; e01_baseline/report.py chỉ đọc manifest, bỏ annotation ghi ngược. annotate_spans chạy riêng, xác nhận idempotent và giữ nguyên ref_text.
- Chạy thật Docker sc2026-api:gpu, provider CPU. E02 5 cấu hình, E03 9, E04 5, tất cả trên S1 (4) + S2 provisional (28): 608 lượt clip. Không chạy E05.
- Gate baseline đạt: final text khớp E01 toàn bộ S1/S2, WER 14.683153013910356 / 24.516129032258064. Bằng chứng baseline_check.json trong output E02/tail0.
- E02 chọn tail 1s: S2 WER 13.709677%, TailDel 0% (baseline 24.516129% / 96.428571%); TailIns 0 trên S1/S2 ở mọi mức. Mức tăng T_final lớn nhất theo cặp clip: S1 31.877ms, S2 63.338ms, dưới 150ms.
- E03 giữ modified_beam_search / paths 4 / threads 2, tail 1s: S2 beam 8 không cải thiện WER, tốn thêm RTF. Beam 8 có lợi nhẹ trên S1; ghi đủ số liệu, không suy rộng ra nói nhanh.
- E04 giữ 85ms: 20/40/85/160/320ms có final text và WER giống hệt nhau; partial thay đổi tổng S1 243, S2 198 ở mọi mức. T_first là thời gian tính toán unpaced, không phải latency trình duyệt.
- Outputs: testing/outputs/E02/20261201-222628/, E03/20261201-222822/, E04/20261201-223201/ (timestamp UTC+7). Mỗi báo cáo có đủ cấu hình x dataset, ví dụ, lệnh tái lập và định nghĩa/hạn chế metric.
- Báo cáo: E02_tail_padding.md, E03_decoding.md, E04_chunk.md. E02 đã ghi báo cáo/cập nhật trạng thái trước E03; tương tự E03 trước E04.
- Không sửa sản phẩm/reference_eval.py, không commit/đổi nhánh; giữ các thay đổi ngoài phạm vi có từ trước. SHA256 scorer vẫn a99265d5a62d4da879b70cc899aac993f221042d4b3992b3394c708983247def (xem tool_checks.json để đối chiếu hash đầy đủ).
- Việc còn lại: người review kiểm tra TASK-02. S2 vẫn provisional, S4 hoãn theo REVIEW-01, không có blocker mới cần người dùng quyết định trong task này. Chưa tích hợp các đề xuất vào sản phẩm.

### 2026-12-01 — Claude (review TASK-01, giao TASK-02)
- REVIEW-01: đạt có điều kiện. Đã chạy lại `score.measure` từ outputs, số liệu khớp báo cáo.
- Quyết định: dùng S2 (28 clip, provisional) cho E02–E05; S4 hoãn, sẽ lấy từ S3 do người dùng thu.
- Giao TASK-02: sửa công cụ (sweep, TailIns, NameCER, tách annotate) + E02, E03, E04.

### 2026-12-01 — Codex (TASK-01)
- Tạo `testing/common/{stream_sim,offline_ref,score}.py`, `testing/e01_baseline/{run,short_clips,report}.py`.
- Tạo manifest S1 (4), S2 sơ bộ (28/34 lượt, 2–15s), S4 (0), dữ liệu và kết quả trong vùng gitignored.
- Chạy thật Docker image `sc2026-api:gpu`, provider CPU; không có image `sc2026-api:local`. Audio nguồn 48kHz được đổi sang 16kHz bằng ffmpeg.
- Simulator khớp StreamingSession 3/3 đoạn. S1 WER streaming 14.683153%, offline 10.046368%, TailDel streaming 75%; WER/CER khớp BTC sau làm tròn 1 số lẻ.
- Đầu ra: `testing/outputs/E01/20261201-151716/` và `short-20261201-151805/` (timestamp UTC container; ngày phiên theo Asia/Bangkok).
- Báo cáo: `A_du-lieu-va-cong-cu.md`, `E01_baseline.md`; ghi rõ các giới hạn đo latency, span số, biên clip chưa nghe kiểm tra.
- Chưa đủ nghiệm thu A/E01: thiếu xác nhận S2 và nguồn bổ sung, S4 chưa có. Không chạy E02.
- Có sẵn thay đổi ngoài phạm vi ngay đầu phiên (.gitignore, rag_index, env.eval); giữ nguyên. Không commit, đổi nhánh hay sửa reference_eval.py.
- Bước tiếp theo/cần người dùng: cung cấp nguồn 152 cuộc và timestamp nếu có; xác nhận mốc clip/GT cho S2/S4, sau đó chạy lại và review.

### 2026-12-01 — Claude (lập kế hoạch)
- Tạo `testing/README.md`, `testing/PLAN.md`, `testing/.gitignore` và `reports/` (README, TEMPLATE, STATUS).
- Đã đối chiếu code: beam search 4 paths đã là mặc định; resampler phía client đạt chuẩn;
  thiếu tail padding; frontend bỏ audio đuôi khi Stop; dùng ScriptProcessor; lỗi múi giờ UTC.
- **Bước tiếp theo:** giai đoạn A (dữ liệu và công cụ), sau đó E01.
- **Cần người dùng:** trả lời các câu hỏi mở ở trên.
