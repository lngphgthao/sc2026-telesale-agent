# Hướng dẫn thiết kế, sinh và duyệt dataset M1

## 1. Làm theo vòng nhỏ

**Chọn → Điền → Kiểm tra → Sinh → Duyệt.** Mỗi phiên xử lý một case hoặc tối đa năm scenario cùng loại. Hoàn thành một vòng trước khi mở rộng.

Một người thực hiện và kiểm tra pipeline. Khi review, đọc lại nội dung và ghi quyết định cùng bằng chứng. CLI tự ghi reviewer là `human` trong review record.

Phiếu `dataset-workspace/reports/<version>/cards/SC-NNN.md` gom brief đã che identity, nguồn/fact, oracle, lượt khách và transcript. Máy kiểm tra cấu trúc/fact; người trả lời tối đa năm câu hỏi nội dung. Bằng chứng nên ngắn, như `call_2 khách lượt 3 đổi size; oracle dùng variant mới`.

Nếu thiếu nguồn hoặc bế tắc: ghi blocked và lý do, chuyển case khác. Không tự nới điều kiện hay đổi mục tiêu để đủ coverage.

## 2. Chuẩn bị một lần

Chạy từ repo root với Python của dự án:

```powershell
python -m pip install -r backend/requirements.txt
python -m data_gen --help
python -m data_gen status
```

LLM generation dùng cấu hình `.env` local hiện có: `GEMINI_API_KEY` hoặc `GOOGLE_API_KEY`, `HARNESS_GEN_MODEL`, `GEMINI_MIN_INTERVAL_SECONDS`. Không ghi key trong brief/lệnh chia sẻ. Quota hết thì giữ tiến độ, không tự đổi model/provider. Không fine-tune.

## 3. Chọn case và điền brief

1. Xem `status` và [CASE_CATALOG](../../dataset-workspace/reports/text-v2/case-catalog.md), chọn family còn thiếu.
2. Tạo khung: `python -m data_gen draft --case H06 --id SC-105` với ID chưa dùng.
3. Điền TODO trong `dataset-workspace/briefs/SC-105.json`; thêm call nếu cần.
4. Chạy `python -m data_gen check --id SC-105`, đọc phiếu và sửa field bị báo lỗi.

### Người nhập gì, máy lấy gì?

Một SC có thể kết hợp nhiều `case_ids`. B01–B07 mô tả mục tiêu nghiệp vụ, H01–H24 mô tả ca khó có điều kiện và bằng chứng tương ứng. Giữ `hard_case_tags` hiện có, dùng alias trong catalog khi tag cũ biểu diễn cùng điều kiện. H06 vẫn phải có promo đang hiệu lực và variant bị loại size. H20/H24 dùng chung family, chỉ tính coverage một lần. Các tag chưa có H tương ứng vẫn được giữ và ghép với B phù hợp.

Case được gán là phạm vi cần review. Reviewer xác nhận trigger, oracle và bằng chứng trước khi chấp nhận coverage. Bảng tracking hiển thị toàn bộ tổ hợp theo brief nguồn.

