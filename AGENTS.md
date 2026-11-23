# AGENTS.md — Quy tắc làm việc chung trong SC2026

Áp dụng cho toàn repo và AI hỗ trợ các thành viên. Đọc thêm `AGENTS.md` trong thư mục đang làm nếu có; quy tắc riêng bổ sung cho phạm vi đó. Chỉ thêm file cấp thư mục khi thực sự có quy tắc riêng cần thiết.

## 1. Phạm vi và nguồn chuẩn

- Hoàn thành **M1 trước M2/bonus**. Không tự mở rộng task M1; giữ an toàn và tương thích cho chức năng M2 đã có.
- Nguồn yêu cầu là **`SUDO CODE 2026 - Đề Bài Dự Án Cuối Kì.md` chính thức**, được xác nhận ngày 2026-11-08. Dẫn mục Markdown; PDF chỉ đối chiếu bố cục phụ. Giữ nguyên file đề.
- [Đặc tả yêu cầu](docs/spec/requirements.md) truy vết R01–R36, M201–M209, bonus và điểm mơ hồ S01–S04. Đọc mục liên quan trước khi sửa; thiết kế trong `docs/spec/` là đề xuất, chưa phải stack được duyệt hay bằng chứng implementation.
- `data/DIEU-CHINH-DE.md`, `data/GIAI-DAP-MENTOR.md`, README/schema/eval BTC là **contract bổ sung** cho harness/dataset hiện tại. Khi áp dụng, ghi baseline/phiên bản; không gán thành yêu cầu đề chính thức. Nếu xung đột ảnh hưởng task, nêu nguồn và phạm vi trước khi sửa.
- README và tài liệu kiến trúc/eval mô tả implementation và lệnh hiện tại. Kết luận hiện trạng phải dựa vào code/callers/tests và bằng chứng mới; không lấy review hay snapshot lịch sử thay cho kiểm tra hiện tại.

## 2. Phối hợp trong nhóm

- Mỗi tính năng dùng một branch chung, có thể có nhiều thành viên cùng làm. Thành viên tự tạo và quản lý branch.
- Chia phần việc rõ theo module/file; báo nhóm trước khi sửa phần người khác đang phụ trách. AI nêu phần chồng lấn để thành viên phối hợp, không tự gửi thông báo thay nhóm.
- Trước khi sửa, đọc callers/tests/config liên quan và kiểm tra diff hiện có. Giữ nguyên thay đổi ngoài task; không reset, ghi đè hoặc loại bỏ công việc của người khác. Hỏi khi chỉnh sửa chồng lấn.
- Mọi thay đổi vào nhánh chung của repo phải qua PR và được ít nhất **một thành viên khác review**; người tạo PR không tự duyệt thay người khác. Áp dụng cả code, tài liệu và cấu hình.
- PR tập trung vào tính năng/task, không kèm refactor ngoài phạm vi. Lỗi ngoài phạm vi được ghi nhận để làm task riêng; chỉ sửa ngay nếu trực tiếp ngăn task hiện tại hoàn thành đúng.

## 3. Quyền tự quyết của AI

- AI được đọc, sửa và chạy kiểm tra trong phạm vi task. **Thành viên tự tạo branch, commit, push, tạo PR và merge**; AI bàn giao diff và kết quả kiểm tra.
- Tự quyết chi tiết nhỏ theo pattern hiện có. Hỏi trước khi đổi API/schema, thêm dependency, mở rộng phạm vi hoặc thao tác dữ liệu khó hoàn tác. Nếu hành động cụ thể đã được cho phép trong task, không hỏi lại.
- Khi cần hỏi, nêu lựa chọn cụ thể, tác động và phương án đề xuất. Không coi thiếu thông tin là quyền tự mở rộng yêu cầu.

## 4. Quy tắc kỹ thuật và an toàn

### Kiến trúc và quy ước code

- Đặt logic ở layer sở hữu invariant theo [kiến trúc hiện tại](docs/architecture.md): UI trình bày, API thích nghi HTTP, graph điều phối, tools xử lý nghiệp vụ, memory/services quản lý persistence và dịch vụ ngoài.
- Tái sử dụng helper/pattern và config hiện có; ưu tiên standard library/dependency sẵn. Dependency mới phải cần thiết, được đồng ý và khai báo đúng manifest.
- Tài liệu, comment/docstring và mô tả PR bằng tiếng Việt; identifier bằng tiếng Anh. Giữ jargon và ngôn ngữ phù hợp khi giao tiếp model/khách. Không dịch hàng loạt nội dung cũ ngoài task hoặc sửa tay nội dung do công cụ quản lý.
- Python trong `backend/`, `data_gen/`, `scripts/`, `tests/` (không vendored/generated): PEP 8; `snake_case`, `PascalCase`, `UPPER_SNAKE_CASE`; import chuẩn → bên thứ ba → nội bộ, không wildcard.
- API Python mới/sửa có type hints; schema/model ở boundary, tránh `Any` khi có kiểu phù hợp. Bắt lỗi cụ thể; bắt rộng chỉ ở boundary xử lý an toàn. Runtime dùng logging, không `print`; không log raw PII/secret.
- Validate tại trust boundary; mask trước persistence/trace/model ngoài. Script có entry point, không side effect khi import; tách source/generated/output. Quy ước frontend theo pattern hiện có trong `frontend/src`.

### Dữ liệu và nghiệp vụ

Các quy tắc dưới đây là quy ước repo/contract bổ sung, không mặc nhiên là yêu cầu của đề chính thức:

