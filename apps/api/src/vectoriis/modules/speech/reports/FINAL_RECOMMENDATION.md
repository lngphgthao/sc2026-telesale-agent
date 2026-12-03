# Đề xuất cuối — Streaming ASR cho 1–2 cuộc gọi

- **Giai đoạn G: xong bản đề xuất; chờ người dùng duyệt ở H. Chưa tích hợp.** Ngày 2026-12-02, Codex.
- Repo `D:\Sudo\FinalProject\Testing\SC2026`; `SPEECH` là `apps/api/src/vectoriis/modules/speech`, `LAB` là `SPEECH/testing`. Các đường dẫn code bên dưới tính từ repo nếu không ghi khác.
- Mốc code đã đo: `4eb1d140df606c101263568b13b4f5e821778e1e`; Docker `sc2026-api:gpu`, provider CPU, sherpa-onnx 2.0.3, i5-12450HX / 12 logical CPU. Không suy kết quả này cho phiên bản hoặc máy khác.
- Phiếu: [TASK-09](tasks/TASK-09_final-recommendation.md). Đã đối chiếu [REVIEW-01](reviews/REVIEW-01.md), [02](reviews/REVIEW-02.md), [03](reviews/REVIEW-03.md), [04](reviews/REVIEW-04.md), [05 và bản cập nhật](reviews/REVIEW-05.md), [06](reviews/REVIEW-06.md), [07](reviews/REVIEW-07.md). TASK-09 chỉ đọc báo cáo/JSON đã có và tính số đếm từ chúng, **không chạy thí nghiệm hay ASR mới**.

## 1. Tóm tắt để duyệt

**Chọn hai lượt có admission: tối đa 2 phiên streaming, nhưng chỉ 1 final offline đang chạy, không có hàng đợi offline.** ASR chỉ thu **khách**, mỗi cuộc đúng một phiên (`speaker=C`, `role_source=declared_customer_micro`), không có luồng nhân viên. Nếu thêm luồng nhân viên sau này, số phiên và tải tăng gấp đôi; phải đo lại trước khi nâng giới hạn. Final hiển thị phải **dưới 1 giây sau Stop**, kể cả khi offline bị từ chối hoặc quá hạn.

Partial giữ streaming beam 4 / threads 2 / gói khoảng 85 ms; thêm **1 giây mẫu zero ngay trước `input_finished()`**, không ngủ chờ một giây. Final ưu tiên offline **d** (int8, beam 4 / threads 4, padding 0,2 giây mỗi đầu) với audio ≤30 giây **khi slot rảnh và còn ngân sách**. Audio dài hơn đi nhánh VAD **c**, kiểm từng vùng sau gộp ≤30 giây và ngân sách tổng; nếu không đủ điều kiện thì dùng ngay final streaming. Không giữ deadline 4 giây từng đề xuất ở E05: quyết định mới <1 giây của người dùng thay thế nó.

### Chất lượng đã được review xác minh

Đơn vị %. `current`: tail 0; `a`: tail 1 giây; `d`: offline pad 0,2 giây hai đầu. WER chấm **raw ASR**; NumAcc là khớp nguyên span từ số, không phải accuracy entity nghiệp vụ. TailDel là tỷ lệ clip bị xóa ít nhất một trong ba từ ref cuối theo căn chỉnh, không phải tỷ lệ mẫu âm thanh mất.

| Tập / số mẫu | WER current → a → d | NumAcc current → a → d | TailDel current → a → d | Nguồn đã review |
|---|---|---|---|---|
| S2 provisional: 28 clip / 620 từ / 27 span số | 24,516129 → 13,709677 → 9,516129 | 74,074074 → 85,185185 → 85,185185 | 96,428571 (27/28) → 0 → 0 | E01/E02/E05; REVIEW-01/02/03; [Q1] |
| S3 view S3: 90 hợp lệ / 1.118 từ / 62 span số | 17,262970 → 17,262970 → 10,554562 | 77,419355 (48/62) → 77,419355 → 91,935484 (57/62) | 0 → 0 → 0 | S3_baseline; REVIEW-05 cập nhật/06; [Q2] |
| S3 yên tĩnh nói thường: 27 take / 335 từ / 18 span số | 15,820896 → 15,820896 → 8,955224 | 77,777778 (14/18) → 77,777778 → 100 (18/18) | 0 → 0 → 0 | Cùng [Q2] |
| S3 yên tĩnh nói nhanh: 26 take / 324 từ / 18 span số | 16,358025 → 16,358025 → 10,185185 | 72,222222 (13/18) → 72,222222 → 94,444444 (17/18) | 0 → 0 → 0 | Cùng [Q2] |
| S3 **flush0**, sát hành vi Stop sản phẩm: 90 hợp lệ / 1.118 từ / 62 span số | 17,173524 → 16,636852 → 11,538462 | 79,032258 → 83,870968 → 88,709677 | 5,555556 (5/90) → 0 → 1,111111 (1/90) | E06a; REVIEW-05, dùng danh sách loại đã xác nhận; [Q2] |

S3 chính là **90 take**, loại đúng 10 ID do người dùng nghe và xác nhận không hợp lệ, không loại vì muốn điểm đẹp. Bảng 100 take trong các báo cáo cũ chỉ đối chiếu lịch sử. View S3 có pre500/post400 ms; flush0 kết thúc khi Stop nên không được lấy điểm S3 post400 làm lời hứa cho browser không flush. Offline không tốt hơn mọi clip/chỉ số: S2 NumAcc a/d bằng nhau; S3 flush0 d còn một TailDel trong khi a không có. Nêu số mẫu thay cho khoảng tin cậy chưa được ước lượng; các take lặp một người không độc lập để suy độ tin cậy dân số.

### Tốc độ, tải và lựa chọn vận hành

- E08 so tuần tự với N=2/4/8: **1.062/1.062 final text trùng**, gồm current/a/d trên 118 clip (90 S3 hợp lệ +28 S2). Có **38 wave / 137 phiên** đo tải; không phải 137 người độc lập. [REVIEW-07](reviews/REVIEW-07.md), [L1].
- N=1/K=1, audio30s, ba lượt Stop→raw final d: **0,714692 / 0,837604 / 0,818452 giây**. Với N=2/audio30s, K=1/2/4 có p95 lần lượt **1,691487 / 1,388838 / 1,394383 giây** nếu cứ chờ offline. Đây là lý do chọn K=1 **không xếp hàng**, không phải giới hạn hệ thống ở một cuộc. p95 mỗi wave n≤8 là max mẫu, chưa là SLA. [L1], REVIEW-07.
- Streaming final tail1s trong ma trận E08 chậm nhất khoảng **0,1963 giây**; partial **có thay đổi text** p95 gộp N=2 là **53,6 ms**, N=8 là **83,0 ms**. Không nhầm với thời gian từ bắt đầu nói tới partial đầu. Đây là transport RAM, chưa gồm mạng, browser hoặc `finalize_segments`. [E08](E08_tai-do-ben.md), [L1].
- Chốt: giữ DSP mặc định và resampler; không hotwords; không thu thêm 150–400 ms sau Stop. **AudioWorklet chưa quyết, chờ TASK-08; giữ ScriptProcessor.** Sửa B1/B2 khi được duyệt tích hợp.