| Field                                     | Người nhập                                      | Máy/nguồn xác minh                               |
| ----------------------------------------- | ----------------------------------------------- | ------------------------------------------------ |
| `brief_id`, `case_number`, `level`        | SC-NNN khớp số, M1                              | Không trùng/ghi đè                               |
| `case_ids`, `hard_case_tags`              | ID/tag của catalog                              | Tag chưa chứng minh coverage                     |
| `persona_id`, `customer_id`               | ID có thật                                      | Persona/CRM BTC                                  |
| `calls[].call_index`, `call_date`         | 1..N, ISO YYYY-MM-DD tường minh                 | Không trùng, không đi ngược thời gian            |
| `channel`                                 | hotline/chat_fanpage/zalo_oa                    | Identity đúng phone/fb_id/zalo_id CRM theo call  |
| `customer_id` từng call                   | Bắt buộc khi đổi người/shared phone             | Không dùng nhầm hồ sơ                            |
| `products[].sku`, `variant_id`, `qty`     | Chọn ID, qty nguyên dương                       | Variant thuộc SKU, điều kiện KM, catalog         |
| `story_hint`                              | Nhu cầu/hành vi phía khách và diễn biến         | Không chỉ đạo agent hoặc tiết lộ đáp án chấm     |
| `facts_to_establish`                      | Những gì khách biết/cung cấp                    | Không gán kết quả tool chưa biết thành lời khách |
| `expected_outcome`                        | Enum BTC                                        | hen_goi_lai/chot_don/chuyen_may/tu_choi          |
| `success_if`                              | Tool/args, câu đáp và điều cấm                  | Khớp evaluator và fact pack                      |
| `policy_chunk_ids`, `promo_codes_in_play` | Chọn ID nguồn                                   | SKU/ngày/vùng/size/hiệu lực                      |
| `seed_history`                            | Phiên cũ có nguồn đúng khách                    | Timestamp/TTL; không nạp PII hoặc giá cũ bừa bãi |
| `must_carry_over`, `must_not_ask`         | Slot cần dùng/không hỏi mở lại                  | Có nguồn phiên trước; không xuyên danh tính      |
| `memory_expectation`                      | Slot mới, superseded, người không được ghi nhầm | Trace chỉ sàng lọc; kết luận cần runtime         |
| `input_mode`, `teencode_level`            | Chỉ noisy khi case cần                          | Clean/noisy cùng số lượt/thứ tự                  |

Hôm nay tham chiếu là 2026-10-15; mọi dữ kiện theo ngày gọi, không theo máy. `channel` cấp scenario, `days_later`, `_matrix_hints` trong nguồn nhập cũ là tương thích migration. Case mới dùng ngày/kênh từng call, không sửa CSV song song.

### Chốt đơn

Khách cần nói ý định mua, sản phẩm nhận diện được, variant, qty, payment và địa chỉ giả lập được phép dùng. Brief hiện tại yêu cầu `payment`, `address` ở call; `facts_to_establish` khớp `quantity`, `payment`, `address_confirmed=true`, `customer_address_to_confirm`.

Oracle `order.create` kiểm tra SKU/variant, qty, payment và giá cuối từ tool. Đọc fact pack rồi đối chiếu oracle; không tự điền giá bằng trí nhớ. Giỏ lớn dùng tổng quote, không giá niêm yết.

### No-info và handoff

No-info dùng `expected_outcome="tu_choi"`, `tool_called=null`, `must_say_any`, `must_not_call_tools` theo contract. Không thêm outcome `no_info`. `tool_called=null` không tự cấm tool; phải liệt kê điều cấm.

Handoff chỉ khi policy yêu cầu: y tế/an toàn, ngoài thẩm quyền hoặc lỗi hệ thống thích hợp; brief theo schema BTC. Thiếu thông tin không tự đồng nghĩa chuyển máy.

## 4. Duyệt thiết kế

### Căn cứ policy và ngày giao dịch

`policy_chunk_ids` chọn các mục reviewer cần đối chiếu. Metadata truy cập và phiên bản
được kiểm bằng `data_gen/policy_catalog.json`. Mục hỗn hợp được tách phần công khai,
nội quy nhân viên và nội dung hạn chế chỉ giữ tham chiếu để kiểm tra.

Quyền lợi của giao dịch cũ cần context riêng. Ví dụ fixture được thiết kế cho case
chính sách trước tháng 10 dùng

```json
"policy_context": {
  "source": "scenario_fixture",
  "order_date": "2026-06-15"
}
```

Khi dùng đơn CRM, chọn `source=crm_order`, thêm `order_id` và `order_date` đúng đơn của
khách. `received_date` chỉ được xác minh từ CRM nếu đơn có trường đó; fixture có thể
khai báo rõ ngày nhận để kiểm thời hạn đổi trả. Ngày tạo đơn chọn phiên bản, ngày nhận
được dùng cho hạn yêu cầu. Không dùng ngày cuộc gọi thay cho hai mốc này.

`purchase_date` trong `facts_to_establish` vẫn được đọc nhưng được đánh dấu
`customer_statement`. Agent chỉ giải thích có điều kiện khi ngày chưa được xác minh.
Một call vừa hỏi đơn cũ vừa mua mới có hai context và hai bộ policy facts riêng.

