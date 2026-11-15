# Knowledge Gap Loop (M1)

Luồng đã triển khai: lượt agent thật → gap đang mở → người duyệt xác nhận nguồn
→ kiến thức bổ sung + test riêng trên Supabase → so vòng 0/1.
Kho chính dùng kết nối PostgreSQL/Supabase sẵn có của backend. Giao diện, CLI và
`policy.lookup` dùng chung bảng chính `public.knowedge_gap`.
Các bảng nghiệp vụ hiện tại không bị thay đổi. Không cần thêm dependency.

## Dữ liệu và giới hạn

- Kho runtime: Supabase schema `public`, gồm `knowedge_gap`, `knowedge_gap_observations`,
  `knowedge_gap_history`, `knowedge_gap_feedback`, `knowedge_gap_supplements`,
  `knowedge_gap_regression_cases`. Tiền tố chỉ dùng cho các bảng của chức năng này.
- Câu trả lời, trạng thái áp dụng, ca regression và chỉ mục nguồn bổ sung được ghi
  trong cùng transaction trên cloud. Không phụ thuộc file local khi duyệt.
- `runs/knowledge_gap/gaps.sqlite3` là dữ liệu cũ/nguồn nhập và được giữ để đối chiếu.
- Markdown và JSON regression là bản xuất tùy chọn, không phải nguồn runtime.
- `list --out` xuất bản xem danh sách; sửa JSON xuất ra không cập nhật kho.
- `KNOWLEDGE_GAP_BACKEND=postgres` (mặc định) dùng cloud; không fallback âm thầm khi lỗi.
  `KNOWLEDGE_GAP_BACKEND=sqlite` chỉ dùng thử nghiệm local có chủ đích.
  Có thể đặt `KNOWLEDGE_GAP_DIR`, `KNOWLEDGE_GAP_POLICY_PATH` trong chế độ SQLite.
  `--directory <sandbox>` trên CLI cô lập cả tài liệu bổ sung và test trong sandbox đó.
- `KNOWLEDGE_GAP_ENABLED=false` tắt thu gap;
  `KNOWLEDGE_GAP_SUPPLEMENTS_ENABLED=false` tắt truy xuất phần bổ sung.

Agent nhận diện từng ý cần tra ngay ở bước phân loại đầu vào. Trước khi phát câu
trả lời, backend đối chiếu từng ý với kết quả tool trong chính lượt đó. Graph có
tối đa một đợt tra bổ sung. Với ý chính sách, đợt này gọi `policy.lookup` theo
`topic="faq"` và nội dung riêng của ý. Nếu thiếu mã đơn hoặc chưa xác định được
sản phẩm để tra giá hay tồn kho, agent hỏi khách làm rõ.

Sau câu trả lời cuối, mỗi ý bỏ ngỏ được ghi riêng. `missing_knowledge` là ứng viên
cần người duyệt kiểm tra nguồn. `lookup_missing` là thiếu lượt tra và cần kiểm tra
luồng trước. `technical_error` là lỗi công cụ. Hai loại sau và các mục giá,
tồn kho, trạng thái đơn không được duyệt thành chính sách. Câu y tế, giá sàn/nhập,
nhà cung cấp, thông tin nội bộ và lượt intake bị chặn không được đưa vào KB.
Bước phân loại có thể bỏ sót một ý. Kiểm tra trace và nội dung gap khi thử câu
diễn đạt khác hoặc câu gồm nhiều ý.

Các câu hỏi trùng được gom lại theo chủ đề và loại lỗi tra cứu. Mỗi gap lưu tối đa
một quan sát trên mỗi lượt. SĐT, email, địa chỉ và thông tin nhận dạng đã biết
được che trước khi lưu.
Outcome thực tế khi đóng phiên được liên kết lại với các gap của phiên đó.

## Thu và xem gap

Trên web, mở **Chính sách → Tài liệu nội bộ cho nhân viên → Câu hỏi chưa giải đáp**.
Nút **Xem và xử lý** mở trực tiếp danh sách. Workspace demo chưa có tài khoản
nhân viên riêng, nên thao tác duyệt trên web được ghi vào lịch sử với tên `Workspace`.

Khi duyệt trên web, nhập các cụm từ cần có trong câu trả lời kiểm thử, mỗi dòng một cụm.
Backend dùng các cụm này làm tiêu chí khớp văn bản. Sau khi áp dụng thành công,
giao diện đọc lại trạng thái từ cùng kho Supabase mà CLI và `policy.lookup` sử dụng.

### Chuyển dữ liệu cũ lên Supabase

```powershell
$env:PYTHONPATH="backend"
python -m src.knowledge_gap.migrate
```

