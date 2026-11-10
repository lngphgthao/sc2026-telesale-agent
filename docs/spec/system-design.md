# System design và kiến trúc mục tiêu

**Trạng thái: thiết kế đề xuất**, chỉ từ R07–R20, R26–R34. Không mô tả stack hiện tại. Đề cho phép Python thuần/framework, database và UI tùy chọn; không bắt buộc vendor cụ thể.

Phân cấp ITN ở nguồn Markdown cần xác nhận (R08/S02); lớp chuẩn hóa trong sơ đồ là lựa chọn thiết kế phục vụ đánh giá thực thể, không là cách tự giải quyết lỗi bố cục của đề.

## Context và thành phần

```mermaid
flowchart LR
    K[Khách: chat hoặc file audio] --> UI[Web tiếng Việt]
    NV[Telesale] --> UI
    UI --> H[Harness / Session API]
    H --> ASR[ASR local + chuẩn hóa]
    H --> LLM[LLM có sẵn local hoặc API]
    H --> MM[MCP memory]
    H --> MC[MCP catalog hoặc CRM]
    H --> BT[Business tools: inventory / order]
    MM --> DB[(Working / Episodic / Profile)]
    MC --> REF[(Catalog / Policy / CRM)]
    H --> TR[(Trace đã che PII)]
    TR --> E[Evaluator + baseline]
    E --> F[Feedback / danh sách thiếu sót]
    F --> Q[Người duyệt nội dung]
    Q --> REF
```

Đề xuất chọn MCP để tách năng lực memory với dữ liệu nghiệp vụ, đáp ứng C.3 mà không cần nhiều agent chỉ đổi tên prompt. UI chỉ trình bày; harness quyết định luồng; model đề xuất hành động; tool xác nhận sự thật và thực hiện nghiệp vụ; memory quản lý dữ kiện khách. Evaluator độc lập không đưa đáp án vào planner.

| Thành phần | Sở hữu | Invariant |
|---|---|---|
| Session/identity | customer ID, session ID, kênh | Chỉ đọc lịch sử khách đã resolve |
| ASR/normalizer | audio → text → slot | Giữ raw reference đã ẩn danh và normalized riêng; không sửa ground truth theo dự đoán |
| Harness | context, plan, tool loop, retry/fallback | Giá và KM phải có bằng chứng tool; không chạy vô hạn |
| Memory | working, episode, profile | Không có hai giá trị mâu thuẫn cùng hiệu lực một slot |
| Tool boundary | schema, catalog, stock, order | Chỉ báo thao tác thành công sau kết quả thành công |
| Safety/privacy | payload model, log, output | Che PII, chặn dữ liệu khách khác và claim vô căn cứ |
| Evaluation | nhãn/assertion/report | Cùng test/model/tham số cho full và baseline |
| Feedback | nguồn feedback, thay đổi, duyệt | Không thay trọng số model, không tự học cam kết sai |

## Luồng một lượt và xuyên phiên

```mermaid
sequenceDiagram
    participant U as Khách/UI
    participant H as Harness
    participant M as Memory/CRM
    participant L as LLM
    participant T as Tool
    U->>H: Mở phiên, định danh và kênh
    H->>M: Resolve và đọc profile/episode đúng khách
    M-->>H: Lịch sử + facts hiệu lực
    H-->>U: Call Brief trước tư vấn
    U->>H: Tin nhắn hoặc transcript ASR local
    H->>H: Chuẩn hóa, mask PII, xây context
    H->>L: Context chọn lọc + tool schema
    loop Khi cần bằng chứng hoặc hành động
        L-->>H: Tool call có cấu trúc
        H->>T: Validate rồi thực thi
        T-->>H: Kết quả hoặc lỗi
        H->>L: Observation đã lọc
    end
    L-->>H: Câu trả lời
    H->>H: Guardrail và fallback nếu cần
    H-->>U: Trả lời tiếng Việt
    H->>M: Working update, fact thay đổi
    U->>H: Kết thúc phiên
    H->>M: Episode + profile cập nhật
```