**Phần mới cần kiểm chứng sau tích hợp:** admission N2/K1 không hàng đợi, ước lượng thời gian, deadline toàn luồng, VAD chuẩn bị trong lúc thu và đường hậu xử lý có giới hạn. Chưa có phép đo chứng minh chính sách mới trả hai final hiển thị <1 giây; đây là tiêu chí bắt buộc để cho phép dùng, không phải kết luận từ E08.

## 2. Thiết kế chọn và hợp đồng thời gian

### 2.1. Giữ đường partial, hoàn tất streaming trước

Giữ model streaming fp16 chunk-32/left-128 hiện có; `load_recognizer` cache một recognizer trong tiến trình, stream riêng mỗi phiên. Beam `modified_beam_search`, paths4, threads2 theo [E03](E03_decoding.md) / REVIEW-02. Giữ ScriptProcessor4096 mẫu và `StreamingResampler`; ở nguồn48k tương ứng khoảng85,33 ms, không mặc định mọi sample rate tạo gói chính xác85 ms. Không thêm bước chia gói/chỉnh DSP. [E04](E04_chunk.md) cho final giống nhau ở20/40/85/160/320 ms trên S1/S2; không chứng minh chunk nhỏ giảm latency browser.

`StreamingSession.finish()` thêm zero trực tiếp vào stream và decode, rồi `input_finished()` và decode cuối, chỉ một lần. Không gọi `accept()` như audio khách để làm tăng `samples` hoặc lưu zero vào buffer offline. `samples`, `duration_ms`, giới hạn120s và ngày ghi âm chỉ tính audio thật. Giữ raw final a làm dự phòng kể cả khi offline đã được phép chạy. [E02](E02_tail_padding.md), REVIEW-02/03: 0,8s đã bằng1s trong tập thử nhưng giữ mốc1s; 1,2/1,5s thêm một lỗi chèn cuối S2, không tăng padding tiếp.

### 2.2. Admission hai cuộc gọi và ngân sách offline cụ thể

**N=2** là số phiên ASR streaming toàn server; **K=1** là số job native offline toàn server, bao gồm job quá hạn vẫn đang chạy. Mỗi phiên chỉ được một job final. Bản đầu dùng **một process ASR** để semaphore thực sự dùng chung; chạy nhiều Uvicorn worker/replica mà mỗi process có semaphore riêng sẽ nhân K và RAM, không được gọi đó là K=1 toàn server. Nếu cần nhiều process phải có admission dùng chung và đo lại.

Trước `ready`, kiểm quota phiên và model streaming đã warm. Phiên thứ ba bị từ chối kèm thông báo bận; không mở thêm model vì quota đã hết. Offline/VAD/cached catalog chưa sẵn sàng thì phiên vẫn dùng streaming; không cold-load model/network trong đường Stop. Model streaming không sẵn thì báo không mở được ASR.

**Đề xuất thời gian (các ngưỡng thiết kế mới, chưa benchmark):**

| Mốc / guard | Giá trị mặc định | Hành vi |
|---|---|---|
| Mục tiêu người dùng | click Stop → final hiển thị **<1.000 ms** | Phải đo đồng hồ client ở kiểm tra tích hợp |
| Hạn chờ raw offline | Stop nhận ở server + **900 ms** | Quá hạn dùng final a đã có, không đợi job kết thúc |
| Hạn hậu xử lý / gửi final ở server | Stop nhận + **950 ms** | Cần chặn cả hậu xử lý; có đường trả streaming raw khi nó chậm |
| Watchdog client | click Stop + **950 ms** | Chốt streaming candidate đã nhận nếu final chọn chưa đến; bỏ mọi final đến muộn |
| Hàng đợi offline | **0 job** | Try-acquire K nguyên tử; bận thì streaming ngay, không await semaphore |

Server finish a trước và gửi thêm sự kiện **`streaming_final` candidate** (raw text, không tự gọi `onFinal` ở client). Nếu biết offline không thể dùng thì gửi `final` ngay. Candidate giúp client có final streaming đúng nghĩa để dùng nếu mạng/hậu xử lý làm final chọn đến muộn; **không lấy partial cuối giả làm final**. Client/server cùng bảo đảm chỉ có một lần chốt kết quả cho request; candidate không được tự gửi vào chat. Timer client tính từ click Stop, không tính lại khi server gửi ready/candidate. Nếu tới watchdog vẫn chưa có candidate/final thì báo kết nối chậm, dừng phiên; không tự tạo transcript hoặc hứa final đầy đủ. Mạng mất, JS main thread bị treo vẫn có thể vi phạm thời gian; phải kiểm tra thực tế và không biến số liệu RAM-transport thành bảo đảm cho mạng bất kỳ.

Để chọn job d với **L≤30s** sau khi đã có a, dùng ước lượng service (không gồm thời gian đã trôi):

`E_d(L) = M × max(0,04 + 0,026 × L, 1,10 × P95_service_cùng_nhóm_độ_dài)` giây.

- Hệ số `M=1` nếu chỉ còn một phiên ASR; `M=1,25` khi hai phiên vẫn đang hoạt động/finishing. Đây là biên an toàn đề xuất cho CPU, không phải hệ số đã đo trong E08.
- Chưa có20 quan sát cùng nhóm (≤5s, >5–15s, >15–30s) thì dùng max service đã quan sát thay P95; chưa có quan sát thì dùng biểu thức seed. Lưu service cả job trễ, không chỉ job hoàn thành sớm; reset lịch sử khi đổi model/máy/config.
- **Chỉ chạy nếu slot rảnh và `elapsed_Stop + E_d(L) < 0,900s`.** Nếu không thì trả a ngay. Với M=1, seed5/15/30s là0,170/0,430/0,820s; 30s chỉ có thể được nhận nếu elapsed<80ms và dữ liệu runtime chưa nâng ước lượng. Với M=1,25, seed30s=1,025s nên từ chối khi cả hai phiên còn hoạt động. Những ngưỡng này là phép tính của chính sách, không phải latency mới đo được.
- Còn ngân sách nhưng job lỗi/rỗng hoặc vượt deadline thật vẫn dùng a; ước lượng không thay timeout. Không trì hoãn gửi a để “chờ xem slot có rảnh không”. Không công bố tỉ lệ chất lượng d của cả tập như chất lượng của chính sách trộn d/a.

**Hai phiên30s Stop cùng lúc:** E08 đã thấy chờ K1 dẫn tới1,69s, còn K2/4 vẫn khoảng1,39s. Chính sách mới không lặp cách đó. Hai phiên finish a độc lập; nếu M vẫn là1,25 thì cả hai trả a ngay theo guard dự kiến. Nếu một phiên đã giải phóng quota hoặc một job ngắn đủ ngân sách thì chỉ tối đa một job được nhận; phiên còn lại dùng a. **Không cam kết mỗi cặp Stop phải có một final offline**. Người dùng đã chọn giữ thời gian thay vì đợi chất lượng offline.