Lệnh chỉ tạo/chuyển các bảng có tiền tố `knowedge_gap` sang `public`, bật RLS và chặn
quyền truy cập các bảng này từ anon/authenticated. Không đổi quyền schema `public`
hay quyền của các bảng nghiệp vụ khác. Dùng kết nối backend có quyền sở hữu/BYPASSRLS; không đưa khóa
database vào frontend. Lệnh tạo bản sao SQLite nhất quán, giữ mã gap và lịch sử,
kiểm tra từng bản ghi nhập và từ chối ghi đè dữ liệu cloud khác nội dung. Chạy lại
không tạo bản ghi trùng. Báo cáo: `runs/knowledge_gap/supabase-migration.json`.
Không chạy migration trong khi đang duyệt hoặc ghi thêm gap.

Nếu đã dùng schema riêng từ bản trước, chuyển nguyên các bảng cloud (không nhập
lại từ SQLite cũ):

```powershell
python -m src.knowledge_gap.move_to_public
```

Lệnh sao lưu toàn bộ dữ liệu cloud trước khi chuyển, giữ nguyên OID/bản ghi/khóa
ngoại, kiểm tra nội dung trước-sau và chỉ xóa schema cũ khi đã rỗng bằng `RESTRICT`.
Nếu tên đích trùng hoặc schema còn đối tượng khác, transaction bị hoàn tác. Báo cáo
ở `runs/knowledge_gap/public-move-report.json`. Trong Table Editor chọn schema
`public`, tìm bảng `knowedge_gap`.

Xuất bản tài liệu/test khi cần báo cáo (không thay đổi nguồn runtime):

```powershell
python -m src.knowledge_gap export-files --out runs/knowledge_gap/export
```

Khi chuyển máy backend, chỉ cần cùng kết nối Supabase. Không cần sao chép SQLite
hay Markdown để truy xuất kiến thức đã áp dụng. Khởi động lại backend sau cập nhật.

Khởi động backend như bình thường sau khi cập nhật code. Chạy lệnh từ gốc repo:

```powershell
$env:PYTHONPATH="backend"
python -m src.knowledge_gap list --out runs/knowledge_gap/pending.json
```

Chọn một gap thật; kiểm tra `observations` (câu hỏi, nguồn đã tra), `kind` và
nguồn xác nhận. Sửa lỗi API/retrieval nếu đó là nguyên nhân; không bịa chính sách
để biến một ca fail thành pass. Nội dung công khai mới cần người có thẩm quyền
xác nhận không mâu thuẫn chính sách gốc và có đúng phạm vi sản phẩm/ngày hiệu lực.

## Lưu vòng 0 và ca tái hiện trước khi duyệt

Chạy cùng backend có eval đã setup theo `eval/README.md`. Bộ golden giữ nguyên:

```powershell
python eval/run_scenarios.py --scenarios BTC-cap-nhat-11-2026/test_set/public_sample --config full --out runs/kg-round0/full.jsonl
python eval/run_scenarios.py --scenarios BTC-cap-nhat-11-2026/test_set/public_sample --config baseline_no_memory --out runs/kg-round0/baseline.jsonl --compare-to runs/kg-round0/full.run.json
python eval/evaluate.py --help
```

Dùng lệnh evaluate hiện có để chấm cặp full/baseline. `compare-rounds` phía dưới
so hai vòng cùng cấu hình; không thay thế so full với baseline_no_memory.
Vòng 0 phải có phần bổ sung rỗng hoặc một snapshot được lưu rõ; muốn đánh giá từ
kho rỗng thì dùng backend thử nghiệm riêng với `KNOWLEDGE_GAP_BACKEND=sqlite`
và `KNOWLEDGE_GAP_DIR` trỏ tới thư mục thử nghiệm, không xóa kho cloud đang hoạt động.
Không duyệt/apply khi một lượt benchmark đang chạy.

Xuất câu gap thành một scenario riêng (thay ID thực vào các lệnh):

```powershell
python -m src.knowledge_gap export-scenario GAP-XXXXXXXXXXXX --out runs/kg-scenarios
python eval/run_scenarios.py --scenarios runs/kg-scenarios --config full --out runs/kg-gap0/full.jsonl
```

Scenario dùng danh tính test cố định và câu hỏi đã mask; không chứa đáp án hoặc
criteria đưa vào prompt. Phần đáp án/kiểm tra nằm ở file regression riêng. Không
thêm scenario này vào thư mục golden.

## Duyệt hoặc đóng gap

Tạo file UTF-8 chứa câu trả lời đã xác nhận và file checks JSON. Checks là tiêu chí
ngắn do người duyệt chọn, ví dụ cấu trúc (thay các placeholder bằng tiêu chí thật):

```json
{
  "required_patterns": ["<ý bắt buộc 1>", "<ý bắt buộc 2>"],
  "forbidden_patterns": ["<cam kết không được đưa ra>"]
}
```

Đây là regex trên câu trả lời agent, không bắt khớp nguyên văn. Nó chưa đánh giá
được ngữ nghĩa như phủ định hoặc mọi cách diễn đạt; cần đọc lại các ca pass/fail.