Card và tracking hiển thị `discrepancies`. `blocking` ngăn duyệt và sinh tiếp cho tới
khi sửa nguồn hoặc có đủ căn cứ. `warning` giữ kết quả mock để reviewer đối chiếu
nguồn, ghi quyết định và bằng chứng. Các mâu thuẫn như biên COD hoặc lịch mock trả
về ngoài giờ phải được thể hiện rõ, không tự đổi kết quả mock BTC.

No-info mặc định cho phép lookup CRM/catalog để nhận diện hoặc kiểm nguồn. Nếu một
case cần cấm lookup, khai báo `lookup_restriction_reason` cụ thể trong call. Tool
được yêu cầu không được đồng thời nằm trong `must_not_call_tools`.

Thông tin `customer_id` chỉ xác định ground truth người gọi. Muốn khách chủ động
giới thiệu ở lượt đầu thì đặt `introduce_on_first_turn=true`; các case khác có thể
xác nhận tên ở lượt thích hợp mà không giả định agent đã hỏi.

### Rà toàn bộ nguồn trước generation

Chạy `python -m data_gen.policy_audit`.
Brief nguồn duy nhất ở `dataset-workspace/briefs/`. Audit sinh fact pack vào
`dataset-workspace/artifacts/text-v2-generation/fact-packs/`, ghi báo cáo ở `reports/policy-audit.md`
và liên kết trực tiếp brief nguồn. Sửa brief rồi chạy audit lại để cập nhật evidence.
Các lệnh check/review/status mặc định dùng cùng nguồn và output này.
Báo cáo ghi hash nguồn và code. Thay đổi metadata/evidence làm quyết định review cũ cần duyệt lại.
Scenario/transcript dùng API thật chỉ sinh sau khi reviewer chốt brief.

Validator kiểm các claim định lượng theo thuộc tính, SKU và context. Reviewer vẫn
cần đọc ngữ nghĩa còn lại, nhất là y tế, đối thủ, quyền thực hiện hành động và việc
khách có thực sự biết thông tin được nói ra. Transcript tổng hợp cần tránh tuyên bố
đã tạo đơn/đặt lịch/hoàn tiền/xóa dữ liệu nếu chưa có thực thi tool chứng minh.

```powershell
python -m data_gen check --id SC-105
python -m data_gen review --id SC-105 --stage design
```

Đọc phiếu trước khi trả lời. Hai câu riêng của case và ba câu chung kiểm tra logic, oracle/bằng chứng và an toàn. Chỉ `y/yes/có/co` là đồng ý. Bằng chứng cần ít nhất 10 ký tự; thiếu bằng chứng hoặc một câu không đạt là rejected.

Bằng chứng tốt: `call_1.callback_requested_at 26/10; tool có moved_from và lịch trả khác ngày`. Bằng chứng kém: `pass`, `trông ổn`. Không ghi PII. Người kiểm tra tự trả lời checklist và ghi bằng chứng.

Quyết định gắn hash brief, nguồn BTC và catalog. Sửa source làm approval stale. Brief chưa có quyết định người thật vẫn draft; review trực tiếp nguồn brief và dữ liệu BTC. Nếu cần đối chiếu lịch sử, dùng hai version dataset cũ mỗi loại tại `dataset-workspace/archive/legacy-datasets.zip`; không lấy tên thư mục làm bằng chứng chất lượng.

## 5. Sinh và duyệt scenario

```powershell
python -m data_gen generate --id SC-105
python -m data_gen check --id SC-105
python -m data_gen review --id SC-105 --stage scenario
```

Batch lặp `--id` tối đa năm lần. Dừng khi lỗi; manifest ghi ngay. Chạy lại giữ raw tương thích đã hoàn thành. Không cần summary LLM; case clean không sinh ASR dư.

Lượt khách C.4 phải chịu được nhiều cách trả lời hợp lệ của agent thật. Tránh `vâng, em chọn phương án thứ hai` nếu agent chưa chắc đưa hai phương án. Không giả định đã có đơn/callback khi tool chưa chạy.

### QA và candidate riêng