Timeout chỉ dừng **chờ/nhận kết quả**, không hủy native decode giữa chừng. Job vẫn giữ semaphore K tới khi thread thật sự kết thúc; late result không gửi socket, không đổi transcript đã chốt. Có strong reference tới task để thu exception/cleanup, giải phóng PCM khi job xong; không nhả K trong `finally` của coroutine đã timeout. Không tạo process hủy được ở bản đầu, theo REVIEW-03. Với slot còn bận do job muộn, phiên sau dùng streaming.

### 2.3. Audio >30s: VAD có guard và cùng deadline <1s

Không chạy d toàn buffer dài. Dùng cấu hình c đã thử: Silero threshold0,25, window512 mẫu, min silence0,35s, min speech0,2s, max speech30s, padding vùng0,16s ở biên và merge vùng chồng. Không thêm padding d vào vùng c nếu muốn khớp E05/c. [E05](E05_two_pass.md), REVIEW-03.

VAD cả file sau Stop không đủ để bảo đảm <1s: E05/c60s p95=1,282113s, c120s=3,415389s; E08 thậm chí tìm vùng sau merge **40,362s** trên audio120s và fallback. Vì vậy **đề xuất chuẩn bị VAD trong lúc thu**, detector mutable riêng cho mỗi phiên, feed đúng thứ tự/cùng mẫu khách; warm từ trước, reset mỗi phiên. Dùng lại cấu hình/merge từ `audio/vad.py`, không chia sẻ detector state giữa hai khách. Việc chuyển VAD sang incremental là phần tích hợp mới, chưa có số đo CPU/parity; nếu chưa làm xong hoặc chưa qua test thì phiên dài dùng a, không quét toàn file trên đường final rồi chờ vượt1s.

Khi Stop: hoàn tất VAD, pad/merge/clip theo số mẫu thật. Chưa sẵn span, hết giờ, không có lời nói hoặc bất kỳ vùng sau merge >30s → a ngay. Với span hợp lệ, tính **tổng** dự toán `E_c = 0,05 + Σ E_d(độ_dài_vùng)`; 0,05s là dự trữ flush/merge VAD đề xuất, không là số đo. Chỉ nhận cùng K=1 nếu `elapsed_Stop + E_c <0,900s`. Kiểm tra lại ngân sách trước từng vùng; không đủ để làm toàn bộ thì fallback cả câu, không nối nửa offline/nửa streaming. Chỉ chọn c khi có kết quả toàn bộ kịp hạn, không gửi transcript thứ hai để sửa final muộn.

Thiết kế này cho audio dài nhưng ít lời nói cơ hội dùng offline, không hứa offline cho mọi phiên30–120s. Độ chính xác c trên clip S1/S2 E05 không chứng minh chính sách incremental/deadline mới; phải kiểm parity vùng/text và tỷ lệ fallback ở mục6.

### 2.4. Hậu xử lý, frontend và các phần giữ nguyên

Router hiện chờ `finalize_segments` rồi mới gửi final; hàm này có catalog I/O và QWEN (`config.env` đang `ASR_QWEN_ENABLED=auto`, timeout request3s). Không cộng ngầm chúng vào số đo E08. Đề xuất thêm tùy chọn **theo lời gọi** để đường micro bỏ QWEN và nhận `products_snapshot` đã lấy trước ready; mặc định đường file/upload giữ nguyên. Snapshot chỉ đọc được giữ suốt phiên, không gọi refresh catalog trên đường Stop khi TTL hết; nếu không lấy được trước ready thì đường final dùng streaming raw có notice. Đây không phải thay catalog nghiệp vụ thành snapshot cũ: bước tư vấn sau ASR vẫn cần nguồn nghiệp vụ của nó. Không bật/tắt biến môi trường toàn process theo từng phiên vì sẽ gây race. Giữ raw_text riêng, chỉ chuẩn hóa text khi hậu xử lý hoàn thành trong ngân sách; metadata callback chưa chắc chắn vẫn unconfirmed.

Nếu hậu xử lý lỗi/quá hạn: gửi a raw có `text_stage=raw`, `fallback_reason=postprocess_unavailable/timeout`, thay vì block final. UI hiển thị thông báo ngắn, không coi đây là kết quả đã sửa entity. Hậu xử lý muộn không được tự gửi thêm final; chỉ tối đa một việc hậu xử lý/phiên, quota của việc còn chạy giữ đến cleanup để không tạo việc nền không giới hạn. Nếu việc tách/bounded hậu xử lý không được duyệt thì **chưa thể cam kết final hiển thị <1s**, kể cả khi raw ASR đạt.

Giữ `ScriptProcessor`, EC/NS on, AGC không khai báo; giữ `StreamingResampler.finish()` gửi phần mẫu đang chờ trước Stop. **Không thu thêm audio sau click Stop**, không sleep150/250/400ms. E06a chỉ bớt một lỗi từ khi flush150 ở bảng100, không tăng NumAcc; trên90 hợp lệ flush0→150 cũng không tăng NumAcc, đủ lý do ưu tiên ngân sách hiện tại. E06c dùng các lần đọc khác nhau, hai take preset0 đã xác nhận hỏng; không đổi DSP theo WER tổng nhiễu. E06d chưa chứng minh lỗi đầu câu/ready; không thêm prebuffer/mở micro sớm trong lần tích hợp này. [E06a](E06a_flush.md), [E06c](E06c_dsp.md), [E06d](E06d_dau-cau.md), REVIEW-05 cập nhật.

Giữ resampler theo [E06e](E06e_resampler.md): streaming cả hai nhánh91/647 lỗi, WER14,064915% trên4 S1; không đòi bit-exact với ffmpeg. Không hotwords theo [E07](E07_ten-san-pham.md)/REVIEW-06: d vẫn4/12 SKU trên take tên hợp lệ ở mọi boost, WER10,554562% tăng lên10,822898–11,359571%. Nhận diện alias/SKU là nhiệm vụ riêng: ref text sáu câu cũng chỉ ra4/6 SKU. **AudioWorklet chưa quyết, chờ TASK-08**; E06b-lite không phát hiện mất callback trong110 take không chứng minh Worklet tốt/xấu hay không mất mẫu trước callback.

### 2.5. Giới hạn, lỗi và thông điệp

