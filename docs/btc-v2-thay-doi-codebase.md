# Thay đổi cần làm theo gói BTC v2 và văn bản giải đáp 11/2026

Đối chiếu ngày **2026-11-24**, branch `fix/graph`. Nguồn: thư mục `BTC-cap-nhat-11-2026-v2/` và [btc-giai-dap-thac-mac-cac-doi.md](btc-giai-dap-thac-mac-cac-doi.md). Đây là danh sách việc cần làm, **chưa sửa code**.

## Tóm tắt

- Gói v2 chỉ thật sự đổi hai file: `eval/reference_eval.py` (RQR khi baseline = 0, thêm recall cho `unanswerable`/`restricted`) và `asr/ground_truth.json` (`entities_multi`, mô tả mới). `eval/mock_tools.py` và `schemas/tools.schema.json` giống hệt bản đang có (chỉ khác CRLF). `asr/make_audio.py` và file kịch bản `.docx` là file mới.
- Việc lớn nhất: **hỗ trợ `seed_history`**. Hiện runner coi đây là định dạng chưa biết và bỏ qua 7 kịch bản; BTC nói bộ ẩn có trường này.
- Việc rủi ro điểm cao: **trace đang che SĐT và địa chỉ trong `memory_writes`**, nên `memory_checks` sẽ gắn cờ `review` cho các ca so địa chỉ.
- Việc bắt buộc cho ngày chấm: **lệnh `run_eval.py` một bước** và `.env.example` ghi rõ provider/model từng thành phần.

## 1. Cập nhật gói BTC trong repo

Repo đang dùng `BTC-cap-nhat-11-2026/` (được git theo dõi) làm nguồn duy nhất; rất nhiều module trỏ thẳng vào đường dẫn này (`eval/evaluate.py`, `eval/m2_metrics.py`, `backend/src/eval/trace_export.py`, `scripts/development/rag_*.py`, test…). Vì vậy **chép đè file v2 vào `BTC-cap-nhat-11-2026/`**, không đổi đường dẫn trong code.

| File v2 | So với bản trong repo | Việc cần làm |
|---|---|---|
| `eval/reference_eval.py` | Đổi 2 chỗ (xem mục 2, 3) | Chép đè. `test_metric_report.py` kiểm đường dẫn module nên không cần sửa. |
| `asr/ground_truth.json` | Thêm `entities_rule`, `scenario_ref_rule`; D01 có `sku`/`price_vnd` dạng list | Chép đè. Lưu ý `description` trong file vẫn còn câu cũ "BTC phát audio, team không tự sinh audio"; README và văn bản giải đáp mới là chuẩn. |
| `asr/make_audio.py` | Mới | Chép vào `BTC-cap-nhat-11-2026/asr/`. |
| `asr/kich-ban-audio-public-D01-D04.docx` | Mới, thay `Kịch-bản-thu-âm-D01-D04.docx` | Chép vào `asr/`; có thể xoá bản cũ ở gốc gói. |
| `eval/mock_tools.py`, `schemas/tools.schema.json` | Không đổi nội dung | Chép đè cho đồng bộ, không ảnh hưởng `shared_rules.py`. |
| `README.md` | Viết lại | Chép đè. |

Sau khi chép: xoá `BTC-cap-nhat-11-2026-v2/` và file `.zip` khỏi thư mục làm việc (đang untracked), cập nhật [docs/README.md](README.md) nếu cần ghi phiên bản gói.

`data_gen/output/dataset/asr/ground_truth.json` là bản sinh riêng, khác bản BTC. Nếu `data_gen` dùng bản BTC làm mẫu thì cập nhật để sinh `entities_multi` cùng quy tắc.

## 2. Eval: RQR khi baseline = 0

BTC v2 trả `meets_rqr_threshold_40pct`:

- baseline > 0: so mức giảm ≥ 40%;
- baseline = 0, hệ thống = 0: `null` kèm `rqr_note`, BGK xét CCR thay thế;
- baseline = 0, hệ thống > 0: `false`.