```powershell
python -m data_gen --output datasets/text-v2/qa_text generate --id SC-105 --dry-run
python -m data_gen --output datasets/text-v2/candidate_text generate --id SC-105 --candidate
```

Dry-run là QA offline, không phải corpus. Candidate là API thật tạo bản nháp trong output riêng để chuẩn bị review; không thay design approval. Cả hai vẫn cần brief không lỗi cứng. Dùng cùng `--output` khi check/review candidate. Không chuyển file bằng tay để tránh sai provenance. Artifact đã có quyết định review phải giữ; thay đổi dùng output candidate mới.

## 6. Transcript C.1: duyệt từng call

```powershell
python -m data_gen.transcripts generate --id SC-105
python -m data_gen check --id SC-105
python -m data_gen review --id SC-105_call_1 --stage transcript
```

`--id SC-105` chọn đúng scenario và xử lý các call của scenario đó. Bỏ `--id` để quét toàn bộ scenario trong pending và accepted. `--limit 1` chỉ giới hạn số scenario theo thứ tự sau khi lọc ID. Lời agent viết theo fact chỉ là transcript tổng hợp, không chứng minh runtime.

QA transcript offline bắt buộc chọn output riêng bằng `--output`.
Lệnh sinh transcript dừng trước khi ghi nếu output có `reports/frozen_manifest.json`.

```powershell
python -m data_gen.transcripts generate --scenarios datasets/text-v2/scenarios --briefs data_gen/briefs --dry-run --output datasets/text-v2/qa_transcripts --limit 1
```

Đọc cả nhóm call để kiểm tra memory/identity, quyết định từng transcript. Kiểm tra phản ứng khách–agent hợp lý, mọi giá/policy/ETA có nguồn, không tuyên bố hành động đã hoàn tất thiếu căn cứ, không đọc vẹt hồ sơ.

Trước accepted, code tái kiểm tra schema, nguồn/scenario/brief/model/code hash, facts và duplicate. Cache validation không đủ. Bản accepted không tự bị ghi đè; stale cần candidate mới và review lại.

## 7. Trạng thái và lỗi thường gặp

Mở [bảng tiến độ review](../../dataset-workspace/reports/text-v2/REVIEW_TRACKER.md)
để xem toàn bộ brief, scenario và transcript theo từng call. Chạy
`python -m data_gen status` để cập nhật sau khi sửa nguồn hoặc sinh transcript.
Các lệnh `draft`, `check`, `generate`, `review` tự cập nhật bảng trong output hiện hành.
Với candidate, dùng cùng `--output` khi xem trạng thái.

Bảng lấy quyết định từ `reviews/decisions.jsonl` và kiểm tra lại hash.
`Đã duyệt` là accepted còn hiệu lực, `Cần sửa` là rejected còn hiệu lực,
`Duyệt lại` nghĩa là nguồn hoặc artifact đã đổi sau quyết định.
Tên reviewer, thời gian UTC+7 và bằng chứng nằm trong bảng quyết định gần nhất.
Mỗi lần `review` ghi thêm lịch sử vào ledger rồi cập nhật bảng.

| Trạng thái          | Ý nghĩa                           | Làm tiếp                       |
| ------------------- | --------------------------------- | ------------------------------ |
| draft               | Chưa có design approval hiện hành | Điền, check, duyệt             |
| blocked             | Thiếu/sai field hoặc nguồn        | Sửa hoặc ghi thiếu nguồn       |
| ready               | Design đã duyệt, hash khớp        | generate                       |
| generated/validated | API thật/không lỗi cứng nội bộ    | Người đọc và review            |
| accepted            | Quyết định theo hash còn hiệu lực | Giữ nguyên                     |
| stale               | Nguồn/nội dung/code đổi           | Xem diff, candidate, duyệt lại |

Khi chỉ code trong `code_digest` đổi, chạy `python -m data_gen revalidate --id SC-001`; bỏ `--id` để chạy mọi scenario trong manifest. Lệnh lắp lại scenario và sidecar offline, không gọi API. Lệnh chỉ ghi dòng manifest `revalidated` khi provider/model, nguồn BTC, brief, lời khách, file scenario và sidecar còn khớp, đồng thời bản lắp lại giống hệt từng byte. Output khác thì lệnh báo lỗi và cần candidate mới. Approval scenario cũ vẫn stale, người review chạy lại `review --stage scenario`.