| Điều kiện | Hành vi đề xuất | Thông điệp cho người dùng |
|---|---|---|
| Đã có2 phiên | Không cấp stream thứ ba; error code `ASR_BUSY`, close1013 best-effort | “Hệ thống nhận giọng nói đang bận. Vui lòng thử lại sau ít giây.” |
| K bận, dự kiến trễ, timeout/lỗi/rỗng offline hoặc guard dài | Final a ngay; reason có cấu trúc, không gửi event error khiến mất final | “Đã dùng kết quả nhận dạng trực tiếp để trả lời kịp thời.” |
| Không có audio hợp lệ20s | Idle timeout, release session, close1000 sau thông báo | “Phiên nhận giọng nói đã dừng vì không nhận được âm thanh.” |
| Audio đạt120s hoặc wall đạt180s | Tự Stop/final a tại giới hạn; không tự chạy offline dài rồi chờ. Gói vượt giới hạn vẫn chặn1009 | “Đã đạt giới hạn phiên. Bạn có thể bắt đầu lượt nói mới.” |
| Gói rỗng/lẻ byte/NaN/Inf | Error `INVALID_AUDIO`, close1007 best-effort; không nạp offline | “Dữ liệu âm thanh không hợp lệ. Vui lòng bắt đầu lại.” |
| Gói >64.000byte | Chặn trước decode, close1009 như hiện có | “Gói âm thanh vượt giới hạn cho phép.” |
| Không có candidate/final ở watchdog hoặc mất kết nối | Không dùng partial như final; cleanup, báo lỗi một lần | “Kết nối nhận giọng nói chậm hoặc đã ngắt. Vui lòng thử lại.” |

20s idle/180s wall là lựa chọn vận hành từ E08, chưa là hành vi có sẵn. Reset idle chỉ khi nhận audio hữu hạn/hợp lệ; im lặng PCM vẫn là audio, không thay bằng endpointing/VAD silence timeout. Có watchdog độc lập cả khi native job đang chạy; không chỉ bọc `socket.receive()` rồi để thời gian decode làm mất giới hạn wall. Giới hạn audio dùng counter mẫu thật, buffer≤7.680.000byte/phiên (120×16000×4), không tính artificial tail/pad. Chủ động Stop ở120s/wall180s và close1007 cho mẫu lỗi là **hành vi mới cần test**, E08 hiện tại chỉ chứng minh gói vượt120s bị close1009 và mẫu lỗi close1011.

### 2.6. B1 và B2

**B1:** ở cả `pipeline.transcribe_file` và `pipeline.finalize_segments`, đổi aware timestamp sang `ZoneInfo("Asia/Ho_Chi_Minh")` rồi lấy `.date()`, giữ recorded_at gốc. Cùng instant `2026-10-15T18:00:00Z`/`2026-10-16T01:00:00+07:00` phải cùng call_date16/10 và “mai gọi lại”17/10; không đổi unconfirmed thành confirmed. Reject timestamp naive rõ ràng. Không chỉ sửa cách tạo timestamp trong router vì caller khác vẫn gửi UTC.

**B2:** helper send/close best-effort dùng cho final/candidate/error và cả nhánh CatalogUnavailableError; kiểm state rồi vẫn bắt RuntimeError/WebSocketDisconnect/lỗi transport vì có race. Log lỗi gốc; cleanup tại finally, không finish/offline khi biết client đã ngắt, không nuốt CancelledError. Job đã chạy giữ slot/reference đến khi xong, không gửi socket sau disconnect. [B1B2](B1B2_loi-da-biet.md) / REVIEW-07 có hai kiểm thử tái hiện lỗi, **chưa phải kiểm thử bản sửa**.

## 3. Danh sách thay đổi theo file — chỉ thực hiện sau duyệt H

Đây là danh sách dự kiến; hiện tất cả file sản phẩm vẫn nguyên trạng. Không sao chép nguyên runner thử nghiệm vào API.

| File / hàm, đoạn | Thay đổi cần làm | Mã thử nghiệm làm tham chiếu | Rủi ro cần kiểm |
|---|---|---|---|
| `SPEECH/streaming/recognizer.py`: `StreamingSession.__init__/accept/finish`, `load_recognizer` | Buffer PCM thật có chặn mẫu/byte; tail trực tiếp vào native stream, finish idempotent; expose raw a và audio snapshot; warm cache, giữ threads2 | `testing/common/stream_sim.py:run`; `testing/e08_load/run.py:finish,correctness` | Tail bị tính vào duration/buffer; finish hai lần; giữ tham chiếu audio sau disconnect; cache sai khi đổi config |
| **Mới** `SPEECH/streaming/finalizer.py` | Cache offline recognizer int8, d/c, slot K1 try-acquire không queue; ước lượng, deadline, giữ slot tới khi native xong; thu late exception, không publish muộn | `testing/common/offline_ref.py:load,run`; `testing/common/offline_vad.py:run`; `testing/e05_two_pass/run.py:execute`; `testing/e08_load/run.py:load_wave` | E08 chỉ kiểm shared recognizer, **chưa kiểm admission/deadline**; không dùng timeout coroutine làm chứng cứ native đã dừng |
| `SPEECH/audio/vad.py`: cấu hình/collect/merge trong `split_with_silero`; helper incremental mới | Dùng chung định nghĩa config/merge, detector state riêng mỗi session; chuẩn bị span lúc thu, flush ở Stop, guard sau merge | `testing/common/offline_vad.py:run`; `testing/e08_load/run.py:robustness` phần guard vùng | Vùng40,362s sau merge; pad chồng; parity batch/incremental; CPU thêm trong lúc partial; không sửa mặc định upload |
| `apps/api/src/vectoriis/api/routers/transcriptions.py`: `stream_transcription` | Quota N2/process, warm/readiness, idle/wall/audio guards; t0 Stop; candidate a → try admission → chọn d/c/a; metadata mode/reason/stage; safe send/close/finally; không đợi hậu xử lý quá hạn | `testing/e08_load/run.py:router_case,robustness,defects`; `testing/e07_names/postprocess.py:main` để đối chiếu kiểu segment khách | Semaphore per-worker không phải toàn server; double final; auth/origin không bị bỏ qua; background native còn giữ audio |
| `SPEECH/pipeline.py`: `transcribe_file`, `finalize_segments` | B1 ở hai điểm lấy ngày; helper dùng chung tránh lệch; tùy chọn QWEN và products_snapshot theo lời gọi mặc định tương thích, mic bỏ QWEN và giữ snapshot trước ready; giữ raw_text/confirmed status | `testing/e08_load/test_known_bugs.py:test_b1_utc_date_and_tomorrow`; `testing/e07_names/postprocess.py` | Thay đổi text ngoài scope/file upload, catalog cold/TTL/network, naive date; không sửa alias hoặc scorer |
| `apps/web/src/features/conversations/hooks/use-streaming-asr.ts`: `stop`, `socket.onmessage/onclose`, `cancel` | Giữ finish resampler gửi trước Stop; cache event streaming_final; watchdog950ms theo click; chỉ gọi onFinal một lần/request; ignore late result, cleanup timer/candidate khi cancel/restart; thêm notice riêng với lỗi | `testing/web_lab/recorder.mjs` cho mốc thu; E08 raw timing và D; **chưa có test watchdog mới** | Một câu bị gửi chat hai lần; candidate cũ dùng cho request mới; đóng socket trước khi nhận a; không dùng onError để bỏ final fallback |
| `apps/web/src/features/conversations/customer/components/conversation-pane.tsx`: chỗ gọi `useStreamingAsr` | Hiển thị notice qua `onNotify`/callback notice riêng, không đổi luồng chỉ thu khách; giữ cancel khi kết thúc cuộc | Chỗ gọi thực tế `useStreamingAsr({onFinal:onStreamFinal,onError:onNotify})` | Notice làm gửi chat lại/cancel final; không mở thêm luồng nhân viên |
| `apps/web/src/lib/audio/resample16k.ts` | **Giữ nguyên** thuật toán, output và finish | `testing/e06e_resampler/run.py`, `resample.mjs`; `apps/web/tests/resample16k.test.mjs` | Không đổi resampler nhân dịp sửa Stop; test lỗi một từ không chứng minh thuật toán mới tốt hơn |
| `config.env` | Thêm cấu hình mục4, giữ model dirs/beam hiện có; không sửa global file recovery/diarization/upload; không đưa secret vào log | `testing/outputs/E05/20261201-224132/environment.json`; E08 environment | Đặt nhầm `ASR_DECODE_PADDING_SECONDS=0.2` toàn hệ thống sẽ đổi upload; d có padding riêng |
| **Mới** `apps/api/tests/unit/test_asr_streaming_final.py`, `test_asr_streaming_limits.py`, `test_asr_callback_timezone.py`; frontend tests theo test runner hiện có | Đảo assertion B1/B2 sang hành vi đã sửa, test timer/slot/late result và guards; tái dùng fixture bất biến | `testing/e08_load/test_known_bugs.py`, `common/test_metrics.py`, E08 A/C | Test chỉ mock mà bỏ native gate; chỉnh GT để pass; thiếu cancellation/disconnect race |

