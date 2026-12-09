# Báo cáo hệ thống ASR — btc_diagnostics (D01–D04)

> **English summary.** Local Vietnamese ASR evaluated on four organizer-diagnostic samples (D01–D04). Pipeline: FFmpeg → Silero VAD + overlap detection → speaker embeddings (ERes2Net) → chunking → offline Zipformer-30M RNN-T (CPU, 4 threads, beam 4) → text normalization and entity extraction. Result: WER 9.6%, CER 4.6%, call-level entity accuracy 96.6%, turn-level 97.1%. These are sample-based numbers on team-generated TTS audio built from the public scenarios, not an independent validation. No fine-tuning and no LLM were used in the ASR path. The rest of this page is in Vietnamese.

## 1. Tóm tắt

Phạm vi cuối theo chủ dự án: **chỉ btc_diagnostics**. Kết quả audio_test/dev70 không được đưa vào báo cáo này. Job dev đang chạy đã dừng, output khác chỉ được giữ local. Không chạy test152; không sửa code sản phẩm/model/luật/ngưỡng hoặc tiêu chí c3561be. Không fine-tune hoặc dùng LLM/Qwen.

Mục tiêu M1: ASR local chuyển audio tiếng Việt thành chữ và entity, có output và cách chấm tái lập. Phân giọng hai người/gán vai là chức năng bổ sung của đường file, không thay cho đánh giá chất lượng chữ.

Cấu hình: Hynt Zipformer30M **offline** `hynt/Zipformer-30M-RNNT-6000h`, revision `ad6f873b5f5b6ed083821253a88d81afed2505c4`; CPU4 luồng, Silero+Reverb+ERes2Net, U1/U3 bật, beam4, padding tối đa0,16s, tiếp nối sau ASR0,6s, Qwen tắt. Không dùng Cabin r2. Ngày tham chiếu2026-10-15 do BTC định nghĩa.

Bản xuất BTC: **WER 9.6%, CER 4.6%, entity cuộc 96.6%, entity lượt 97.1%**. Các điểm giữ nguyên qua3 lượt. Đây là kết quả **dựa trên mẫu, không phải kiểm chứng độc lập**: audio TTS của team dựa trên kịch bản public BTC, không phải audio private BTC thu để xếp hạng.

Nguồn kết quả mới: [ASR_RESULTS.json](../ASR_RESULTS.json). Số chất lượng giữ nguyên độ chính xác scorer; không làm tròn lại. Timing/RTF hiển thị6 chữ số thập phân, CSV/JSON giữ float đầy đủ.

## 2. Pipeline

```mermaid
flowchart TD
  A["File audio"] --> B["FFmpeg: mono, 16 kHz"]
  B --> C["Silero VAD + Reverb: tiếng nói / chồng tiếng"]
  C --> D["U1: vùng VAD thích nghi + recovery có điều kiện"]
  D --> E["U3: kiểm tra giọng sơ bộ, chặn cầu recovery khác giọng"]
  E --> F["ERes2Net: embedding, 2 cụm giọng hoặc null"]
  F --> G["Giữ ranh giới, bảo vệ đoạn ngắn, tạo chunk ASR"]
  G --> H["Hynt Zipformer offline: beam 4, padding tối đa 0.16 s"]
  H --> I["Gán A/C rồi ghép tiếp nối tối đa 0.6 s"]
  I --> J["Chuẩn hóa bản hiển thị; giữ raw_text"]
  J --> K["Trích entity T1/T4, callback theo reference_date"]
  K --> L["Xuất BTC: raw + an toàn, entity có kiểu"]
  L --> M["hypotheses.json + raw/ + run_manifest.json"]
  M --> N["Chấm bằng reference_eval.py gốc sau inference"]
```

**FFmpeg:** đưa waveform về mono16kHz. Đây không phải khử nhiễu hoặc tách hai nguồn âm thanh riêng.