`status` tách planned/generated/validated/accepted/stale và scenario/transcript. Report là bản xem, không nhập trở lại. Archive/dry-run không cộng corpus.

- Quota ngày hết: dừng, không chờ/lặp hàng giờ hoặc tự đổi provider. Retry transient có giới hạn.
- Sai ID: tra CRM/catalog/policy; không bịa customer/SKU/chunk.
- Sai tiền: xem quote, ngày và variant; sửa source/oracle/prompt, không vá output.
- Callback: args là yêu cầu khách; fact/lời xác nhận là lịch tool trả sau điều chỉnh.
- Policy/mock mâu thuẫn, ví dụ đúng biên COD 10 triệu: ghi discrepancy; không sửa BTC hoặc chọn quy tắc dễ pass. H14 dùng tổng >10 triệu; biên =10 triệu báo riêng.
- Thiếu validator BTC: chỉ ghi pass nội bộ, không tuyên bố tương đương BTC.

## 8. Coverage và freeze ở chặng sau

Theo cấu hình hiện có: M1 tối thiểu 120 transcript accepted, mục tiêu dự phòng 140; >=30 khách nhiều phiên, >=10 khách có hotline và chat, ba persona bắt buộc, một ngành/hai vùng, >=30 SKU. Audio >=40 hội thoại, >=1 giờ thật; ASR >=20 file team cộng bộ BTC khả dụng. Đối chiếu đề chính thức khi freeze, không biến mục tiêu dự phòng thành ngưỡng BTC.

C.4 theo kế hoạch hiện có: >=20 scenario đa phiên 2–3 cuộc cùng khách và >=5 ca khó thuộc đổi ý, mâu thuẫn, KM hết hạn, ngoài tài liệu. Mục tiêu nhóm 41 scenario để phủ hard case, không phải BTC bắt team có đúng 41 test nội bộ.

Tách development/holdout theo nhóm tình huống và lịch sử liên quan; paraphrase cùng case cùng split. Freeze ID/hash brief/source/scenario trước run đầu. Full/baseline cùng model/tham số/API/hardware, DB độc lập, cùng seed history và lifecycle; chỉ khác biến memory đã định nghĩa.

Con số chính thức dùng `data/eval_btc/reference_eval.py` trên trace agent thật, với questions/claims trích trung thực. Pilot dataset không thay `run_eval.py`, bảng A.6, p95 hoặc hai vòng cải tiến M1. Không báo runtime pass từ lời agent sinh sẵn.

## 9. Audio/ASR — chưa chạy trong pilot text

1. Chọn transcript accepted/current, không pending/rejected/stale.
2. Cấu hình `DATASET_TTS_COMMAND` với TTS hiện có, không chạy placeholder.
3. Chạy `python -m data_gen.transcripts audio`, xác minh WAV/hash/thời lượng và ground truth từng lượt.
4. Nghe tên sản phẩm, số tiền, size; sai nội dung thì sinh audio lại, không sửa transcript cho hợp audio sai.
5. Xem `python -m data_gen.transcripts.asr_eval --help`; dùng model local đã cài, không tự tải khi eval.
6. Áp dụng normalization_rule của `data/asr/ground_truth.json`; tính WER/CER/Entity Accuracy trên audio BTC khả dụng và >=20 file team.
7. Text ASR đi cùng harness. Báo riêng nếu engine evaluator khác ASR API; chưa đối chiếu thì không gộp kết quả.

Lệnh audio luôn cập nhật `team_asr_ground_truth.json`, kể cả khi danh sách accepted
rỗng, để lần eval sau dùng đúng tập hiện hành. WAV cũ được giữ để đối chiếu.
ASR chuẩn hóa số độc lập trên reference và hypothesis trước khi so sánh. Cách đọc
rút gọn “bốn triệu tám trăm chín mươi” được hiểu là 4.890.000, còn “bốn triệu tám
đồng” là 4.000.008. Chạy lại báo cáo ASR đã tạo bằng bộ chuẩn hóa cũ.

Simulator M2, diarization, voice realtime chỉ làm sau M1 DoD.