`PLAN.md` mục7 là danh sách khả năng, không phải lệnh áp dụng mọi ý: bỏ browser flush trì hoãn, prebuffer đầu câu, đổi DSP và chuyển Worklet trong lần này vì không được dữ liệu/người dùng chốt. Không mở rộng sang BTC diarization, speaker nhân viên, entity alias, hoặc E09.

## 4. Cấu hình đề xuất

Tất cả biến **mới** dưới đây chưa có trong sản phẩm, chưa được ghi vào `config.env` ở TASK-09. Các giá trị là đề xuất cần duyệt, không phải thông số đã benchmark. Khi triển khai phải validate quan hệ deadline, giá trị hữu hạn và giới hạn tài nguyên lúc khởi động.

| Biến | Mặc định đề xuất | Ý nghĩa |
|---|---|---|
| `ASR_FINAL_OFFLINE` | `1` sau khi qua kiểm tra tích hợp; `0` khi cần lui | `0`: luôn final a, bỏ decode d/c và buffer/VAD không cần thiết; vẫn giữ tail và B1/B2 |
| `ASR_STREAM_TAIL_PAD_S` | `1.0` | Zero cho streaming finish; validate0–1,5s; không cộng vào duration |
| `ASR_STREAM_MAX_SESSIONS` | `2` | Quota toàn server, với một process ASR |
| `ASR_FINAL_MAX_CONCURRENCY` | `1` | Job native offline tối đa; bản đầu chỉ chấp nhận1, không tăng theo số người gọi |
| `ASR_FINAL_SHORT_MAX_S` | `30` | Chuyển d sang nhánh c; không phải miễn guard ngân sách |
| `ASR_FINAL_PADDING_S` | `0.2` | Chỉ d, mỗi đầu; không đổi `ASR_DECODE_PADDING_SECONDS=0.16` của đường file |
| `ASR_FINAL_OFFLINE_THREADS` | `4` | Theo model offline E05/E08; streaming vẫn2 |
| `ASR_FINAL_RAW_DEADLINE_MS` | `900` | Tính từ server nhận Stop, gồm finish streaming và offline; không reset mỗi vùng VAD |
| `ASR_FINAL_SEND_DEADLINE_MS` | `950` | Hạn hậu xử lý/gửi kết quả; nhỏ hơn1.000ms, đi kèm watchdog client |
| `ASR_STREAM_IDLE_TIMEOUT_S` | `20` | Không nhận PCM hợp lệ; không phải VAD endpointing |
| `ASR_STREAM_MAX_AUDIO_S` | `120` | Giới hạn mẫu thật và byte tương ứng |
| `ASR_STREAM_MAX_WALL_S` | `180` | Tính từ ready đến kết thúc, kể cả client gửi rất chậm |

Không tạo cấu hình mới cho mọi hằng số: queue offline=0, seed0,04+0,026L, M1/1,25, window thống kê20 mẫu, reserve VAD0,05s và watchdog client950ms là chính sách được version/test cùng nhau. Client nhận deadline950ms từ handshake hoặc dùng hằng số tương ứng có test đồng bộ; không tự lấy env backend bằng `NEXT_PUBLIC_*`. `ASR_DECODING_METHOD=modified_beam_search`, `ASR_MAX_ACTIVE_PATHS=4`, `ASR_MODEL_DIR`, `ASR_STREAM_MODEL_DIR`, `ASR_VAD_MODEL_PATH` hiện có được giữ; không sửa file recovery/diarization hoặc QWEN toàn cục cho upload. Mic bỏ QWEN bằng tham số theo lời gọi.

Không tự đổi `compose.yaml`, số worker hoặc RAM ở giai đoạn đề xuất. Khi duyệt triển khai phải xác nhận một process ASR để quota có hiệu lực; nếu không đáp ứng được thì giữ offline tắt đến khi có admission toàn server.

## 5. RAM, CPU và phạm vi kỳ vọng

| Phép đo cũ, cấu hình / mẫu | RSS hoặc CPU quan sát | Cách dùng cho thiết kế |
|---|---|---|
| E08 N1/K1/audio30s, 3 wave, online+offline | RSS sampled604,742 / 604,422 / 605,164MiB; CPU mean khoảng234–244% (100%=một core) | Cận tham khảo ASR riêng, không phải backend đầy đủ; [L1] |
| E08 N2/K1/audio30s, 1 wave, hai job xếp nối nhau | RSS sampled738,527MiB; CPU mean258,105%; 1/2 final>1s | Không phải phép đo chính sách không queue; dùng làm mốc dự trữ, không dự báo chính xác RAM N2/K1 mới; [L1] |
| E08 N8/K4/audio30s, 1 wave | RSS sampled1.520,781MiB, final p95=5,374994s | Không tăng K để tìm cách đạt1s; [L1] |
| E08 streaming120s, 1 phiên, PCM đã nạp sẵn | RSS288,855→288,879MiB; 50 disconnect riêng RSS+0,188MiB, 0 wrapper sống | Chưa thấy tăng RAM theo thời lượng ở online state; không chứng minh leak native dài hạn/buffer hai lượt; [L2] |
| E05/c120s, 3 trial trong worker riêng | Peak RSS lớn nhất884,512MiB; p95=3,415389s | C có thể giảm RAM nhưng không đáp ứng thời gian cho mọi audio dài; [M1] |
| E05/b120s, 3 trial hoàn tất và các lần OOM giữ log | Peak RSS4.573,512MiB (~4,47GiB), OOM ở trần4GiB và khi chạy lặp5GiB | Cấm whole-buffer offline cho phiên dài; không lấy file weights làm ước lượng RAM decode; [M1] |

