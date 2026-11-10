# Contract giao diện, tool và MCP/A2A

Thiết kế đề xuất từ R17–R20, R29–R30. Đề Markdown không cung cấp OpenAPI, JSON Schema hay HTTP path bắt buộc; bảng này là contract logic để triển khai và viết test, không phải mô tả endpoint đang có.

## Giao diện ứng dụng

| Thao tác | Input đề xuất | Output đề xuất | Điều kiện |
|---|---|---|---|
| Mở phiên | channel, identity, thời điểm phiên | session/customer ref, brief hoặc yêu cầu xác nhận | Resolve trước khi đọc memory |
| Gửi lượt | session ref, turn ref, text | reply, tool status, memory changes | Input không trộn nhãn chấm |
| Nhận audio offline | audio, language | transcript, normalized slots, thời gian ASR | ASR local; không đoán text khi lỗi |
| Đóng phiên | session ref | episode/outcome, trạng thái đã lưu | Gọi lại không tạo episode trùng |
| Xem timeline | customer/session ref | tương tác, facts thay đổi, thời gian | Đúng khách, đã che PII |
| Ghi feedback | session/turn ref, type, value | feedback ref | Ít nhất hai loại dùng thực tế |
| Chạy đánh giá | test set, model/config, memory mode | trace, metric table, lỗi | Một lệnh và có baseline |

Các ref là định danh nội bộ, không dùng SĐT thô làm URL/log key. Idempotency cho thao tác ghi là quyết định an toàn đề xuất, không phải API bắt buộc từ đề.

## Tool M1

| Tool | Input logic | Kết quả logic | Validation/lỗi |
|---|---|---|---|
| `crm.get_customer` | SĐT chuẩn hóa | Customer ref, liên hệ đã được phép hoặc not found/ambiguous | Không tự gộp các khách |
| `catalog.search` | Nhu cầu, sản phẩm/bộ lọc | Danh sách SKU, thuộc tính, giá/KM có nguồn | Không có kết quả là trạng thái hợp lệ |
| `inventory.check` | SKU/biến thể | Tồn khả dụng hoặc không xác minh được | Không biến timeout thành “còn hàng” |
| `order.create` | Customer ref, SKU/variant, qty, giá đã lấy từ tool, thông tin giao cần thiết | Order ref và success/error | Không tuyên bố chốt thành công khi tool lỗi |
| Memory read/write qua MCP | Customer/session ref, slot/value hợp lệ | Facts/episodes hoặc trạng thái ghi | Không ghi chỉ thị hay PII vào prompt/log |

Đề nói “≥3 tool” và liệt kê CRM, catalog + inventory, tạo đơn. Thiết kế triển khai đủ cả bốn tên nêu trên để tránh đánh đổi tồn kho lấy số lượng tool tối thiểu. Mọi giá/KM trong tư vấn phải đối chiếu tool; lịch sử báo giá không là nguồn giá mới.

`pricing.get_quote`, `order.status/update`, `schedule.callback` là M2 trong C.2. `handoff.transfer` không phải tên bắt buộc của đề Markdown; M1 phải giải thích và thực hiện bàn giao hữu ích, có thể hiện thực bằng tool này. Không suy ra COD limit, ngày nghỉ, policy version, payment enum hay callback rule cụ thể từ đề vì đề không quy định.

Envelope lỗi đề xuất: mã lỗi, trạng thái `success / rejected / unavailable / indeterminate`, thông báo an toàn và khả năng retry. Không để model suy ra thành công từ việc có request. Với write indeterminate, đối soát trước khi retry. Unknown tool/args sai schema bị chặn trước execution.

## Lựa chọn MCP

Đề xuất hai server M1:

1. `mcp-memory`: đọc working/episodic/profile và ghi theo memory policy; ràng buộc đúng customer/session.
2. `mcp-catalog`: search và inventory; CRM có thể là server thứ ba hoặc adapter nghiệp vụ rõ boundary.

Harness cần bằng chứng discovery/list tools và call tool có kết quả thật, bao gồm memory. Cần mô tả transport và lifecycle server, không chỉ tạo thư mục có tên MCP. Chia sẻ implementation nghiệp vụ trong process là lựa chọn triển khai có thể chấp nhận về kỹ thuật; nếu chỉ expose MCP cho client ngoài còn harness gọi trực tiếp, phải trình bày trung thực và demo server hoạt động, không nói harness dùng transport MCP khi chưa có bằng chứng.

Ca nghiệm thu: mở session → lookup customer → memory read → catalog/inventory → order → memory write; trace nối được request/result, thử thêm một server lỗi và input sai schema. MCP SDK có thể optional khi phát triển nhưng demo C.3 không được coi route bị disable là đã đạt.

## Phương án A2A thay thế

Nếu chọn A2A, cần Router/Orchestrator, Context & Memory Agent và Sales Advisor Agent với nhiệm vụ và state chia sẻ rõ. Message logic gồm task ID, customer/session ref, facts hiệu lực, nhiệm vụ đang giao, kết quả và lý do chuyển. Ví dụ memory agent phát hiện profile đổi, sales phải tư vấn lại theo state mới. Phải chỉ ra tình huống tách agent tốt hơn một agent. Không dùng một chuỗi prompt tuần tự mang ba tên để thay bằng chứng phối hợp. Không cần làm cả MCP và A2A để đạt M1.

## Handoff brief

Đề xuất nội dung: khách/phiên được phép truy cập, nhu cầu, sản phẩm đã tư vấn, giá/KM từng báo có nguồn, blocker, câu hỏi chưa giải quyết, tool đã thử/kết quả, lý do chuyển và việc tiếp theo. Mask PII trong bản gửi model/log; người nhận nghiệp vụ chỉ xem thông tin cần thiết. Chuyển vì cần thẩm quyền hoặc không xử lý an toàn, không chuyển mọi câu không có trong tài liệu (A.3 có ca thành công bằng không gọi tool và nói không biết).
