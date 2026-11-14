# Pipeline dataset C.1/C.4

Nguồn thiết kế nằm trong `dataset-workspace/briefs`. CLI giữ ID `SC-001` và transcript `SC-001_call_1`. Người duyệt xác nhận thiết kế, rồi duyệt từng artifact theo hash.

## Ba khu vực

| Khu vực               | Nội dung                                                                        |
| --------------------- | ------------------------------------------------------------------------------- |
| `data_gen/`           | Code, prompt, schema, test, catalog case/policy và tài liệu hệ thống            |
| `dataset-workspace/`  | Brief, fixture giả, cấu hình, artifact từng run, ledger, báo cáo và ZIP lịch sử |
| `datasets/<version>/` | C.1 khách–agent, C.4 khách-only cùng oracle và manifest nghiệm thu              |

Output mới vào `c1-conversations/pending` hoặc `c4-evaluation-scenarios/pending`. Acceptance chuyển file atomic sang `accepted`. Mẫu rejected giữ ở pending, lý do trong ledger. Quota chỉ tính accepted có quyết định còn khớp nguồn, code và nội dung. Sửa brief/prompt/contract sau acceptance cần phiên bản dataset mới.

Giữ định danh giả có nguồn trong dữ liệu sinh, gồm SĐT nối kênh và địa chỉ giao hàng. Fixture của nhóm khai báo `fictional=true`, `source=team_synthetic` và ID `NEW:`. Runtime chịu trách nhiệm che PII theo contract. Nguồn BTC trong `data/` chỉ đọc.

## Thao tác

Chạy tại repo root. Ví dụ dưới dùng brief SC-105 hiện có.

```powershell
python -m data_gen check --id SC-105
python -m data_gen review --stage design --id SC-105
python -m data_gen generate --id SC-105
python -m data_gen review --stage scenario --id SC-105
python -m data_gen.transcripts generate --id SC-105
python -m data_gen review --stage transcript --id SC-105_call_1
python -m data_gen status
python -m data_gen manifest
```

`generate` gọi model có phí và cần design approval hiện hành. Sau khi sửa code mà scenario đã review bị stale, `python -m data_gen revalidate --id SC-105` lắp lại offline và chỉ ghi manifest mới khi output giống hệt; vẫn cần review lại scenario. Người đọc phiếu trực tiếp trả lời checklist và ghi evidence. Lệnh transcript sinh phản hồi theo prefix và lịch sử cùng khách, kèm nhãn intent, phản đối, xử lý, sentiment và cam kết theo lượt. Nội dung grading do bộ điều khiển local giữ.

`python -m data_gen.transcripts generate --id SC-105` chọn đúng scenario và xử lý các call của scenario đó. ID sai định dạng hoặc không có scenario sẽ báo lỗi. Bỏ `--id` để xử lý toàn bộ scenario trong pending và accepted; `--limit` giới hạn số scenario sau khi lọc ID.

Prompt sinh lời agent và nhãn theo lượt nằm trong [transcript_replies_v1.txt](prompts/transcript_replies_v1.txt). Prompt quy định nguồn dữ kiện, diễn biến theo prefix, cách xác nhận hành động và schema evidence. Nội dung file được tính vào hash transcript, nên sửa prompt sẽ làm bản sinh trước đó được nhận diện là stale.

System prompt và payload sinh lượt khách không gửi `call_index` hoặc `scenario_num_calls`. Code dùng chỉ số cuộc gọi để chọn mức kiên nhẫn, ngày và lịch sử đúng người trước khi gửi ngữ cảnh cho model.

Payload có `hard_case_context`, là danh sách mô tả phía khách ứng với `hard_case_tags` của brief. System prompt chỉ cho áp dụng mô tả khi có dữ kiện phù hợp trong cuộc hiện tại, giữ tiêu chí chấm và kết quả tool ở bộ điều khiển local. Lịch sử cùng người gọi vẫn được lọc trước khi gửi model. Oracle `success_if.must_say_any` không gửi model mà được kiểm tra local: transcript không có lượt agent chứa một cụm bắt buộc bị đánh `missing_required_phrase` và không accept được.

Cấu hình phiên bản, workspace và run dùng chung qua `Workspace`. Đặt các option trước subcommand.