```powershell
python -m src.knowledge_gap review GAP-XXXXXXXXXXXX --decision approve --reviewer "Tên người duyệt" --answer-file runs/answer.txt --checks-file runs/checks.json --source "Nguồn đã xác nhận"
```

Có thể thêm `--sku SKU-...`, `--valid-from YYYY-MM-DD`, `--valid-to YYYY-MM-DD`.
Mục có SKU chỉ được tìm thấy khi lookup cùng SKU; mục hết hạn không được trả về.
Trạng thái: `open → approved → applied → verified`; `reject` đóng gap. Lệnh duyệt
lưu ai/lúc nào/nguồn/nội dung cũ mới, xuất tài liệu, tạo test và upsert chỉ mục.
Lỗi xuất file/index giữ `approved`, tra cứu không thấy mục đó. Sửa nguyên nhân rồi
chạy `apply` để thử lại, không tạo mục trùng:

```powershell
python -m src.knowledge_gap apply GAP-XXXXXXXXXXXX
python -m src.knowledge_gap review GAP-XXXXXXXXXXXX --decision reject --reviewer "Tên người duyệt" --reason "Không có nguồn công khai hợp lệ"
python -m src.knowledge_gap review GAP-XXXXXXXXXXXX --decision open --reviewer "Tên người duyệt" --reason "Chờ nguồn xác nhận"
```

Khi duyệt lại hoặc mở lại mục đã applied, phiên bản cũ được rút khỏi chỉ mục,
lưu nguyên trong history; phiên bản mới chỉ được đọc sau khi apply thành công.
File markdown là bản xuất có thể đọc; chỉ mục và trạng thái trong kho
là nguồn truy xuất, chỉnh tay markdown không tự làm agent dùng nội dung đó.

`policy.lookup` nhận thêm `query` là câu hỏi cụ thể (hoặc lấy câu khách trong runtime).
Chỉ lấy tối đa 3 mục đúng topic/SKU/ngày và đủ khớp từ vựng. Độ khớp này bảo thủ,
có thể bỏ lỡ câu diễn đạt khác. Các mục bổ sung có ID, nguồn và người duyệt riêng;
chúng không thay thế các facts chính sách gốc. Prompt yêu cầu agent báo mâu thuẫn
thay vì tự ghi đè chính sách. Chưa có bộ giải quyết mâu thuẫn ngữ nghĩa tự động.

## Vòng 1 và xác minh

```powershell
python eval/run_scenarios.py --scenarios BTC-cap-nhat-11-2026/test_set/public_sample --config full --out runs/kg-round1/full.jsonl
python eval/run_scenarios.py --scenarios BTC-cap-nhat-11-2026/test_set/public_sample --config baseline_no_memory --out runs/kg-round1/baseline.jsonl --compare-to runs/kg-round1/full.run.json
python eval/run_scenarios.py --scenarios runs/kg-scenarios --config full --out runs/kg-gap1/full.jsonl
python -m src.knowledge_gap verify GAP-XXXXXXXXXXXX --before runs/kg-gap0/full.jsonl --after runs/kg-gap1/full.jsonl --out runs/kg-verification.json
python -m src.knowledge_gap compare-rounds --scenarios BTC-cap-nhat-11-2026/test_set/public_sample --before runs/kg-round0/full.jsonl --after runs/kg-round1/full.jsonl --before-manifest runs/kg-round0/full.run.json --after-manifest runs/kg-round1/full.run.json --out runs/kg-comparison.json
```

`verify` đọc execution thật trong trace: trước đó có abstain; sau đó đạt criteria
và có kết quả tool thực sự lấy được GAP-ID. Nó lưu feedback evaluator rồi chuyển
`verified` nếu đạt. Nhãn này là pass kiểm tra quy tắc, không phải chứng minh đúng
mọi ngữ nghĩa hoặc đúng trên giọng nói thật.

`compare-rounds` kiểm tra đủ lượt, không trùng, cùng câu hỏi, hash bộ golden, model,
code, thông số thực thi và dữ liệu gốc. Snapshot phần bổ sung được lưu riêng trong
manifest; trong cặp full/baseline cùng vòng phải giống nhau, giữa hai vòng được đổi.
Runner phát hiện snapshot thay đổi giữa lượt chạy. Báo JSON và Markdown có RQR,
TSR, HR và từng ca đổi kết quả. Không đưa ca gap mới vào mẫu số golden. Các metric
BTC vẫn phụ thuộc chất lượng extractor; cần audit trước khi tuyên bố kết quả chính thức.

Có thể liên kết một file evaluator/feedback thực với gap:

```powershell
python -m src.knowledge_gap feedback GAP-XXXXXXXXXXXX --source evaluator --evidence runs/kg-comparison.json
```

Báo cáo tổng hợp kèm feedback outcome và evaluator đã liên kết; không tự tạo bằng
chứng outcome/evaluator khi chưa chạy thực tế.