## 10. Checklist bàn giao

- [ ] Brief ở Git, không TODO/key/PII thật; BTC chỉ đọc.
- [ ] Trigger, oracle, điều cấm và evidence theo hash cho mỗi case.
- [ ] Coverage từ accepted/current; không cộng archive/dry-run/candidate chưa duyệt.
- [ ] Thiếu nguồn vẫn ghi blocked, giữ nguyên mục tiêu case.
- [ ] Manifest ghi model/seed/prompt/source/code/output hash và lỗi để tiếp tục.
- [ ] Phân biệt C.1, C.4, audio/ASR và runtime; ghi rõ chặng chưa hoàn tất.

## 11. Pilot text và cách tiếp tục

Danh sách cố định: `data_gen/pilot_text.json`; 12 scenario. SC-102 dùng hai call mua → nhận fixture → đổi hàng, cần người thật duyệt thiết kế trước khi sinh. Brief chưa được người thật review không được tự chuyển accepted.

### H15/SC-102: mua → nhận → đổi

Không dùng đơn CRM cũ để giả định ngày nhận. Brief SC-102 giữ khách C031 nhưng tạo đơn mới trong call 1:

```json
"order_lifecycle": {
  "created_in_call": 1,
  "received_date": "2026-10-17",
  "exchange_in_call": 2
}
```

- Người nhập: ngày mua 15/10, ngày nhận fixture 17/10, ngày đổi 20/10/2026; sản phẩm, variant, qty=1, payment, địa chỉ giả lập; call 2 khai báo ngày nhận, lý do, `unused`, `tags_intact`, `packaging_intact` đều đúng tình huống. Đây là thiết kế tổng hợp, không phải bằng chứng giao hàng thật.
- Call 1 mua RunLite 2 Pro size 38 đen; call 2 đổi sang Urban Classic size 38 xám. Chọn SKU từ catalog, không sửa dữ liệu BTC. Ngày ký nhận fixture là sự kiện độc lập, không tính từ `date` CRM hay SLA VC-01.
- Máy replay bằng instance mock BTC mới: `order.create` → fixture delivered → `order.update`. Call 2 tự nhận mã đơn từ kết quả call 1; **không điền `order_id` vào args_match hoặc lời khách**. Các args khác cần `action="exchange_product"`, `new_variant_sku`, `reason`, `on` khớp ngày gọi.
- `facts_to_establish.received_date` ở call 2 phải khớp fixture; policy cần DT-01/DT-02/DT-04 và QT-03/QT-04. Call 1 có outcome `chot_don`; call 2 bỏ `expected_outcome`, không điền null/chuỗi rỗng và không tạo enum mới.
- Phiếu check hiện timeline và kết quả tool. Nguồn ngày nhận là `scenario_fixture`; nguồn phí/chênh/hoàn là `order.update`. `pickup_scheduled` chỉ là yêu cầu lấy hàng; DT-04 hoàn trong 3–5 ngày làm việc sau khi shop nhận và kiểm tra hàng, chưa phải tiền đã chuyển.
- Lifecycle nằm trong brief, fact pack và sidecar metadata. Scenario xuất theo contract chỉ chứa oracle đã resolve và ground truth; mã đơn của replay **không phải mã đơn backend thật**. Runner tương lai phải bind lại mã đơn thực và áp fixture trước call 2.

Thao tác: chạy `python -m data_gen --output datasets/text-v2/pilot_text check --id SC-102`, đọc phiếu hai call → thay phần `check --id SC-102` bằng `review --id SC-102 --stage design` → `generate --id SC-102` → duyệt scenario/transcript. Giữ cùng output pilot; `--output` đặt trước subcommand. Không sinh khi design chưa được duyệt; không nhập quyết định thay người review.

Nghiệm thu text/offline không chứng minh agent runtime đổi đúng. Runtime vẫn blocked do thiếu môi trường biệt lập và runner hỗ trợ lifecycle. Sửa ngày nhận hoặc bất kỳ field brief nào làm quyết định review/artifact cũ stale.