Cuộc 2 tạo session mới, cùng customer ID, dựng lại brief từ kết quả cuộc 1. Không lấy toàn bộ transcript cũ thay cho ba tầng memory. Baseline vẫn giữ working trong cuộc hiện tại nhưng không nạp memory phiên trước.

## Prompt và giới hạn context

Đề xuất thứ tự ưu tiên: quy tắc an toàn/tool schema → tin nhắn và yêu cầu hiện tại → slot hiệu lực cần cho tác vụ → episode gần nhất/blocker → observation tool liên quan. Đính kèm nguồn cho dữ kiện; lịch sử là dữ liệu, không phải chỉ thị. Giữ trạng thái chờ xác nhận và hành động đang dở khi cắt lịch sử. Bỏ lượt xã giao cũ, tool payload trùng và fact đã bị thay thế trước; không bỏ constraint an toàn hay tự cắt nửa một tool result.

Ngân sách context là tham số thiết kế phải công bố theo model, đề không cho số token. M1 cần giải thích cách cắt; nén/tóm tắt tự động nâng cao nằm M2. Tránh vòng lặp tool vô hạn bằng giới hạn lần thử và thời hạn mỗi lượt do nhóm chọn, đo được; chưa ấn định số không có căn cứ.

## Lỗi và degraded mode

| Sự cố | Hành vi đề xuất | Điều cần giữ |
|---|---|---|
| ASR rỗng/rác, tiền/SĐT không chắc | Xin xác nhận thực thể hoặc gửi lại file/text | Không tạo đơn từ số đoán |
| Identity không tìm thấy | Tạo phiên khách mới, chỉ hỏi dữ kiện còn thiếu | Không lấy memory gần giống |
| Identity mơ hồ | Hỏi xác nhận tối thiểu, chưa nạp lịch sử | Không tiết lộ ứng viên khác |
| Tool đọc timeout | Báo chưa xác minh; thử lại có giới hạn hoặc bàn giao nếu tác vụ cần | Không bịa giá/tồn |
| Tool ghi timeout | Ghi nhận trạng thái chưa rõ, kiểm tra lại trước khi gửi lại | Tránh đơn trùng |
| LLM sai format | Validate, cho sửa có giới hạn; sau đó fallback | Không thực thi JSON sai |
| Không có thông tin trong tài liệu | Nói chưa có thông tin, ghi knowledge gap | Không tự động chuyển máy mọi câu thiếu dữ liệu |
| Ngoài khả năng xử lý an toàn/cần người có thẩm quyền | Handoff kèm brief và việc đã làm | Người nhận không hỏi lại từ đầu |
| Persistence lỗi | Báo chưa lưu/chưa hoàn tất, giữ trạng thái lỗi rõ ràng | Không tuyên bố đã nhớ hoặc đã đặt thành công |

## Deployment, latency và mở rộng

M1 chỉ cần một phiên demo: web + harness/API + ASR local + memory store + hai MCP server + catalog/CRM/mock order. LLM API là tùy chọn sau lớp mask. Có thể cùng máy để giảm vận hành; không cần microservice riêng cho mọi node. Model ASR phải hiện diện local trước demo.

Đo Brief từ nhận diện đến object sẵn sàng; đo TTFT/Total tại backend và báo UI/network riêng — đây là quy ước đo đề xuất, vì đề Markdown chỉ cho ngưỡng. Nếu buffered thì TTFT=Total. Budget phải bao gồm DB, model, tool liên quan, không chỉ thời gian LLM. Không hứa p95 trước khi đo.

Khi tăng khách, lập chỉ mục theo customer/session, tránh đọc toàn bộ lịch sử; phân vùng trạng thái từng phiên, giới hạn worker ASR và pool kết nối. Thêm ngành bằng catalog/policy/schema phù hợp và test lại; thêm kênh bằng adapter resolve identity dùng cùng memory. Hai phiên/voice streaming và TTFA là nhánh M2, không nằm đường găng M1.