**Silero VAD + Reverb:** Silero tìm vùng tiếng nói; Reverb cung cấp bằng chứng speech/overlap và vùng recovery khi chính sách cho phép. Vùng được phục hồi không mặc nhiên là tiếng nói chắc chắn.

**U1:** phân tích xác suất Silero trên toàn cuộc, dùng ngưỡng thích nghi chỉ khi qua cổng đã khóa. Không qua cổng thì dùng cách cắt ban đầu; cổng thích nghi bật thì không dùng Reverb recovery. Không dùng nhãn GT/noisy để quyết định.

**U3:** kiểm tra cầu recovery bắc qua khoảng nghỉ Silero. Tạo bank giọng sơ bộ và so hai đầu cầu; chỉ chặn khi cả hai cụm rõ và khác nhau. Cùng giọng/null thì giữ U1. Diarizer cuối vẫn tính embedding/phân cụm trên vùng đã lọc; prepass không thay thế toàn bộ lượt tính cuối, nên có thêm chi phí.

**ERes2Net:** lấy đặc trưng giọng bằng cửa sổ chồng lấn, tạo hai cụm. Cửa sổ embedding là bằng chứng nội bộ, không tự trở thành lượt. Cụm0/1 chưa phải agent/khách; đoạn thiếu căn cứ có thể giữ speaker_id=null.

**Ranh giới/chunk:** bảo vệ phản hồi ngắn thật, kiểm tra speech extent khác decode interval, không coi tiếng chỉ trong padding là lượt mới. Gom vùng trước ASR vẫn ngưỡng0,5s; ngưỡng0,6s nằm sau ASR.

**Hynt offline:** đọc audio gốc từng đoạn, beam4, đệm tối đa160ms mỗi bên nhưng giới hạn bởi vùng lân cận. Mỗi đoạn tạo stream giải mã mới, không giữ ngữ cảnh giải mã từ đoạn trước. Luồng phân vùng/phân giọng đi trước ASR; không phải hai nhánh ASR toàn file và diarization độc lập rồi ghép timestamp.

**Gán vai/ghép lượt:** sau khi có chữ, dùng cụm và cue để gán A/C. Ghép tiếp nối phải thỏa cùng giọng và điều kiện bảo vệ; khoảng nghỉ<0,6s một mình chưa đủ. Không dùng LLM để đoán người nói.

**Chuẩn hóa + entity:** raw_text giữ bằng chứng; text hiển thị có chuẩn hóa số/tên. T1/T4 khôi phục cue entity có ngữ cảnh, không sửa raw_text/idx/vai. Callback lấy ngày BTC. Runner dùng snapshot catalog công khai40 sản phẩm, ghi hash, không gọi Supabase.

**Export BTC:** raw_text cộng hai họ sửa cách viết size/COD có ngữ cảnh; không đổi tên về catalog hoặc tạo chữ số. Entity giữ kiểu scalar, phone giữ0 đầu. Chỉ metadata ngày GT được đọc trước inference; nhãn chỉ đọc khi chấm sau toàn batch.

**Micro/giao diện:** micro dùng Hynt streaming qua OnlineRecognizer, nhận chunk và hậu xử lý khi kết thúc; U1/U3 không áp dụng. Upload là tiếng khách, không diarization hai người. Chưa thêm đệm đuôi streaming.

Nguồn code: [btc_run.py](../../apps/api/src/vectoriis/modules/speech/btc_run.py), [pipeline.py](../../apps/api/src/vectoriis/modules/speech/pipeline.py), [diarization.py](../../apps/api/src/vectoriis/modules/speech/audio/diarization.py), [file_recovery_policy.py](../../apps/api/src/vectoriis/modules/speech/audio/file_recovery_policy.py), [speech_turns.py](../../apps/api/src/vectoriis/modules/speech/audio/speech_turns.py), [zipformer_engine.py](../../apps/api/src/vectoriis/modules/speech/audio/zipformer_engine.py), [streaming/recognizer.py](../../apps/api/src/vectoriis/modules/speech/streaming/recognizer.py), [service.py](../../apps/api/src/vectoriis/modules/speech/service.py).