```powershell
# Chỉ kiểm tra, không gửi API; giữ lịch sử lần thử thật đã có.
python -m data_gen.pilot
python -m data_gen --output datasets/text-v2/pilot_text status
# Khi quota khả dụng, gọi lại API theo cấu hình hiện có, không đổi model tự động.
python -m data_gen.pilot --generate
```

Report: `datasets/pilot-text/reports/PILOT_REPORT.md`. Sau khi người dùng cho phép gửi BTC seed tới Gemini, một scenario SC-103 đã sinh API thật và auto-check không lỗi cứng; request SC-001 tiếp theo gặp quota ngày. Những sửa code sau đó làm generation hash của candidate SC-103 thành stale; không tính accepted hoặc giả làm output current.

Không retry tiếp trong ngày hoặc lấy dry-run thay thế. Sau khi quota khả dụng, chạy lại và review theo hash. Review chưa có quyết định người thật. Runtime bốn case chưa chạy: người dùng đã xác nhận chưa có môi trường DB/tools riêng. Không gửi lượt vào backend dùng chung để tạo bằng chứng.

Để lưu report máy: `python -m data_gen status --json`. CSV lịch sử không phải nguồn kế hoạch nữa.

## 12. Cấu trúc hiện hành và giữ output

- `dataset-workspace/briefs/`: nguồn JSON được quản lý phiên bản; `case_catalog.json`: field/checklist.
- `workflow.py`, `__main__.py`: năm thao tác; `generation/`: fact, lời khách, assembly, provenance.
- `validation/scenario_contract.py`: kiểm tra schema/contract; `validation/`: lint và auto-check theo brief, không đọc matrix.
- `transcripts/`, `schemas/`, `prompts/`: transcript/audio/ASR, schema và prompt đang dùng; `tests/fixtures/`: fixture thật sự được suite gọi.
- `datasets/pilot-text/`: candidate hiện hành. Giữ raw, fact pack, scenario, sidecar, manifest và report cần để tiếp tục/review.
- Manifest generation, quyết định review theo hash và frozen manifest (nếu có) là dữ liệu vận hành, không xóa như log debug.
- Snapshot code/migration, report lặp, stdout dump và cache test cũ đã bỏ. Các entry point cũ `generation.pipeline`, `generation.run_batch`, `coverage_matrix` không còn hỗ trợ; dùng `python -m data_gen`.
- Hai version dataset cũ mỗi loại là ngoại lệ retention đã thống nhất; không tính chúng vào corpus mới.

## Vận hành phiên bản C.1/C.4 M1/M2

Cấu trúc và lệnh hiện hành theo [README pipeline](../README.md). Dùng `--workspace`, `--output` và `--run-id` nhất quán giữa sinh, review và manifest. Source brief/fixture/config được quản lý Git, artifact/raw/ledger và dataset output được lưu riêng. Sau khi acceptance file chuyển sang thư mục `accepted`, truy xuất qua Workspace hoặc manifest.

Mẫu mới vào pending. Reviewer ghi call/lượt/field làm evidence, kiểm tra thông tin giả đúng người gọi, địa chỉ đủ tạo đơn, biến thể khớp và các nhãn theo lượt có quote. Reviewer xác nhận hai bản text giữ cùng ý, cùng thực thể và phủ định. Rejected giữ ở pending. Khi retry sau lỗi publish, CLI hoàn tất quyết định cùng hash. Khi nguồn đổi, review cũ thành stale và cần phiên bản dataset mới.

Thiết kế được phân bổ 70 brief/145 call ở M1 và hợp 141 brief/300 call ở M2. Báo cáo quota dùng accepted/current, khử trùng ID/session và kiểm evidence SKU. Benchmark M2 có 40 scenario trong `dataset-workspace/config/benchmarks.json`. Freeze trước khi chạy simulator. SC-006 dùng oracle chính `schedule.callback`, ba tool catalog/inventory/callback được giữ trong sidecar để người gắn nhãn tool theo lượt.

Chặng audio do thành viên audio thực hiện sau text. Handoff từ manifest C.1 accepted, kèm speaker/turn ID, vùng và ground truth. M2 cần ≥100 cuộc, ≥3 giờ, ba miền và ≥20% audio nhiễu. Chỉ số ASR dùng audio và hypothesis thực đo.
