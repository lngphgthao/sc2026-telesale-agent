# Dataset M1: năm bước cho người làm

**Chọn case → Điền brief → Kiểm tra → Sinh → Duyệt.**

Đọc [hướng dẫn thao tác](docs/HUMAN_WORKFLOW.md) một lần. Khi làm từng case, dùng [danh mục case](docs/CASE_CATALOG.md) và phiếu Markdown từ `check`.

Reviewer mở [bảng tiến độ review](../generated/scenario-dataset/reports/REVIEW_TRACKER.md).
Chạy `python -m data_gen status` để tạo hoặc cập nhật bảng. Mỗi dòng ghi trạng thái
brief, scenario và transcript từng call, kèm link file và việc tiếp theo.
Bảng quyết định phía dưới ghi thời gian UTC+7 và bằng chứng của lần review gần nhất.
Các lệnh `draft`, `check`, `generate`, `review` cũng cập nhật bảng trong output đang dùng.
Sau khi sửa nguồn bằng editor hoặc sinh transcript bằng lệnh riêng, chạy lại `status`.

## Policy và fact pack offline

Metadata cho 99 mục BTC ở `policy_catalog.json`. Fact pack giữ evidence công khai,
ngữ cảnh ngày, nguồn từng quyền lợi và discrepancy. Oracle nghiệp vụ lấy từ mock BTC
với trạng thái riêng cho mỗi scenario, giữ lịch sử giữa các call.

```powershell
python -m data_gen.policy_audit
```

Brief nguồn duy nhất ở `data_gen/briefs/`. Lệnh đọc trực tiếp nguồn này, sinh lại
`generated/scenario-dataset/fact_packs/` và báo cáo `reports/POLICY_AUDIT.md` cùng JSON.
Fact pack là dữ liệu sinh, cần cập nhật bằng audit sau khi sửa brief. Report liên kết
trực tiếp brief nguồn, không tạo bản sao brief trong output. Reviewer xem blocker,
căn cứ phiên bản và nguồn mâu thuẫn trước khi sinh scenario/transcript API thật.
Audit giữ lịch sử duyệt thiết kế và bảo vệ artifact đã review. Lệnh chạy bằng mock offline.

Policy chung dùng ngày cuộc gọi. Khi hỏi quyền lợi giao dịch cũ, khai báo
`calls[].policy_context` với `source=crm_order` và mã đơn có trong CRM, hoặc
`source=scenario_fixture` cho giao dịch giả lập đã được người thiết kế xác định.
`purchase_date` trong lời khách được giữ là lời khai chưa xác minh. Card phân biệt
ngữ cảnh giao dịch cũ với đơn mua mới trong cùng call.

## Bắt đầu

Chạy từ repo root trong PowerShell bằng Python đã cài dependencies dự án:

```powershell
python -m data_gen status
python -m data_gen draft --case H02 --id SC-105
# Điền TODO trong data_gen/briefs/SC-105.json từ nguồn BTC.
python -m data_gen check --id SC-105
python -m data_gen review --id SC-105 --stage design
python -m data_gen generate --id SC-105
python -m data_gen check --id SC-105
python -m data_gen review --id SC-105 --stage scenario
```

SC-105 là ví dụ ID; nếu đã có, chọn ID chưa dùng. Reviewer phải là người thật đang đọc phiếu; không để AI tự trả lời checklist hoặc tự ghi accepted.

## Năm lệnh

| Lệnh       | Công dụng                                                             |
| ---------- | --------------------------------------------------------------------- |
| `draft`    | Tạo khung TODO, không đoán khách, SKU, outcome hoặc ghi đè            |
| `check`    | Kiểm tra và xuất `generated/scenario-dataset/reports/cards/SC-NNN.md` |
| `generate` | Sinh từ design đã duyệt, tối đa 5 scenario/batch, giữ tiến độ khi lỗi |
| `review`   | Checklist và bằng chứng của người duyệt, quyết định theo hash         |
| `status`   | Trạng thái, coverage thật và lệnh tiếp theo                           |

Brief trong `data_gen/briefs/` là nguồn thiết kế duy nhất, được quản lý bằng Git. Không dùng matrix CSV làm nguồn nhập song song. Output dưới `generated/scenario-dataset/`, không commit. Nguồn BTC `data/` chỉ đọc. Không sửa scenario output để làm pass.

## Không cộng lẫn ba loại dữ liệu

- C.1: transcript khách + agent đã được người duyệt; audio phải có file thật đã xác minh.
- C.4: scenario khách-only + oracle, chạy agent thật để chấm. Lời agent sinh sẵn không chứng minh runtime.
- ASR: audio thật + ground truth, chạy ASR local. Văn bản giả lỗi không phải ASR đo thực tế.

Lint-pass, API sinh thành công và dry-run đều chưa phải accepted.

## Tài liệu và kiểm tra

- [Quy trình, field, review, lỗi và chặng audio/ASR](docs/HUMAN_WORKFLOW.md).
- [31 phiếu case: field/value, ví dụ, checklist và cách sửa](docs/CASE_CATALOG.md); [bảng tóm tắt viết tay](docs/CASE_CATALOG_SUMMARY.md) để giao việc và review nhanh.
- [Hai version dataset cũ mỗi loại được giữ lại](../generated/scenario-dataset/archive/legacy-datasets/README.md), chỉ để tham khảo, không tính corpus hiện hành.

```powershell
python -m pytest data_gen/tests -q -p no:cacheprovider --basetemp generated/scenario-dataset/reports/pytest_tmp
python -m data_gen.generation.handbook --check
```

Pilot chỉ text. Audio/ASR, đủ corpus M1 và C.4 freeze là chặng sau.