CPU là process time / wall của cả wave phát thực; native pool có thể spin, không suy CPU mỗi phiên bằng phép nhân threads. Peak cửa sổ50ms trong E08 có thể khoảng1.200% và hơi vượt do sai lệch đo ngắn; giữ số liệu thô trong JSON, không diễn giải đó là máy có hơn12 CPU. RSS sampled và ru_maxrss là hai cách đo khác nhau; không cộng chúng hoặc coi chúng là RAM weights.

**Dự trữ đề xuất, chưa đo:** khoảng **1,0–1,25GiB cho phần ASR** (model/cache/arena + tối đa2 buffer + VAD và việc quá hạn còn chạy), dùng1,5GiB làm ngưỡng cảnh báo ASR trong phép kiểm thử riêng. Hai buffer120s float32 là **15.360.000byte ≈14,65MiB**, chưa gồm object chunks, snapshot/padding và native copies. Với full backend, phải cộng RAM BGE-M3/RAG/DB/các dịch vụ khác và dự phòng thực đo; **không gọi1,25GiB là giới hạn đủ cho cả API**. Admission K1 và trần vùng30s hạn chế đồng thời, không phải bảo đảm arena không giữ RAM qua nhiều phiên.

E08 dùng cgroup4GiB/no-swap, không quota CPU; đó là **trần container thí nghiệm**, không phải cấu hình Compose hiện tại. `compose.yaml` không đặt `mem_limit/cpus/resources limits`; Docker Desktop khi đo có6.092.890.112byte (~5,67GiB) cho toàn VM và còn bốn service nền. REVIEW-03 đã cảnh báo nhu cầu Docker tối thiểu8GB khi nạp thêm backend; RAM khả dụng hiện tại không chứng minh đủ. Chỉ quyết định sizing/limit sau khi chạy cả backend ở mục6; không tự nâng RAM hoặc đặt trần4GiB cho API chỉ dựa trên thí nghiệm.

## 6. Kế hoạch kiểm tra sau tích hợp — các tiêu chí chưa chạy

Chỉ thực hiện khi người dùng duyệt H và giao tích hợp I. Giữ nguyên GT, scorer, audio/metadata/ref, danh sách chọn và10 ID loại; lưu commit/model/config/hash, mode được chọn và lý do fallback cho từng clip. Không điều chỉnh guard/threshold sau khi nhìn điểm để làm báo cáo đẹp hơn.

### 6.1. Đúng text và chất lượng

| Kiểm tra | Tiêu chí đạt bằng số |
|---|---|
| E01 parity ở chế độ cũ `tail=0, offline=0` | 3/3 clip parity gốc và toàn bộ4 S1+28 S2 khớp text baseline E01; không sửa `reference_eval.py` |
| Final a, dùng cùng PCM nguồn | 32/32 S1/S2 text khớp E05/a. S2 WER13,709677%, TailDel0/28, TailIns0; S1 WER14,064915%, TailDel0/4 |
| Final d kiểm chất lượng độc lập với admission | 32/32 S1/S2 text khớp E05/d; S2 WER9,516129%, NumAcc85,185185%, TailDel0/28. Dùng recognizer/finalizer trực tiếp để đo mode d, không lách quota/deadline của router phục vụ người dùng |
| S3 cùng view S3, tập90 hợp lệ | Mỗi mode a/d phải khớp text cache E06 tương ứng90/90; WER17,262970/10,554562%, NumAcc77,419355/91,935484%. Nhóm fast26: d NumAcc17/18, a13/18; không dùng bảng100 làm bảng chính |
| S3 flush0, sát luồng sản phẩm | a/d cùng PCM phải khớp90/90 text E06/flush0; WER16,636852/11,538462%, TailDel0/90 và1/90; NumAcc83,870968/88,709677%. Không đòi d TailDel0 nếu nguồn cũ cũng có1 |
| VAD incremental so batch | Cùng input/config/pad/merge: số vùng bằng100%, biên lệch≤1 mẫu16k, text c bằng100% khi chạy đầy đủ không deadline. Case120s có vùng40,362s phải guard và **0 lần gọi decode vùng>30s** |
| Chính sách d/c/a thực qua router | Chấm riêng theo mode thực được chọn; fallback a phải khớp a100%, d/c khớp reference cùng mode100%. Báo WER/NumAcc/TailDel và tỷ lệ fallback của chính sách trộn; **không yêu cầu nó luôn bằng mode d** |

Cùng waveform/model/threads/container phải ưu tiên exact text; không chấp nhận WER bằng nhau để che thay đổi nội dung. Nếu đổi nền tảng gây khác số học, báo từng ID và cần review lại; mức sai khác WER tối đa0,5 **điểm phần trăm** của PLAN chỉ là trần review, không tự coi sai khác dưới trần là đạt. Không áp tiêu chí text raw lên `text` đã hậu xử lý; lưu raw_text riêng để đối chiếu. Với resampler giữ nguyên chạy test hiện có; không đòi bit-exact với ffmpeg.

### 6.2. Admission, timing và tài nguyên với đủ backend

| Kịch bản mới cần chạy | Tiêu chí đạt đề xuất |
|---|---|
| N1 và N2, audio5/15/30s, Stop cùng lúc; tối thiểu30 wave mỗi cell trên backend+catalog+BGE-M3/RAG thật | **Mọi final hiển thị <1.000ms** tính từ click Stop trong môi trường kiểm thử đã ghi; không chỉ p95<1s. Server gửi final<950ms; event/cached fallback dùng một lần. Báo cả p50/p95/max, số mẫu và fallback rate; vi phạm một lần là chưa đạt mục tiêu |
| Không queue offline | Native offline active peak≤1, queue length=0; với hai Stop cùng lúc tối đa một job được nhận, còn lại a ngay. Với guard dự kiến trễ có thể cả hai a; không đợi job trước hoặc thử nhận lại slot sau chờ |
| Dự toán lỗi, job native kéo dài2s bằng double và kiểm trường hợp thật có độ trễ | Chốt a trước watchdog; slot vẫn bận trong toàn2s; không có final thứ hai/onFinal thứ hai, không job thứ hai lọt K; exception late được thu100% |
| Phiên thứ ba / kết nối lại liên tục | Active streaming≤2; phiên3 bị từ chối100% mà không cấp native stream mới; quota không âm và trở về0 khi cleanup hết. Kiểm đúng cả cold start đồng thời, tránh nạp trùng model |
| Partial khi N2 và khi một job offline muộn còn chạy | Từ enqueue→partial có đổi text p95≤85ms trong cùng môi trường; đây là mục tiêu đề xuất dựa E08 N2=53,6ms, không phải số đã đo với full backend. Đo thêm browser nhận; T_first báo riêng, không ép nó≤85ms |
| Phiên dài sparse-speech và continuous120s, tối thiểu3 lượt mỗi dạng | Không có whole-buffer offline>30s; mọi vùng sau merge≤30s mới được decode; long vượt ngân sách trả a dưới1s. Báo riêng tỷ lệ c thành công và fallback; không bắt sparse case tạo ra lời nếu không có GT |
| RSS/CPU | ASR riêng N≤2/K1 peak RSS≤1,25GiB là **mục tiêu sizing mới**; nếu vượt phải giải thích/đo lại, không tăng trần âm thầm. Full backend không OOM/swap thrash; báo riêng baseline và phần tăng, sizing Docker phải còn≥20% headroom thực đo. CPU không lấy 100% một core làm trần, mục tiêu là giữ latency; ghi mean/peak/queue dưới tải thật |