## 3. Dữ liệu, kiểm tra GT và cách chấm

Audio đo: `D:/Sudo/FinalProject/Data_gen_v07/SC2026/eval/asr_short_turn_experiments_20261126/btc_diagnostics/audio`,4 WAV D01–D04. Đây là mẫu TTS để thử pipeline, không phải benchmark giọng người thật độc lập.

GT gốc đúng yêu cầu: `BTC-cap-nhat-11-2026-v2/BTC-cap-nhat-11-2026-v2/asr/ground_truth.json`, SHA256 `067315c46742f0a6d14f5d6b810de5d62599757a5ca8955181cc95755be4eabd`,17.398byte,376CRLF. File chưa commit `BTC-cap-nhat-11-2026/asr/ground_truth.json` có SHA256 `626092f31329b2cfd80ae28cc0ed7d9e5b832aec07a9e07048c112cb08d04363`,17.022byte,376LF. **Mọi khác biệt chỉ là376CRLF→LF; thay đúng xuống dòng thì byte bằng nhau, JSON khác0 trường.** full_text/turns[].text/entities giống hệt. Diff so với bản cũ trong Git không phải diff so với GT gốc đúng hash. Không sửa/commit GT, chỉ chấm từ bản067315c4… [Bằng chứng số liệu](../ASR_RESULTS.json).

Scorer nguyên bản [reference_eval.py](../../apps/api/src/vectoriis/modules/speech/reference_eval.py), SHA256 `a99265d5a62d4da879b70cc899aac993f221042d4b3992b3394c708983247def`. WER so h.text với g.full_text sau lowercase, NFC, thay dấu câu bằng khoảng trắng và gộp khoảng trắng; tách từ bằng whitespace, giữ dấu tiếng Việt. CER còn bỏ khoảng trắng. Toàn tập=tổng lỗi/tổng đơn vị GT, không lấy mean WER bốn cuộc.

Entity cuộc so exact-match str sau ITN; GT list chấp nhận một trong các giá trị trong list. Entity lượt đối chiếu đúng idx nên lệch lượt có thể làm trượt dù thông tin vẫn nằm ở lượt khác. Scorer bỏ qua turn-entity khi hypothesis không có turns, vì vậy luôn kiểm tra coverage/exit code. F1 nội bộ lịch sử khác BTC entity accuracy, không dùng lẫn.

## 4. Kết quả

| Dạng chữ | WER % | CER % | Entity cuộc % | Entity lượt % | Cuộc |
|---|---:|---:|---:|---:|---:|
| Display text | 10.4 | 5.3 | 96.6 | 97.1 | 4 |
| Xuất BTC raw+an toàn | 9.6 | 4.6 | 96.6 | 97.1 | 4 |

### Theo từng hội thoại

| Cuộc | Dạng chữ | WER % | CER % | Entity cuộc % | Entity lượt % |
|---|---|---:|---:|---:|---:|
| D01 | display | 10.2 | 4.4 | 100.0 | 100.0 |
| D01 | BTC | 10.2 | 4.4 | 100.0 | 100.0 |
| D02 | display | 12.6 | 6.1 | 100.0 | 100.0 |
| D02 | BTC | 12.6 | 6.1 | 100.0 | 100.0 |
| D03 | display | 9.6 | 5.4 | 100.0 | 100.0 |
| D03 | BTC | 7.0 | 3.4 | 100.0 | 100.0 |
| D04 | display | 8.8 | 5.5 | 85.7 | 87.5 |
| D04 | BTC | 8.0 | 4.5 | 85.7 | 87.5 |

Chấm từng cuộc dùng nguyên GT gốc, hypotheses chỉ có một ID để scorer lấy đúng giao; không đổi nhãn. Kết quả display chấm sau khi kết thúc đo, không chạy scorer phụ song song ASR. [Bằng chứng số liệu](../ASR_RESULTS.json); file chấm/raw đầy đủ local ở `experiments/asr_R_20261128/outputs/analysis/btc_diagnostics/` và `outputs/btc_diagnostics/run*/`.