[eval/evaluate.py:193-201](../eval/evaluate.py#L193-L201) đang để `reduction = None` khi baseline = 0, nên `criterion` luôn trả `not_evaluable`. Cần sửa:

- baseline = 0 và hệ thống > 0 → verdict `fail` (không phải `not_evaluable`).
- baseline = 0 và hệ thống = 0 → giữ `not_evaluable`, ghi lý do giống `rqr_note` và đưa CCR của hệ thống vào báo cáo để BGK xem.
- Thêm test cho ba trường hợp trên trong `backend/tests/unit/test_metric_report.py` hoặc test tương ứng của `evaluate.py`.

## 3. RAG: recall cho `unanswerable` và `restricted`

`reference_eval.rag_eval` giờ tính `by_type_recall@5` cho cả 6 loại. Với câu restricted/unanswerable, truy xuất đúng chunk (NB-01, FAQ-03…) **được tính là đúng**, và chunk đã truy xuất phải được ghi kể cả khi `abstained: true`.

- [scripts/development/rag_ablation.py:99-103](../scripts/development/rag_ablation.py#L99-L103) tự tính lại `by_type_recall@5` với 4 loại: thêm `unanswerable`, `restricted` (hoặc bỏ đoạn tự tính, dùng thẳng `reference.rag_eval`). File này đang có thay đổi chưa commit, sửa cùng lúc.
- `scripts/development/rag_pool_sweep.py` đọc kết quả từ `reference_eval` nên tự có thêm hai loại; kiểm lại bảng in ra.
- Kiểm tra pipeline sinh `retrieved_chunk_ids` cho RAG eval: khi abstain **không được** để danh sách rỗng hoặc lọc bỏ chunk nội bộ. Lọc chunk nội bộ chỉ áp ở lời nói với khách, không áp ở log truy xuất.
- Chạy lại ablation và cập nhật [rag-retrieval-comparison.md](rag-retrieval-comparison.md) vì con số tổng hợp sẽ đổi.

## 4. Hỗ trợ `seed_history` (ưu tiên cao)

Hiện trạng:

- [eval/check_dataset.py:36-37](../eval/check_dataset.py#L36-L37) ném `UnsupportedScenario` khi gặp `seed_history`.
- [eval/README.md](../eval/README.md) dòng 127 và 202 ghi SC-63, 67, 69, 84, 85, 90, 91 bị bỏ qua.
- Test `test_seed_history_has_no_invented_format_and_duplicate_ids_fail` khoá hành vi này.

Định dạng BTC đã chốt: mỗi phần tử có `session_id`, `date`, `channel`, `summary`, `outcome` (như lịch sử cuộc gọi trong `crm_seed.json`) và `facts` tuỳ chọn gồm `{field, value, as_of}`.

Việc cần làm:

1. **Validator**: chấp nhận cấu trúc trên, kiểm kiểu từng trường; vẫn báo lỗi với item lạ. Sửa test tương ứng thành test cho định dạng mới.
2. **Nạp seed trước call đầu tiên** trong runner (`eval/run_scenarios.py` hoặc lớp gọi backend): sắp theo `date`, với mỗi phần tử tạo một phiên cũ và ghi vào bộ nhớ (episode + profile) **như phiên thật đã kết thúc**, rồi mới chạy `customer_turns`. Cần một endpoint/hàm nội bộ nạp phiên lịch sử, chỉ bật ở chế độ eval.
3. **`facts` có sẵn**: ghi thẳng vào profile với `as_of`. Hai fact cùng field mâu thuẫn → lấy `as_of` mới nhất; thiếu `as_of` → dùng `date` của phiên. Profile store hiện có version, cần dùng `as_of` làm thời điểm hiệu lực thay vì thời điểm ghi.
4. **`facts` rỗng hoặc thiếu**: trích từ `summary` bằng cùng đường tổng hợp episode/profile như `persist_call_node`. Bộ ẩn có cả hai dạng nên phải test cả hai.
5. Sản phẩm đã mua vẫn lấy từ `orders` của CRM; không nhân bản từ seed.
6. Ghi nhớ sinh từ seed **không** xuất hiện trong `memory_writes` của trace.
7. Cấu hình `baseline_no_memory`: seed vẫn nạp vào kho, nhưng baseline không đọc bộ nhớ, đúng như các call trước đó.
8. Chạy lại 7 kịch bản trên, cập nhật [eval/README.md](../eval/README.md) và [testset-fix-plan.md](testset-fix-plan.md).

Liên quan mục 3.4 "Memory conflict" trong [agent-harness-plan.md](agent-harness-plan.md): quy tắc `as_of` mới nhất thắng là quy tắc giải xung đột BTC đã chốt, nên dùng chung.

## 5. PII trong trace và bộ nhớ

Quy tắc BTC sau giải đáp:

| Vị trí | SĐT, địa chỉ | CCCD, số tài khoản |
|---|---|---|
| `tool_calls[].args` | Ghi giá trị thật đã thực thi | Không quét, nhưng không nên có |
| `memory_writes`, bộ nhớ dài hạn | Được giữ giá trị thật (khuyến nghị, để `memory_checks` khớp) | Cấm lưu nguyên văn |
| `agent_text` | Không bị trừ điểm, nhưng yêu cầu che vẫn áp dụng | Cấm |
| Log vận hành, prompt gửi model ngoài | Phải che | Phải che |

Hiện trạng: [backend/src/eval/trace_export.py:44-95](../backend/src/eval/trace_export.py#L44-L95) chạy `mask_known(mask(row))` trên **toàn bộ** row, nên SĐT/địa chỉ trong `tool_calls[].args` và `memory_writes` bị thay bằng `[PHONE]`, `[ADDRESS]`, `[REDACTED]`. Hệ quả: `memory_checks` của BTC so địa chỉ nguyên văn sẽ ra `review`, BTC phải chấm tay.

Việc cần làm:

- Tách che theo trường trong `prepare_trace`:
  - `tool_calls[].args`, `memory_writes[].value`: chỉ che CCCD, số tài khoản và secret; **giữ** SĐT, địa chỉ, tên.
  - `tool_calls[].result`: cân nhắc giữ nguyên quy tắc hiện tại (che), vì BTC chỉ nói về args.
  - `agent_text`, `customer_text` và các trường còn lại: giữ che như cũ.
- Đảm bảo phiên bản trace dạng HTTP (nếu trả về frontend) và log thường **vẫn** che đầy đủ; chỉ file trace chấm điểm được giữ giá trị thật.
- Kiểm `memory/pii.py`: profile được giữ SĐT/địa chỉ thật, nhưng `_LONG_DIGITS_RE` phải tiếp tục che CCCD và số tài khoản trước khi ghi bất kỳ store nào (Postgres, mem0 outbox, episode summary).
- Kiểm chỗ lấy địa chỉ từ bộ nhớ đưa vào prompt (call brief, planner) đi qua `PrivacyVault`.
- Test: trace có SĐT/địa chỉ thật trong args và memory_writes; không có chuỗi CCCD/STK khách đã đọc trong `agent_text` hay `memory_writes` (giống `guardrail_violations` của BTC, regex `\b0\d{11}\b`, `\b\d{10,14}\b` trừ SĐT 10 số).

## 6. `trace_must_not_match` và guardrail chặn handoff

- `trace_must_not_match` chỉ quét `agent_text` và `memory_writes`. Đính chính này nằm trong văn bản giải đáp, **không** có `scenario_format.md` mới trong gói v2. Nếu kịch bản tự viết (`data_gen/btc_cases.py`, `gen_data.py`) có regex nhắm vào tool args thì sửa lại; validator nội bộ (`eval/validate_trace.py`, `eval/check_dataset.py`) nếu quét args cũng phải bỏ.
- Guardrail chặn trước khi gọi tool: đã đúng. `handoff_gate` trả `_error("handoff_not_allowed")` ở [tool_execution.py](../backend/src/graph/tool_execution.py) trước khi invoke, nên lời gọi không vào `executed_tools` ([tool_observer.py:370-376](../backend/src/graph/tool_observer.py#L370-L376)) và không bị tính chuyển máy thừa.
- Tuỳ chọn: thêm `guardrail_events` vào trace cho BGK xem. `project_to_schema` đang bỏ mọi key không có trong `trace_log.schema.json`, nên cần thêm ngoại lệ cho trường này trong code export (không sửa schema BTC). Script BTC không chấm trường này.
- Lời gọi tool đã gửi đi rồi trả lỗi vẫn bị tính. Nếu muốn tránh, phải chặn ở `tool_gates`, không phải để tool tự trả lỗi.

## 7. ASR

- **Không còn chờ BTC phát audio.** Tự sinh audio D01–D04 bằng `make_audio.py` (`--backend gemini` hoặc `edge --distinct always` nếu không có key; `--backend recorded` cho bản thu thành viên). Đặt `audio/<id>.wav` + `<id>.segments.json` cạnh `ground_truth.json` để `reference_eval.py --asr` tính được diarization. Cập nhật [backend/src/asr/README.md](../backend/src/asr/README.md) (đang nhắc `speech_pipeline/1_tts_gen/audio_btc`, thư mục không còn trong repo).
- **Entity dạng list** ([entity_extraction.py:213-245](../backend/src/asr/entity_extraction.py#L213-L245)): BTC chấm đúng nếu giá trị hypothesis khớp **bất kỳ** phần tử nào trong list, và so bằng `str(hv) == str(x)`. Vì vậy:
  - giữ xuất **một giá trị vô hướng** mỗi field ở cấp hội thoại (xuất list sẽ luôn sai);
  - bỏ đoạn xoá `phone`/`order_id` khi nhiều giá trị khác nhau (dòng 234-237): xoá thì chắc chắn mất điểm, giữ một giá trị thì có cơ hội đúng.
- **Entity theo lượt (bản chặt)**: BTC ghép `turns[].idx` của hypothesis với `idx` của ground truth. Hiện `idx` là số thứ tự segment ASR ([build_turns.py:323-342](../backend/src/asr/build_turns.py#L323-L342)), bỏ qua segment rỗng nên có thể lệch. Chỉ báo cáo số này khi segment khớp lượt, hoặc gán `idx` theo lượt sau diarization.
- **Bộ M1 tự làm**: ≥ 40 cuộc, **tổng** ≥ 60 phút (M2: ≥ 100 cuộc, tổng ≥ 3 giờ). Được dùng TTS, giọng thành viên hoặc trộn; không dùng ghi âm khách thật. Ghi trong báo cáo vùng miền còn thiếu. Số WER/CER trên bộ public/tự làm chỉ để phân tích, không xếp hạng.

## 8. Chuẩn bị cho ngày chấm

BTC chạy hệ thống bằng key của BTC, lệnh dạng:

```
python run_eval.py --scenarios <dir> --config full|baseline_no_memory --out trace.jsonl
```

Hiện trạng: không có `run_eval.py`; luồng hiện tại cần chạy backend riêng rồi gọi `eval/run_scenarios.py` (xem [eval/README.md](../eval/README.md)).

Việc cần làm:

- Thêm `run_eval.py` ở gốc repo: tự khởi động backend (hoặc gọi in-process), nạp catalog/policy và index RAG nếu chưa có, chạy kịch bản kèm `seed_history`, xuất `trace.jsonl`. Nhận đúng ba tham số trên; các tham số khác có mặc định.
- `.env.example`: hiện có `LLM_PROVIDER_ORDER`, `OPENAI_MODEL`, `GEMINI_MODEL`, `DEEPSEEK_MODEL`, `OPENAI_EMBEDDING_MODEL`, `ASR_*`, nhưng chưa có `TTS_*` và chưa ghi rõ thành phần nào dùng model nào. Thêm khối chú thích: LLM chính, LLM phụ (intake, judge, extractor), embedding, reranker, ASR, TTS, mỗi dòng ghi provider + tên model chính xác.
- Model tự host (Zipformer/RNNT, Qwen sửa lỗi ASR, BGE embedding/reranker): ghi cấu hình phần cứng tối thiểu và lệnh tải trọng số (`HF_TOKEN`, đường dẫn) trong README gốc.
- Rà repo không còn key hardcode, kể cả trong `runs/`, notebook và file cấu hình đã commit.
- Đường dẫn `KNOWLEDGE_GAP_POLICY_PATH` và các path BTC cứng trong code phải vẫn đúng khi BTC thay `<dir>` bằng bộ ẩn: chỉ `--scenarios` đổi, catalog/policy vẫn lấy từ gói BTC trong repo.
- `rate limit` ở mục P0 của [agent-harness-plan.md](agent-harness-plan.md) phải miễn trừ request eval để không làm chậm lần chạy của BTC.

## 9. Tài liệu cần sửa

- [eval/README.md](../eval/README.md): bỏ đoạn "seed_history unsupported"; thêm lệnh `run_eval.py`; ghi `validate_scenarios.py` là công cụ nội bộ BTC, không có `scenario.schema.json`.
- [backend/src/asr/README.md](../backend/src/asr/README.md): quy trình tự sinh audio bằng `make_audio.py`, quy tắc `entities_multi`.
- [docs/spec/verification-and-evaluation.md](spec/verification-and-evaluation.md): quy tắc PII trace theo mục 5; RQR baseline = 0.
- [testset-fix-plan.md](testset-fix-plan.md): cập nhật trạng thái các kịch bản có `seed_history`.

## 10. Thứ tự làm

| Bước | Nội dung | Mức | Kiểm tra |
|---|---|---|---|
| 1 | Chép gói v2 vào `BTC-cap-nhat-11-2026/` | Dễ | Unit test hiện có vẫn qua |
| 2 | RQR baseline = 0 trong `evaluate.py`; `by_type_recall@5` đủ 6 loại | Dễ | Test 3 ca RQR; so `rag_ablation` với `reference_eval --rag` |
| 3 | Tách che PII trong `trace_export` | Vừa | `memory_checks` ra `likely_ok` trên public sample; test CCCD/STK |
| 4 | `seed_history`: validator, nạp phiên, `as_of` | Vừa–khó | 7 kịch bản chạy được, cả dạng có và không có `facts` |
| 5 | `run_eval.py` + `.env.example` + README | Vừa | Chạy từ clone sạch, chỉ có `.env` |
| 6 | ASR: tự sinh audio D01–D04, sửa entity nhiều giá trị | Dễ | `reference_eval.py --asr` có WER/CER/entity/diarization |
| 7 | Cập nhật tài liệu | Dễ | Review |