Mục tiêu timing trên là gate triển khai cần kiểm, không bảo đảm packet trễ bất kỳ hoặc tab bị treo. Client watchdog không biến offline timeout thành hủy thread. Nếu cached streaming candidate cũng không kịp thì ca đó **fail gate**, không tính thông báo lỗi là final nhận dạng đạt yêu cầu. Nếu chỉ full backend làm vượt, giữ `ASR_FINAL_OFFLINE=0`/giảm tải và chưa tuyên bố đạt1s; không nới yêu cầu người dùng thành1s raw hoặc1s p95.

### 6.3. Độ bền, B1/B2 và UI

- **Disconnect:** lặp50 như E08 (1s audio, 5 warmup) và thêm50 lần ở giữa final/timeout; lỗi gửi socket thoát handler=0, Python session còn sống sau GC=0, slot trở về0 khi native xong. Mục tiêu RSS sau warmup tăng≤5MiB sau50 lượt như cũ; thêm thử200 phiên để xem plateau, không tuyên bố “không leak” chỉ bằng một số chênh nhỏ.
- **Arrival/malformed:** 5s audio trong0,1s và mỗi gói cách1s cho text a giống baseline100%; NaN/Inf/rỗng/lẻ byte đều bị chặn100%, không decode offline, mã lỗi/close theo mục2.5; >64.000byte và mẫu>120s chặn1009. Không sập process và không âm quota.
- **Timeout/boundary:** idle20s và wall180s kiểm với fake clock (sai số mục tiêu≤100ms) và smoke thực; test mẫu đúng120s/byte cap, artificial tail không làm tăng `duration_ms` dù1 mẫu. Kiểm im lặng PCM vẫn reset idle, ping không reset.
- **B1 đã sửa:** UTC18h15/10 và VN01h16/10 đều call_date16/10, callback17/10, unconfirmed; kiểm thêm VN23:59/00:00, timezone offset và naive timestamp cho cả hai entry point. **0 ngày lệch** trong tất cả test.
- **B2 đã sửa:** socket đã đóng, đóng giữa state check và send, lỗi catalog, generic error, disconnect/cancel đều **0 exception gửi/close phụ thoát handler**; giữ lỗi gốc trong log; không nuốt cancellation. Không chỉ giữ assertion “có RuntimeError” của test minh họa E08.
- **UI:** mỗi request `onFinal`≤1, không tự gửi candidate vào chat; request hủy=0 callback muộn; reset timer/candidate100% khi restart. Test lúc đang offline, lúc nhận final và watchdog cùng tick, lúc socket close/parse error, và thông báo fallback không làm mất transcript. Giữ release mic/AudioContext khi kết thúc.
- Chạy toàn bộ API `pytest` và frontend `npm test`, `npm run typecheck` theo môi trường repo; tất cả phải pass. `apps/web/package.json` đã có các script này. Lưu browser timestamp/screenshot trạng thái ghi→finishing→final và kiểm micro thật, không coi unit/mock pass là bằng chứng hiển thị <1s.

## 7. Hạn chế, rủi ro và cách lui

S2 chỉ28 clip provisional, ranh giới chưa nghe; S3 một người/micro laptop, quiet/fan trộn đợt, DSP là các lần đọc khác nhau. 90 take còn lại không phải bộ đa người đã xác nhận từng lời. S4 riêng và bộ152 cuộc chưa có; không quảng bá kết quả là full-dataset BTC hoặc mọi giọng nói nhanh. Mười take đã loại do người dùng xác nhận, không sửa ref để “sửa lỗi ASR”.

AudioWorklet **chưa quyết, chờ TASK-08**. Giữ ScriptProcessor trong bản này không có nghĩa khẳng định không mất mẫu ở tầng trước callback; E06b-lite chỉ có110 metadata tuyến script. Alias/SKU sau ASR là việc riêng: REVIEW-06 nêu d4/12 S3 so4/4 S1, ref text4/6; không tích hợp hotwords hoặc mở rộng alias trong gói này. Không E09/endpointing, không thay schema speaker thành có luồng nhân viên.

N1/K1 E08 không đo một job offline song song với một cuộc khách khác tiếp tục nói, không đo toàn stack/mạng, không đo callback ngày trong đường timeout, không kiểm leak hàng giờ; seed/M/deadline/VAD incremental/QWEN-bypass mới chưa được benchmark. Cần báo tỷ lệ fallback để phát hiện chính sách quá bảo thủ: trả nhanh bằng a có thể đúng yêu cầu thời gian nhưng không mang mức cải thiện d của bảng đầu.

**Cách lui:** đặt `ASR_FINAL_OFFLINE=0`, restart/reload cấu hình theo cơ chế triển khai đã duyệt. Kết quả quay về **a (streaming + tail1s)**, không quay về current tail0; giữ B1/B2, quota/timeout và DSP/resampler. Không xóa model/outputs hoặc sửa GT để lui. Job đã chạy vẫn chiếm K và được cleanup, không nhả slot vì cờ tắt. Cờ tắt không tự giải phóng ONNX arena đã nạp; muốn trả RAM cần restart process có kiểm soát sau khi drain, không giả định RSS sẽ giảm ngay.

Log ở cấp request: model/commit, mode chọn, reason fallback, L/voiced duration, elapsed tại admission, ước lượng so thực tế, streaming/offline/postprocess/send latency, client Stop→final, quota và job muộn; metric RSS/CPU/GC. Không log PCM/SĐT/nội dung khách mặc định; raw evidence chỉ dùng fixture hoặc khi có quy trình lưu dữ liệu phù hợp. Cảnh báo khi final client≥1s, native active>1, double final>0, OOM/uncaught closed-socket>0 hoặc RSS ASR>1,5GiB; bất kỳ vi phạm tính đúng hoặc ngày callback sai là lý do tắt offline/khóa rollout và review. B1/B2 sai không được che bằng cờ offline vì chúng cũng ảnh hưởng đường streaming.

## 8. Các câu hỏi duyệt H