Tính ổn định: export text/entities/turns giống cả3 lượt **4/4**; display chữ/biên/vai/entity giống cả3 lượt **4/4**; điểm BTC giống cả3 lượt: **True**. Thời gian không dùng chọn output có điểm tốt hơn.

### Số lượt

| Cuộc | GT | Hyp | Khớp số lượng |
|---|---:|---:|---|
| D01 | 10 | 10 | True |
| D02 | 8 | 8 | True |
| D03 | 9 | 9 | True |
| D04 | 7 | 7 | True |

Khớp số lượt không chứng minh mọi vai/ranh giới đều đúng. diarization_turn_accuracy của scorer=null vì thư mục chấm không có sidecar tương ứng; không báo DER hoặc vai100%.

## 5. Thời gian chạy

Máy: 12th Gen Intel(R) Core(TM) i5-12450HX, 8 nhân/12 luồng logic; RAM12649881600byte; Microsoft Windows 11 Home Single Language 10.0.26300; GPU NVIDIA GeForce RTX 3050 6GB Laptop GPU (không dùng GPU). ASR CPU4luồng. [Bằng chứng số liệu](../ASR_RESULTS.json).

Ba lượt BTC tuần tự, mỗi lượt một process btc_run, Hynt nạp một lần/batch. Bỏ toàn lượt1; các bảng mean/median/max dùng lượt2/3, **n=2 mẫu/cuộc**. Không suy p95/CI từ2 mẫu. Cache OS có thể còn giữa các process; Reverb/ERes2Net vẫn khởi tạo ở file đầu mỗi batch, phase này được ghi riêng.

Đã yêu cầu đóng Chrome bình thường và thu nhỏ cửa sổ agent; không force kill ứng dụng người dùng. Quy tắc chờ CPU≤10% ban đầu do agent tự đặt, đã đổi thành≤30% trước bất kỳ inference do tải agent/OS còn lại. Không đổi c3561be. Toàn bộ ngoại tải được lưu trong CPU log local; bản công bố giữ giá trị trung bình và cờ nhiễu từng lượt. Mean external CPU>15% đánh dấu nhiễu, không loại hoặc thay mẫu theo thời gian/điểm. **Lượt2 có cờ nhiễu, vì vậy các thống kê thời gian dưới đây chỉ mang tính tham khảo, chưa phải bộ đo trên máy hoàn toàn rảnh.** [Bằng chứng số liệu](../ASR_RESULTS.json), [Bằng chứng số liệu](../ASR_RESULTS.json).

| Lượt | CPU nền trung bình % | Cờ nhiễu | Dùng thống kê |
|---|---:|---|---|
| 1 | 10.818092 | False | False |
| 2 | 15.073938 | True | True |
| 3 | 12.341131 | False | True |

### Nạp model chung và tổng batch

| Thành phần | mean s | median s | max s |
|---|---:|---:|---:|
| Hynt load một lần/batch | 1.317990 | 1.317990 | 1.356909 |
| Batch wall | 26.507847 | 26.507847 | 26.673127 |

Batch wall còn gồm xác minh hash/ghi output/chấm, không chỉ inference. Hynt load chung không cộng vào wall từng file. Model diarization load được giữ trong pha riêng của file đầu.

### Từng cuộc và RTF

RTF=wall xử lý file/độ dài audio; dùng duration do pipeline ghi. Wall có tiền xử lý, diarization, ASR, hậu xử lý và ghi/export file. RTF<1 là nhanh hơn thời lượng audio.