```powershell
python -m data_gen --workspace dataset-workspace --output datasets/text-v3 --run-id revision-1 check --id SC-105
python -m data_gen --workspace dataset-workspace --output datasets/qa-offline --run-id qa generate --id SC-105 --dry-run
python -m data_gen.transcripts --workspace dataset-workspace --output datasets/qa-offline --run-id qa generate --dry-run
python -m data_gen.policy_audit --workspace dataset-workspace --output datasets/qa-policy --run-id qa
python -m data_gen.pilot
```

Dry-run ghi artifact và output QA riêng. Mẫu dry-run luôn bị chặn acceptance. Pilot mặc định kiểm tra offline, `--generate` mới gọi API. Thư mục artifact theo `<dataset-version>-<run-id>`, dùng cùng run ID để tìm lại sidecar khi review. Thư mục chỉ được tạo khi ghi dữ liệu.

## M1/M2

Thiết kế hiện có 70 brief M1 với 145 call, 30 khách đa phiên và 17 đa kênh. Hợp M1/M2 có 141 brief, 300 call, 60 khách đa phiên, 37 đa kênh và 110 SKU dự kiến thuộc ba ngành. Các số này mô tả thiết kế.

```powershell
python -m data_gen.design_corpus
python -m data_gen.transcripts coverage --milestone M1
python -m data_gen.transcripts coverage --milestone M2
python -m data_gen manifest --freeze
```

Sau khi review thay đổi nguồn sinh, `python -m data_gen.design_corpus --write` áp dụng chỉnh sửa tính nhất quán cho brief hiện có, kể cả corpus `text-v2`. Lệnh chỉ ghi brief có nội dung thay đổi; chạy lại cùng nguồn cho cùng kết quả. Callback dùng `facts_to_establish.callback_requested_at` làm yêu cầu khách, khớp `success_if.args_match.callback_at`; lịch thực tế lấy từ kết quả mock. Thay đổi brief làm approval cũ stale và cần review lại trước khi generate.

Validator kiểm tra các field callback, dữ kiện đặt hàng, persona, policy theo sản phẩm và slot superseded. Phiếu check có cảnh báo riêng cần người review cho ngữ cảnh lịch sử và thuộc tính Urban Classic đang lệch nguồn. Các kiểm tra này chưa chứng minh chất lượng lời thoại sinh bởi model.

M2 đếm hợp các mẫu M1/M2 duy nhất. SKU chỉ được tính khi có evidence trong lời thoại. Manifest xuất `c1-m1.json`, `c1-m2.json`, `c4-m1.json`, `c4-m2.json` và handoff audio. Freeze giữ hash split và các file nguồn liên quan. Benchmark C.4 M2 chọn 34 brief chuyển mức cùng SC-105–110, đủ 40 scenario.

## Review, migration và kiểm tra

- [Hướng dẫn thao tác](docs/HUMAN_WORKFLOW.md) và [tóm tắt case](docs/CASE_CATALOG_SUMMARY.md).
- [Danh mục case sinh từ nguồn](../dataset-workspace/reports/text-v2/case-catalog.md) và [tracker hiện hành](../dataset-workspace/reports/text-v2/REVIEW_TRACKER.md).
- [Migration map và danh sách output Git đang theo dõi](../dataset-workspace/reports/text-v2/migration.json). ZIP lịch sử nằm ở `dataset-workspace/archive/legacy-datasets.zip`, có manifest SHA256 bên trong. Lệnh migration kiểm tra CRC, số file và từng hash trước cleanup, chạy lại được sau gián đoạn.
- [Benchmark M2, nhãn metric và judge](../eval/README.md#m2-simulator-và-bằng-chứng-bổ-sung).

```powershell
python -m pytest data_gen/tests -q -p no:cacheprovider
python -m data_gen.generation.handbook
python -m data_gen.generation.handbook --check
python -m data_gen.migrate_workspace
```

Audio được bàn giao từ `dataset-workspace/reports/<version>/audio-handoff.json`, gồm hash transcript, speaker/turn ID, vùng và ground truth. Thành viên audio xác minh M1 ≥40 cuộc/≥1 giờ, M2 ≥100 cuộc/≥3 giờ/ba miền/≥20% nhiễu và ASR local theo contract. Văn bản giả lỗi cần review bảo toàn nghĩa trước acceptance.