- `data/` **read-only**. Không sửa nguồn BTC hoặc sửa tay scenario đã sinh để tăng điểm; sửa nguồn sinh/brief/prompt/code rồi sinh lại. Giữ grading fields ngoài prompt.
- Giá/KM/tồn/COD/ngày giao/callback lấy từ tool, model không tự tính/nhớ. Đối chiếu `data/eval_btc/mock_tools.py` và policy/schema tương ứng.
- Dữ liệu phụ thuộc thời gian dùng `call_date`/`on`, không dùng ngày hệ thống. Không áp mốc fixture mặc định `2026-10-15` cho mọi cuộc; dùng ngày từng call.
- Không lộ giá nhập/nhà cung cấp/giá sàn (`_internal_price_floor_vnd`, tài liệu nội bộ), KM chưa bắt đầu hoặc PII khách khác. Không tự giảm giá/cam kết ngoài policy hoặc bình luận giá đối thủ theo contract hiện có. Trung thực về AI.
- Thiếu thông tin thì nói chưa biết và ghi gap nếu loop có; không mặc định chuyển máy. Handoff khi cần thẩm quyền/an toàn, khách yêu cầu người hoặc lỗi ngăn xử lý; brief nêu việc đã làm/cần làm và che PII phù hợp.
- Che PII trong log/trước model ngoài. Audio khách thật phải được ẩn danh và có đồng ý. Không đưa `.env`, key, PII thật, `*.db`, `runs/`, cache/output nhạy cảm vào commit; không đọc/in secret để viết tài liệu hoặc debug thông thường.
- Eval cô lập theo run/config/scenario; không reset bảng ứng dụng. Write chưa rõ đã commit không được retry mù hoặc đổi logical key để gọi lại. Ghi request xóa chưa có nghĩa dữ liệu đã được xóa hoàn tất.

### Bằng chứng và đánh giá

- Không fine-tune. Full/baseline cùng test/model/tham số, chỉ khác memory xuyên phiên; công bố provider fallback thực dùng. Không dùng fake planner/synthetic trace để báo metric hệ thống.
- Đúng schema, execution completed và task success là ba kết luận khác nhau. `qualified_for_metrics=false` hoặc extractor chưa audit chưa đủ công nhận metric nghiệm thu.
- Chỉ báo số liệu từ execution thật; ghi rõ phạm vi, cấu hình, phần provisional/chưa chạy. Có code/test file chưa chạy không chứng minh đạt KPI; prompt instruction chưa bảo đảm output; khai báo route MCP chưa chứng minh server chạy hay graph dùng transport MCP; metric ASR chỉ đại diện engine/config thực sự được đo.
- Không đếm brief/customer turns/mục tiêu config thành transcript accepted; mẫu ASR không thay quota audio. Đối chiếu quota, ngưỡng và vòng 0/1 trong đặc tả; không tự thêm ngưỡng CCR/WER hoặc quy đổi số dòng hoàn thành thành điểm BTC.

## 5. Kiểm tra và bàn giao

Chạy kiểm tra theo phạm vi thay đổi, không bắt buộc chạy toàn bộ hệ thống cho mọi PR:

| Thay đổi | Kiểm tra cần thực hiện |
|---|---|
| Code nghiệp vụ | Pytest phù hợp và ca tái hiện; unit tests dùng fixture/mock, không service thật. Đọc [hướng dẫn kiểm thử](README.md#kiểm-thử); chọn test liên quan thay vì mặc định chạy toàn bộ. |
| Frontend | Lint/typecheck phù hợp công cụ hiện có; kiểm tra giao diện khi ảnh hưởng UI. Hiện `frontend/package.json` chưa có script lint/typecheck riêng: nêu giới hạn, không báo đã chạy lệnh không tồn tại. |
| Eval/KPI | Theo [eval/README.md](eval/README.md), dùng runner `eval/run_scenarios.py` và benchmark thật để chứng minh KPI. `seed_history` có nội dung hiện unsupported; nêu giới hạn khi gặp. |
| Chỉ tài liệu | Kiểm nguồn, số liệu, liên kết và diff; không cần API có phí, reset DB hay build frontend. |

- PR/bàn giao nêu: thay đổi gì và vì sao; lệnh kiểm tra cùng kết quả; phần chưa kiểm tra và rủi ro còn lại. Mô tả PR bằng tiếng Việt.
- Không báo toàn bộ pytest xanh từ subset. Nếu không chạy được kiểm tra phù hợp, ghi rõ lý do và phần chưa xác minh.
- Khi thay đổi hành vi/lệnh, cập nhật tài liệu liên quan. Bằng chứng tiến độ/owner/run đặt trong tracker; không chép snapshot hay checklist nghiệm thu vào file này.

## 6. Bản đồ tài liệu

| Cần tra cứu | Nguồn |
|---|---|
| Setup, chạy local/Docker, kiểm thử | [README.md](README.md) |
| Yêu cầu, quota M1/M2/bonus, điểm mơ hồ | [docs/spec/README.md](docs/spec/README.md), [requirements.md](docs/spec/requirements.md) |
| Kiến trúc, ownership và graph hiện tại | [architecture.md](docs/architecture.md), [graph_flow.md](docs/graph_flow.md) |
| Database và pipeline dữ liệu | [database/schema.md](docs/database/schema.md), [data_gen/README.md](data_gen/README.md) |
| Runner, isolation, trace và báo cáo eval | [eval/README.md](eval/README.md) |
| Checklist nghiệm thu M1 | [m1-todo.md](docs/m1-todo.md) |

Checklist có ngày cập nhật riêng. Đọc lại bằng chứng trong eval trước khi kết luận hiện trạng hoặc đánh dấu hoàn tất M1.