| Cuộc | Audio s | mean s | median s | max s | RTF mean | median | max |
|---|---:|---:|---:|---:|---:|---:|---:|
| D01 | 53.895000 | 9.564110 | 9.564110 | 9.810961 | 0.177458 | 0.177458 | 0.182038 |
| D02 | 41.098000 | 3.922259 | 3.922259 | 3.944483 | 0.095437 | 0.095437 | 0.095977 |
| D03 | 45.132000 | 6.403597 | 6.403597 | 6.466908 | 0.141886 | 0.141886 | 0.143289 |
| D04 | 32.911000 | 4.866824 | 4.866824 | 4.883774 | 0.147878 | 0.147878 | 0.148393 |

RTF gộp phần xử lý file=sum(mean wall)/sum(audio duration)=0.143073; không gồm Hynt load chung/scorer. [Bằng chứng số liệu](../ASR_RESULTS.json), [Bằng chứng số liệu](../ASR_RESULTS.json).

### Pha xử lý trung bình giây/cuộc (lượt2/3)

| Pha | Trung bình s/cuộc |
|---|---:|
| Tiền xử lý | 0.127663 |
| VAD + segmentation (timer sẵn có) | 1.669013 |
| Embedding + clustering lượt cuối | 1.536775 |
| ASR | 0.807575 |
| Hậu xử lý tổng | 0.078500 |
| Native diarization model load | 0.099150 |
| Lời gọi Hynt load no-op từng file | 0.000001 |
| Khác / chưa có timer riêng | 1.861943 |

Dùng processing_phases_seconds nguyên trạng: VAD+segmentation=vad+segmentation, embedding+clustering là timer lượt cuối. U3 prepass/candidate/refine chưa có timer riêng, nằm một phần ở mục khác; không tuyên bố đã tách đầy đủ mọi chi phí embedding U3. Không cộng các postprocess_* con vào postprocess tổng để tránh đếm hai lần. [Bằng chứng số liệu](../ASR_RESULTS.json).

## 6. Các cải tiến đã thử

Chỉ ghi số lịch sử BTC4 hoặc mô tả quyết định đã khóa. Các hàng thuộc những phiên bản/thí nghiệm khác nhau, không cộng dồn như một ablation mới. F1 nội bộ và WER/CER nội bộ lịch sử giữ đúng độ chính xác nguồn, khác số BTC scorer ở mục4.

| Hạng mục | Thay đổi và bằng chứng BTC4 | Quyết định |
|---|---|---|
| U1 | VAD thích nghi/recovery có điều kiện. P0-final BTC: F1 nội bộ E0 73.4177%→U1 77.5000%; WER nội bộ đều10.3555%. [Bằng chứng số liệu](../ASR_RESULTS.json) | Giữ lớp nền |
| U3 | Kiểm tra khác giọng ở hai đầu cầu recovery. P0-final BTC: F1 U1/U3 cùng77.5000%; CER nội bộ5.3500→5.3000%. [Bằng chứng số liệu](../ASR_RESULTS.json). Không chọn cấu hình theo BTC4. | Giữ trên U1 |
| Regex size | Sửa nhóm replacement1→2, thêm xây. BTC trong P0: WER nội bộ10.665→10.355%, CER5.650→5.300%, F1 78.481→77.500%. Không cải thiện mọi metric. [Bằng chứng số liệu](../ASR_RESULTS.json) | Giữ sửa lỗi thuần túy |
| T1 | Cue return_dase có ngữ cảnh; không có kích hoạt trên BTC4 trong báo cáo T4. Không quy cải thiện BTC cho rule này. [Bằng chứng số liệu](../ASR_RESULTS.json) | Giữ rule đã kiểm trên dev, gộp trực tiếp |
| T4 | Khôi phục order_id, return_days, exchange_fee. BTC4 cuộc86.2→96.6%, lượt88.6→97.1%; mỗi rule mới kích hoạt1lần. Chỉ dựa trên mẫu. [Bằng chứng số liệu](../ASR_RESULTS.json) | Giữ3 rule; in_stock bị loại vì kích hoạt sai trên dev, không chỉnh lại theo BTC |
| Ngưỡng0,6s | Chỉ thay tiếp nối sau ASR; không đổi đoạn decoder nghe. Chọn trên dev, không theo BTC. Các ngưỡng0,7/0,8 bị loại vì có gộp nhầm. [Bằng chứng số liệu](../ASR_RESULTS.json) | Giữ0,6; chưa bảo đảm mọi lượt |
| Export an toàn | raw+cách viết size/COD. BTC4 raw WER10.0/CER5.1→safe9.6/4.6%. [Bằng chứng số liệu](../ASR_RESULTS.json) | Giữ cho file nộp; lựa chọn trên mẫu |