Các yêu cầu người dùng đã chốt (<1s, 1–2 cuộc chỉ giọng khách, không đợi offline trễ, Worklet chờ TASK-08) **không hỏi lại**. Dưới đây là lựa chọn triển khai còn cần duyệt; trả lời theo số trong một lần sau khi đọc tài liệu.

1. **Duyệt tối đa2 phiên streaming / một process ASR, K=1 và queue=0?** Đề xuất **duyệt**, kèm việc phiên3 bị báo bận; không tăng worker/replica để vô tình nhân quota.
2. **Duyệt guard dự toán/deadline mục2.2 và chấp nhận hai phiên30s cùng Stop có thể đều dùng a?** Đề xuất **duyệt để giữ <1s**, kiểm lại seed/M bằng phép đo full backend; không cam kết một trong hai luôn được d.
3. **Duyệt candidate streaming + watchdog950ms và hậu xử lý micro không QWEN, trả a raw khi hậu xử lý không kịp?** Đề xuất **duyệt**, giữ raw/text_stage/reason và chỉ một onFinal; đường upload/file giữ mặc định. Nếu muốn luôn chờ text đã hậu xử lý thì cần xem lại tính khả thi ngân sách, chưa được tuyên bố đạt.
4. **Duyệt chuẩn bị VAD riêng từng phiên trong lúc thu để nhánh >30s có cơ hội dùng c?** Đề xuất **duyệt có gate parity/CPU/deadline ở mục6**; khi chưa qua gate thì long dùng a, không chờ c4s hoặc chạy toàn buffer dài.
5. **Duyệt idle20s, audio120s, wall180s, thông điệp/mã lỗi và tự final a ở giới hạn?** Đề xuất **duyệt**, kiểm hành vi UI và boundary như mục6; đây là guard mới ngoài counter120s hiện có.
6. **Duyệt danh sách file và kế hoạch kiểm tra để giao bước tích hợp I sau review tài liệu?** Đề xuất **duyệt phạm vi nêu trên**; giữ Worklet chờ TASK-08 và alias/SKU ngoài gói. RAM/Docker toàn stack chỉ chốt sau đo thật, không tự đổi Compose trong TASK-09.

Không có câu trả lời nào được suy ra từ việc đã giao TASK-09. G hoàn tất không phải duyệt H hoặc lệnh tích hợp I.

## 9. Nguồn số liệu và việc đã làm trong TASK-09

Các đường dẫn dưới đây trỏ đến artifact cũ, không phải lượt chạy mới. `[Q1]`, `[Q2]`, `[L1]`, `[L2]`, `[M1]` trong tài liệu là mã nguồn bằng chứng tại bảng này. Giá trị phần trăm làm tròn6 chữ số sau dấu phẩy; thời gian giữ6 chữ số hoặc số chính xác theo report, không làm tròn để qua gate. Guard chính sách/tiêu chí tương lai đã ghi riêng là **đề xuất**, không cần giả nguồn đo cho chúng.

| Mã | Báo cáo / review | JSON/nguồn cụ thể, cách tra |
|---|---|---|
| Q1 | [E01](E01_baseline.md), [E02 gồm bổ sung TASK-03](E02_tail_padding.md), [E05](E05_two_pass.md); REVIEW-01/02/03 | `LAB/outputs/E01/short-20261201-151805/`; [E02 tail0/S2 metrics](../testing/outputs/E02/20261201-222628/tail0/S2/metrics.json); [E05 a/S2](../testing/outputs/E05/20261201-224132/a/S2/metrics.json), [d/S2](../testing/outputs/E05/20261201-224132/d/S2/metrics.json). 85/620 lỗi a,59/620 d; manifest S2 có27 span số |
| Q2 | [S3_baseline](S3_baseline.md), [E06a](E06a_flush.md); REVIEW-05 cập nhật/06 | [analysis_tables.json](../testing/outputs/E06/20261202-095555/analysis_tables.json): keys `overall/100 take/S3/{current,a,d}/without_suspects`, `baseline/{normal,fast}/S3/{mode}/without_suspects`, `flush/all/flush0/{mode}/without_suspects`. `per_clip` cộng word_errors/words; số span từ [manifest S3](../testing/outputs/E06/20261202-095555/manifests/S3.json). [10 ID loại đã xác nhận](S3_user_confirmed_invalid.json). Không tái chấm/đổi nhãn |
| L1 | [E08](E08_tai-do-ben.md), REVIEW-07 | [checks](../testing/outputs/E08/20261202-task07/checks.json), [A](../testing/outputs/E08/20261202-task07/A.json), [B_summary](../testing/outputs/E08/20261202-task07/B_summary.json). Raw `B_N1_s30_K1_r{1,2,3}.json`, `B_N2_s30_K{1,2,4}_r1.json`, `B_N8_s30_K4_r1.json` cùng output. Fields `offline_final_s`, `streaming_final_s`, `rows[].offline_service_s`, `resources`. Bắt đầu Stop là mốc dự kiến, JSON có actual-stop proxy; không phải client click |
| L2 | E08, [B1B2](B1B2_loi-da-biet.md); REVIEW-07 | [C_disconnect_malformed](../testing/outputs/E08/20261202-task07/C_disconnect_malformed.json), [C_arrival](../testing/outputs/E08/20261202-task07/C_arrival.json), [C_long](../testing/outputs/E08/20261202-task07/C_long.json), [D_B1B2](../testing/outputs/E08/20261202-task07/D_B1B2.json), `unittest.log`. C_long:19 vùng, `[57.912,98.274]` dài40,362s, fallback=True |
| M1 | E05 / REVIEW-03, E08 / REVIEW-07 | `LAB/outputs/E05/20261201-224132/timing_summary.json`, `extra_d_timing.json`, `memory_120s.json`, `isolated/{b,c}-120.json` và log OOM; E08 `environment.json`, `docker_info.txt`, `container_limits.txt`, `docker_stats_start.txt`. Không cộng RSS các tiến trình thử độc lập làm RSS server |
| Các quyết định giữ nguyên | [E03](E03_decoding.md), [E04](E04_chunk.md), [E06c](E06c_dsp.md), [E06d](E06d_dau-cau.md), [E06e](E06e_resampler.md), [E07](E07_ten-san-pham.md), [E06b-lite](E06b_rot-khung.md) | Outputs E03/20261201-222822, E04/20261201-223201, E06/20261202-095555, E06e/20261201-230848, E07/20261202-103712, E06b/20261202-103722; review tương ứng02/04/05/06. REVIEW-04 chỉ đọc E06e, không tự chạy lại inference — không nâng mức chứng cứ |

Đã đọc code sản phẩm liên quan, cấu hình ASR có chọn lọc (không đưa secret vào báo cáo), các review và report; đối chiếu số đếm/JSON bằng đọc file có sẵn. Không chạy model/Docker load mới, không thu/sinh audio, không sửa code sản phẩm/scorer/metadata/ref, không commit. Chỉ tạo **báo cáo này** và cập nhật **STATUS.md**. Bước tiếp theo là review tài liệu và người dùng duyệt H; chưa tích hợp I.