## 7. Giới hạn đã biết

- D04 in_stock vẫn thiếu vì rule bị loại do kích hoạt sai; không sửa lại theo mẫu BTC.
- D04 “ừ”→“ư” là lỗi nhận dạng chữ riêng với lỗi tách ranh giới.
- SKU có thể mất khi ASR sai thương hiệu; catalog không bảo đảm cứu tên nghe sai.
- Dev viết tên Latin, BTC phiên âm; không so trộn display và raw. Một số khóa tiếng Anh là đặc trưng kịch bản TTS.
- Câu rất ngắn thiếu bằng chứng giọng; null vẫn có thể xuất hiện. Khớp số lượt không chứng minh mọi vai/ranh giới đúng.
- Ngưỡng0,6s không đảm bảo khôi phục mọi idx kịch bản. Một người có thể ngập ngừng hoặc nói hai lượt riêng.
- U3 có đuôi chậm, lịch sử có cuộc khoảng4lần. Lượt2 timing BTC còn tải nền>15%; số mean/median/max chỉ tham khảo, không phải cam kết latency.
- Chưa áp dụng đệm đuôi streaming; micro không dùng U1/U3.
- T4 chưa có≥20kịch bản độc lập để kiểm chứng. Audio TTS/nhiễu hồng ổn định chưa đại diện giọng người thật; BTC4 đã dùng nhiều lần để tìm lỗi.
- R không chạy unit/full suite vì không sửa sản phẩm; lỗi test ngoài ASR đã được ghi ở FINAL_SUMMARY.md. Không chạy test152.

## 8. Cách chạy lại

Cần Python3.10+, ffmpeg/ffprobe trong PATH. Tạo venv tại repo:

```sh
python -m venv .venv
```

Windows PowerShell: `.\.venv\Scripts\Activate.ps1`; Linux/macOS: `source .venv/bin/activate`.

```sh
python -m pip install -r requirements.txt
python scripts/download_models.py
python -m vectoriis.modules.speech.btc_run --audio-dir reference/asr/audio --output out/ --reference-date 2026-10-15
```

Thêm `--gt asr/ground_truth.json` nếu có GT. Ngày tham chiếu do BTC định nghĩa; khi chấm không có GT thì truyền --reference-date. CLI ưu tiên, bỏ CLI thì đọc root reference_date của GT; thiếu cả hai thì exit2 trước inference. Không lấy ngày máy/--allow-today. Output mới/rỗng, không cần đặt thêm cờ cho cấu hình bàn giao.

Để đo lại, chạy cùng lệnh btc_run ba lần với các output riêng `out/run1`,
`out/run2`, `out/run3`; bỏ lượt1 và thống kê lượt2/3 từ run_manifest.json.
Không chạy các batch đồng thời. Lưu cấu hình máy và tải nền để nhận diện nhiễu.

Bằng chứng số liệu cần cho báo cáo được gom tại [ASR_RESULTS.json](../ASR_RESULTS.json):
điểm số, GT audit, cấu hình máy, timing/RTF, pha xử lý và các trích dẫn lịch sử.
Hồ sơ đăng ký, script benchmark và log tiến trình đầy đủ chỉ lưu local/nhánh sao lưu;
không cần các file đó để cài hoặc chạy ASR. Các phép đo gốc và giới hạn tải nền giữ nguyên.
