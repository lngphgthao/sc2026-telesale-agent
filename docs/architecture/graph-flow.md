# Luồng xử lý hội thoại của graph

Đối chiếu ngày **2026-11-10**, branch `fix/graph`, HEAD `f170ae9`. Tài liệu mô tả code hiện tại cho thành viên phát triển, kiểm thử và demo. Phạm vi yêu cầu liên quan là mục C.1–C.2 của đề bài. Các giới hạn phát hiện khi review được ghi ở mục 10.

Cập nhật **2026-11-26** (branch `feat/new_graph`): mục 3 (sơ đồ node) và mục 3.1 (tên theo harness, gateway, dispatcher, fast ack) đã đối chiếu lại với code. Các mục còn lại **chưa** đối chiếu lại. Bản cập nhật P0 trong working tree bổ sung cổng phát sau kiểm duyệt và timing protocol v2.

## 1. Những khái niệm cần biết

| Khái niệm | Ý nghĩa trong hệ thống |
|---|---|
| Session / phiên | Một cuộc trao đổi, có thể gồm nhiều lượt khách và trợ lý |
| Turn / lượt | Một tin khách gửi cùng quá trình xử lý và phản hồi tương ứng |
| Node | Một bước xử lý trong LangGraph, đọc state và trả phần state cần cập nhật |
| State | Dữ liệu chung của graph, gồm hội thoại, danh tính, brief, context và trạng thái xử lý |
| Planner | Model chọn câu trả lời hoặc tool cần gọi cùng tham số |
| Tool | Hàm nghiệp vụ như tra sản phẩm, báo giá, tạo đơn, ghi bộ nhớ |
| Call Brief | Bản tóm tắt giúp trợ lý tiếp nối đúng khách và đúng nhu cầu |
| Evidence | Kết quả tool có nguồn, thời điểm và điều kiện dùng lại |
| Handoff | Tạo yêu cầu để nhân viên tiếp tục xử lý |

Một lượt thông thường đi qua tiếp nhận → chuẩn hóa → nhận diện → tạo brief → lập kế hoạch → gọi tool nếu cần → kiểm tra đầu ra → lưu lượt. Khi thiếu danh tính, graph hỏi bổ sung rồi kết thúc lượt để chờ khách trả lời. Khi đóng phiên, backend tổng hợp episode và cập nhật profile.

Sau đánh giá coverage P1, nhánh giá/tồn kho có cấu trúc được gỡ khỏi graph. `plan_step` dùng model để chọn tool và viết phản hồi. `output_guardrail` review bằng model trước khi phát nội dung. Evidence vẫn được kiểm tra freshness và dùng lại theo session/customer/ngày/điều kiện ở layer hiện có.

`catalog.search` không dùng reranker. Kết quả giữ thứ tự RRF của hybrid search (dense Gemini + sparse BM25S), được hydrate và lọc bằng dữ liệu Supabase, rồi lấy tối đa 5 sản phẩm.

## 2. Từ HTTP request đến graph

Web gọi API phiên qua Next.js proxy. Telegram worker cũng dùng API phiên. Router chuẩn bị request, còn `graph_runner.py` khôi phục dữ liệu và chạy graph. API chat tương thích cũ cũng gọi `invoke_customer_turn`.

```mermaid
sequenceDiagram
    participant C as Web hoặc Telegram
    participant A as FastAPI router
    participant R as graph_runner
    participant M as Bộ nhớ phiên
    participant G as chat_graph
    C->>A: Gửi tin nhắn và session_id
    A->>R: invoke_customer_turn
    R->>M: Xác nhận phiên, cấp turn_id, kiểm replay
    M-->>R: Phiên và kết quả đã có nếu được replay
    alt Lượt đã hoàn tất và được replay
        R-->>A: Trả lại phản hồi đã lưu
    else Lượt cần thực thi
        R->>R: Lấy live state hoặc dựng lại lịch sử từ DB
        R->>G: Chạy graph với state ban đầu
        G->>M: persist_turn
        G-->>R: State cuối lượt
        R->>R: Lưu live state, cập nhật trạng thái execution
        R-->>A: Phản hồi, brief và thông tin lượt
    end
    A-->>C: JSON hoặc các sự kiện SSE
```

Các bước chuẩn bị cần chú ý trong [graph_runner.py](../../apps/api/src/vectoriis/api/routers/graph_runner.py).

1. Xác nhận hoặc tạo session và cấp `turn_id`. Với lượt đủ điều kiện, durable execution record kiểm tra fingerprint để phát lại kết quả đã hoàn tất và ngăn thực thi lặp.
2. Ưu tiên live state trong process. Nếu thiếu, đọc tối đa 20 event của phiên để dựng lại hội thoại, identity, context và evidence. Dòng được đặt trước cho lượt hiện tại được loại khỏi lịch sử.
3. Tạo `TurnRuntime` cho request, chứa vault PII, cache tool, deadline, callback phát câu trả lời và số liệu thực thi.
4. Chạy `chat_graph().stream(...)`, nhận cập nhật state và debug event. Brief có thể được gửi qua callback trong quá trình này.
5. Lưu live state và kết quả execution. Nếu `session_ended=True`, backend có thể lên lịch đóng phiên nền sau graph.

**Đường chat hiện tại dùng `chat_graph()` được compile với `checkpointer=None`.** Lịch sử được khôi phục từ live state hoặc các lượt đã lưu trong DB. `GraphRuntime` có khả năng cài PostgreSQL checkpointer riêng và được khởi tạo ở startup, nhưng việc cài đó chưa chứng minh request chat đi qua checkpoint.

## 3. Sơ đồ node và các nhánh

Tên trong sơ đồ khớp với node đăng ký ở [builder.py](../../apps/api/src/vectoriis/agent/builder.py). Nhãn trên mũi tên mô tả quyết định của hàm routing.

```mermaid
flowchart TD
    S([Request]) --> GW[Gateway ở API: rate limit, chống gửi trùng, nhãn PII]
    GW --> IG[input_guardrail]
    IG -->|Tiếp tục nghiệp vụ| NI[normalize_input]
    IG -->|Y tế hoặc yêu cầu gặp người| HH[handoff_to_human]
    IG -->|Đã trả lời trực tiếp| FR[finalize_reply]
    NI --> RI[resolve_identity]
    RI -->|Cần hỏi thêm| QI[request_identity]
    RI -->|Đủ điều kiện tạo brief| CB[build_call_brief]
    RI -->|Lỗi CRM hoặc xung đột quá số lần hỏi| HH
    QI --> FR
    CB -->|Vẫn thiếu identity và còn lượt hỏi| QI
    CB -->|Được phép lập kế hoạch| DP[dispatch]
    DP --> PF[prefetch]
    PF --> P[plan_step]
    P -->|Có tool_calls| VT[validate_tool_calls]
    VT --> T[tools]
    T --> P
    P -->|Có câu trả lời| OG[output_guardrail]
    OG -->|Hợp lệ| FR
    OG -->|Thiếu tra cứu| VT
    OG -->|Cần sửa| RT[retry_node]
    OG -->|Hết ngân sách hoặc không review được| SF[safe_fallback]
    RT -->|Còn lượt sửa| P
    RT -->|Cần người| HH
    RT -->|Còn lại| SF
    HH --> FR
    SF --> FR
    FR --> PT[persist_turn]
    PT --> E([Kết thúc lượt])
```

`persist_call_node` được gọi ở bước đóng phiên riêng. Node `refresh_call_brief` còn đăng ký trong `build_graph` nhưng không có cạnh nào dẫn tới.

### 3.1 Tên theo harness và các phần mới

| Tên trong kế hoạch harness | Code hiện tại |
|---|---|
| Gateway | [api/gateway/](../../apps/api/src/vectoriis/api/gateway): `rate_limit`, `dedup`, `pii_tagging`, gọi từ router chat/sessions. Chưa có xác thực người dùng cuối |
| Intake Router | `input_guardrail`: luật deterministic trước, model sau |
| Planner Dispatcher | node `dispatch`, [router.py](../../apps/api/src/vectoriis/agent/router.py). **Shadow mode**: chỉ ghi `planner_route`, `plan_step` vẫn là planner duy nhất với toàn bộ tool |
| Retrieval Gate | `lookup_gate.py` và node `prefetch` |
| Policy Guardrail | `tool_gates.py` cùng `tools/shared_rules.py` |
| Tool Deduplication | `evidence.py` |
| Output Guardrail, Human Handoff | `output_guardrail`, `handoff_to_human` |

**Gateway.** `/api/chat` và `/api/sessions/{id}/turns` trả `429` kèm `Retry-After` khi vượt hạn mức theo phiên, khách hoặc IP; request eval có token hợp lệ được miễn. Bộ đếm nằm trong bộ nhớ của từng process, và IP là của proxy hoặc worker Telegram chứ không phải của khách cuối. Cùng nội dung gửi lại trong cùng phiên khi lượt đầu còn chạy (trong `GATEWAY_DEBOUNCE_SECONDS`): `/api/chat` không có khóa idempotency trả chung một kết quả, API lượt trả `409 TURN_IN_PROGRESS`. Gateway không sửa payload; access log của uvicorn được che PII.

**Dispatcher.** Chọn `care` (khiếu nại, đổi trả, bảo hành, phản đối, hẹn gọi lại), `order` (chốt, giao hàng, đơn còn thiếu thông tin) hoặc `consultation` (mặc định). Quyết định nằm ở state, log `[GATE]` và `eval_evidence.router_decision`. Đo lệch bằng `python -m vectoriis_eval.router_report <trace.jsonl>`; nhãn tham chiếu suy từ tool đã chạy nên chỉ là ước lượng.

**Fast Ack.** Trong cùng node, nếu lượt là `order` hoặc có câu hỏi cần tra, SSE phát một câu template bằng sự kiện `ack` riêng (không phải `delta`/`token`, không vào transcript, trace hay guardrail). `eval_evidence.ack_ms` đo riêng với TTFT. Tắt bằng `FAST_ACK_ENABLED=false`.

**Xung đột fact.** Khi giá trị mới khác giá trị đang có, cả hai version được giữ; lịch sử fact và `memory-events` gắn `conflict: true`.

## 4. Mỗi bước làm gì

| Bước | Việc chính | Kết quả chuyển tiếp |
|---|---|---|
| `input_guardrail` | Model phân loại tin nhắn thành sáu action | Tiếp tục, handoff hoặc phản hồi trực tiếp |
| `normalize_input` | Chuẩn hóa khoảng trắng, teencode và một số cách viết tiền, giữ bản gốc | `customer_info` và `current_call_context` |
| `resolve_identity` | Tra CRM hoặc dùng danh tính đã xác minh, phát hiện thay đổi người liên hệ | `customer_id`, `identity_status`, trường còn thiếu |
| `request_identity` | Hỏi tên/SĐT còn thiếu, giữ nhu cầu ban đầu trong `pending_need` | Tăng số lần hỏi, lưu lượt để chờ khách |
| `build_call_brief` | Tổng hợp lịch sử trong phiên, profile và episode trước | Brief, nguồn memory, dữ liệu lịch sử để đối chiếu |
| `plan_step` | Dựng prompt và gọi model chọn tool hoặc viết câu trả lời tiếng Việt | `AIMessage` có `tool_calls` hoặc nội dung phản hồi |
| `validate_tool_calls` | Ghi nhận tool không thuộc danh sách đăng ký | Danh sách lỗi để theo dõi |
| `tools` | Kiểm tham số và điều kiện thực thi, gọi tool, trả `ToolMessage` | Planner đọc kết quả và quyết định bước tiếp |
| `output_guardrail` | Kiểm câu trả lời và review với bằng chứng tool | `output_valid` và lý do cần sửa |
| `retry_node` | Tăng `retry_count` | Planner sửa lại hoặc dừng theo routing |
| `refresh_call_brief` | Cập nhật brief từ slot/tool của lượt hiện tại | Brief mới để lưu và tiếp nối |
| `handoff_to_human` | Tạo brief bàn giao và gửi yêu cầu tới tool | Trạng thái bàn giao hoặc thông báo thiếu SĐT |
| `safe_fallback` | Trả câu ghi nhận ngắn khi không tạo được đầu ra đạt kiểm tra | Lưu lượt và dừng |
| `finalize_reply` | Kiểm nguồn phản hồi, thay ứng viên chưa duyệt bằng fallback trước khi lưu | Phản hồi được phép lưu/phát |
| `persist_turn` | Lưu transcript, identity, tool activity, brief/context/evidence và status | Hoàn tất lượt |

`validate_tool_calls` chỉ kiểm tên tool đã biết. Validation schema, quyền sở hữu, ngày nghiệp vụ và các điều kiện ghi nằm trong `invoke_checked`, tool và persistence tương ứng.

## 5. Nhận diện khách và hỏi bổ sung

`MAX_IDENTITY_ATTEMPTS` hiện bằng **3**. Mỗi lần chạy `request_identity` tăng bộ đếm một lần và kết thúc lượt. Câu trả lời tiếp theo của khách bắt đầu lượt mới, rồi đi qua nhận diện lần nữa.

| Tình huống | Hành vi hiện tại |
|---|---|
| Có `customer_id` đã xác minh, không có dấu hiệu đổi người | Dùng tiếp identity, bổ sung SĐT/tên/xưng hô đã lưu khi cần |
| Chưa có SĐT nhưng có Zalo/Facebook ID | Thử tra CRM theo ID kênh trước |
| Thiếu hoặc sai thông tin | Hỏi trường còn thiếu và giữ `pending_need` |
| Nhiều hồ sơ cùng SĐT hoặc khách đổi tên/SĐT | Xác minh lại, xóa brief/context kế thừa của người trước |
| `ambiguous` hoặc `identity_conflict` kéo dài tới giới hạn | Chuyển sang nhánh handoff |
| `system_error` từ CRM | Chuyển sang nhánh handoff |
| Các trạng thái thiếu identity khác đã hết số lần hỏi | Cho planner chạy ở guest mode với quyền tool hạn chế |

Trong guest mode, `invoke_checked` chỉ cho qua nhóm `catalog.search`, `inventory.check`, `policy.lookup` và `handoff.transfer`. Các tool còn lại trả `identity_required`. Bản thân handoff vẫn cần SĐT hợp lệ trước khi gửi được yêu cầu.

Code nhận diện nằm ở [input_nodes.py](../../apps/api/src/vectoriis/agent/nodes/input_nodes.py). Các quyết định nhánh nằm ở `route_after_identity` và `route_after_call_brief` trong builder.

## 6. State, brief và bộ nhớ

| Dữ liệu | Dùng để làm gì | Vòng đời |
|---|---|---|
| `messages` | Tin khách, phản hồi model và kết quả tool | Tích lũy trong phiên qua reducer `add_messages` |
| `customer_info` / `customer_id` | Danh tính và thông tin kênh | Được resolve, kiểm tra và lưu snapshot |
| `current_call_context` | Lời khách hiện tại, slot, xác nhận và thông tin lựa chọn | Mang qua các lượt trong cùng phiên |
| `historical_call_brief` | Giữ góc nhìn lịch sử riêng với thông tin hiện tại | Được nạp/khôi phục theo phiên |
| `call_brief` | Góc nhìn tóm tắt dùng cho planner và UI | Tạo trước planning, cập nhật sau trả lời |
| `tool_evidence` | Kết quả nghiệp vụ có điều kiện tái sử dụng | Lưu cùng lượt và kiểm lại freshness |
| `TurnRuntime` | Vault, cache, callback, ngân sách và số liệu request | Gắn request bằng `ContextVar` |

Ba lớp memory phục vụ các thời điểm khác nhau.

- **Working memory** lưu từng lượt và hoạt động tool để khôi phục cuộc trao đổi đang mở.
- **Episodic memory** lưu tổng kết phiên đã đóng, sản phẩm đã tư vấn, kết quả và bước tiếp theo.
- **Profile memory** lưu fact có nguồn từ khách để dùng ở phiên sau, theo chính sách cập nhật/xóa/expiry của store.

`build_call_brief` ưu tiên brief hợp lệ của cùng phiên, rồi snapshot có sẵn, sau đó đọc profile và tối đa năm episode gần nhất. Một số lần đọc profile/episode được chạy song song. Brief có thông tin nguồn, trạng thái memory và cảnh báo khi chỉ tải được một phần. Giá/tồn của sản phẩm đã tư vấn có bước xác minh hiện tại khi dựng brief. `refresh_call_brief` chỉ cập nhật từ state hiện có.

`update_context` hiện giữ và chuyển tiếp structured facts, bản gốc và bản chuẩn hóa của tin nhắn. Việc đọc ý định và chọn tool thuộc planner. Giá, khuyến mại, tồn kho và lịch callback cần đối chiếu kết quả nghiệp vụ. [State](../../apps/api/src/vectoriis/agent/state.py), [context](../../apps/api/src/vectoriis/agent/context.py) và [evidence](../../apps/api/src/vectoriis/agent/evidence.py) là các điểm đọc tiếp.

## 7. Planner, tool và MCP

Prompt planner gồm quy tắc hệ thống, gói context khách, tối đa bốn tin hội thoại gần đây, tin khách hiện tại, tool trace của lượt và feedback validation nếu có. Prompt planner được đi qua `PrivacyVault`; tham số tool chứa token riêng tư được khôi phục ở backend trước khi thực thi.

Provider ứng viên của planner có thứ tự **DeepSeek → Gemini → Groq**, bỏ qua client thiếu cấu hình. Tên model lấy từ config môi trường. Adapter DeepSeek đổi tên có dấu chấm sang dạng wire-safe khi giao tiếp provider, rồi khôi phục tên chuẩn ở kết quả.

```mermaid
sequenceDiagram
    participant P as Planner
    participant X as invoke_checked
    participant C as MCP client session
    participant S as MCP server trong bộ nhớ
    participant T as Business tool
    P->>X: Tên tool và tham số
    X->>X: Kiểm schema, identity, ngày và quyền sở hữu
    alt Có kết quả dùng lại hợp lệ
        X-->>P: Kết quả cache hoặc effect đã hoàn tất
    else Cần thực thi
        X->>C: call_mcp_tool
        C->>S: tools/call
        S->>T: Gọi tool đã đăng ký
        T-->>S: Kết quả nghiệp vụ
        S-->>C: MCP result
        C-->>X: Kết quả đã decode
        X-->>P: ToolMessage
    end
```

Graph gọi MCP trong cùng process qua `create_connected_server_and_client_session`. Năm server là `mcp-crm`, `mcp-catalog`, `mcp-memory`, `mcp-order` và `mcp-knowledge`. HTTP `/mcp/...` chỉ mount khi `MCP_HTTP_ENABLED=true` và không kiểm token ứng dụng. Tool giả trong test có thể được gọi local. [MCP implementation](../../apps/api/src/vectoriis/integrations/mcp/__init__.py)

Các ràng buộc ở [tool_execution.py](../../apps/api/src/vectoriis/agent/tool_execution.py) cần giữ khi thay đổi flow.

- `on` lấy từ ngày nghiệp vụ của request. Customer và provenance phải khớp phiên đã resolve.
- Read tool chạy song song tối đa hai worker. Trước write, executor chờ read đang chạy xong. Write trong một batch được thực thi tuần tự.
- Kết quả đọc trùng trong request có cache. Catalog, quote, inventory và policy có thể dùng lại evidence cùng phiên/khách/ngày, còn TTL và điều kiện phù hợp. TTL mặc định là 300 giây, thay đổi lựa chọn/số lượng/địa chỉ/thanh toán có thể làm quote hoặc inventory cũ mất hiệu lực.
- Write thuộc nhóm effect có durable claim. Kết quả chưa xác định được đánh dấu `indeterminate` để chặn gọi lặp. `memory.write` còn có lifecycle và kiểm tra riêng trong lớp memory/tool.
- Tạo đơn phải qua schema, danh tính và các kiểm tra nghiệp vụ của tool về sản phẩm, báo giá, tồn kho, lựa chọn/xác nhận cần thiết. Lỗi trả về planner qua kết quả tool để model điều chỉnh.

## 8. Đầu ra, retry và handoff

### Đầu vào

Intake dùng model chọn một trong sáu action. `proceed` đi tiếp nghiệp vụ. `handoff_medical` và `handoff_human` đi thẳng handoff. `refuse_restricted`, `greetings_other` và `disclose_ai` tạo phản hồi rồi lưu lượt. Khi model intake lỗi hoặc JSON sai, code hiện cho `proceed`.

### Câu trả lời và stream

Planner hiện trả câu tiếng Việt dạng prose. Khi model trả `tool_calls`, graph xử lý tool trước và giữ lại phần nói kèm tool call. Planner chờ model hoàn tất và chạy `_checked_reply` để kiểm rỗng/JSON. Nội dung prose vẫn là ứng viên; `output_guardrail` chỉ phát sau khi verdict đạt.

`output_guardrail` chạy sau planner, kiểm cấu trúc phản hồi, một số mâu thuẫn policy bằng code và gọi DeepSeek review câu trả lời theo evidence. Review chỉ dùng client DeepSeek trực tiếp, nên thiếu client hoặc lỗi review dẫn đến verdict không đạt. Khi verdict không đạt, graph tăng retry và cho planner sửa tối đa hai lần. Khi hết retry, một quyết định model riêng chọn handoff nếu cần người, còn lại dùng `safe_fallback`.

`finalize_reply` kiểm nguồn phản hồi trước persistence. Các nhánh intake, hỏi danh tính, handoff và fallback có nguồn riêng; planner phải có `output_valid=True`. Cổng cuối trong graph runner kiểm lại quyền phát và đối chiếu nội dung đã phát với phản hồi cuối. Source được reset đầu mỗi lượt, replay dùng kết quả đã lưu. Timing protocol v2 và cách đọc span được mô tả trong [hướng dẫn eval](../../tools/evaluation/README.md).

### Handoff

Handoff tạo brief gồm nội dung đã trao đổi, sản phẩm/giá lịch sử, vấn đề còn mở và hướng xử lý tiếp. Chỉ thông báo gửi thành công khi tool trả `queued` hoặc `success`. Nếu thiếu SĐT hợp lệ, node hỏi bổ sung và lưu lượt. `handoff_state` cùng durable effect giúp dùng lại yêu cầu đã gửi trong cùng phiên. [Safety nodes](../../apps/api/src/vectoriis/agent/nodes/safety_nodes.py)

## 9. Lưu lượt và đóng phiên

```mermaid
flowchart LR
    A[Graph hoàn tất phản hồi] --> B[persist_turn]
    B --> C[(Working events)]
    D[POST sessions/id/end] --> F[finalize_session]
    F --> P[persist_call_node]
    E[Request có session_ended] --> Q[schedule_session_commit]
    Q --> P
    C --> P
    P --> EM[(Episodic memory)]
    P --> PF[(Profile facts)]
```

`persist_turn` lấy các message từ tin khách mới nhất trở đi, kèm tool call/result, snapshot identity, brief, context, evidence và status. Store thực hiện phần persistence và che dữ liệu theo policy của store.

Có hai đường đóng phiên.

1. **API end phiên** gọi `finalize_session` rồi `persist_call_node`, đọc kết quả để trả trạng thái `finalized`, `already_finalized` hoặc `empty_session` cùng warning nếu có.
2. **Request mang `session_ended=True`** có thể tạo daemon thread qua `schedule_session_commit` sau graph. Thread giữ context request/eval và ghi episode/profile nền. Cờ được đặt ở state phản hồi chưa đủ xác nhận thread ghi thành công.

`persist_call_node` đọc tối đa 1.000 event, tổng hợp episode, gọi `memory.close_episode`, lưu episode rồi commit profile fact đủ điều kiện. Nếu đã có episode với cùng tập event ID thì trả `already_finalized`. Profile có thể gặp lỗi sau khi episode đã lưu và trả `persistence_warning`. Nguồn để kiểm tra thứ tự và trường hợp lỗi là [persistence_nodes.py](../../apps/api/src/vectoriis/agent/nodes/persistence_nodes.py).

## 10. Kết quả review và giới hạn hiện tại

Các điểm sau được xác định từ code và ca tái hiện bằng mock ngày 2026-11-10. Cần xử lý trong task code riêng để cập nhật bảo đảm tương ứng.

| Mức | Phát hiện | Tác động và hướng xử lý |
|---|---|---|
| Đã sửa trong P0 | Planner từng phát prose trước `output_guardrail` và bỏ qua retry | Cổng phát chuyển về sau verdict đạt, có gate trước persistence và kiểm lại tại graph runner; kiểm thử cả JSON/SSE |
| P1 | `classify_intake` chuyển text gốc cho model, còn `review_output`, `customer_needs_human` và `advise_products` gọi client trực tiếp | Dữ liệu lời khách/phản hồi có thể chứa PII chưa đi qua vault ở các đường này. Áp dụng che PII tại từng boundary model và kiểm payload synthetic |
| P2 | Background commit đặt `finalized=True` khi mới schedule, episode được lưu trước profile và retry có thể trả sớm theo event IDs | Caller có thể hiểu sai trạng thái đóng phiên, profile lỗi có nguy cơ chưa được ghi bù. Cần phân biệt scheduled/completed và thiết kế retry cho phần commit còn thiếu |

Provider fallback và throttle trong `call_model` áp dụng cho các lời gọi đi qua helper đó. Các lời gọi trực tiếp DeepSeek ở safety/persistence có đường lỗi riêng. Deadline planning bắt đầu ở lần `plan_step` đầu tiên, còn preparation trước đó và commit nền có phạm vi thời gian riêng.

Trace đang ghi cờ checkpointer theo `graph.checkpointer_enabled`, trong khi request chat chạy `chat_graph()` riêng. Khi đọc trace để demo hoặc đánh giá, cần đối chiếu đường thực thi. Với callback stream, mốc total trong runner có thể lấy lần phát cuối và ghi phần graph chạy sau trả lời thành số liệu riêng ở eval evidence. Vì vậy phải công bố đúng định nghĩa khi báo latency.

## 11. Cấu hình và cách kiểm tra

| Cấu hình | Giá trị mặc định / giới hạn hiện tại | Phạm vi |
|---|---|---|
| `GRAPH_TURN_TIMEOUT_SECONDS` | 60 giây | Ngân sách từ bước planning đầu tiên |
| Số bước planner | Tối đa 6 | Mỗi request có `TurnRuntime` |
| Số lần tool được quan sát | Tối đa 16 | Qua `invoke_checked`, theo runtime |
| Retry câu trả lời | Tối đa 2 lần | Sau output guardrail, trước khi đã phát |
| `GRAPH_EVIDENCE_TTL_SECONDS` | 300 giây | Evidence tái sử dụng |
| `PLANNER_MAX_PROMPT_CHARS` | 0 | Bật giới hạn cục bộ khi đặt số dương |
| `LLM_MAX_INPUT_TOKENS` | 0 | Bật giới hạn ước lượng input khi đặt số dương |
| `LLM_<PROVIDER>_RPM` / `TPM` | 0 | Chưa khai báo hạn mức cục bộ khi bằng 0 |
| LangGraph recursion limit | 64 | Giới hạn tổng bước graph |

`call_model` cho phép một lần retry dùng chung trong một invocation nếu lỗi phù hợp, chưa phát câu trả lời và còn ngân sách. Khi đổi provider sau prefix chưa công bố, `ResetStream` yêu cầu bỏ prefix. Số liệu provider gồm model, lỗi, usage nếu có, thời gian chờ và fallback. Số đo DB có thể chồng lấn do tác vụ song song.

Nhóm kiểm tra đã chạy trong lần review này gồm 11 test chọn lọc từ `test_graph_controls.py` và `test_graph_workflow.py`, đạt **11 passed**. Nhóm này kiểm routing intake, deadline preparation, vault planner, read trùng song song, streaming, retry và điều kiện SĐT handoff. Ba ca mock riêng tái hiện việc phát trước verdict, truyền SĐT synthetic qua intake/review và bỏ qua profile commit khi thử đóng phiên lại sau lỗi. Phần kiểm tra này chưa bao phủ toàn bộ graph, model thật, DB thật, MCP HTTP hay KPI nghiệm thu.

Bốn sơ đồ đã được đối chiếu với luồng code, gồm đủ 14 node đăng ký trong builder. Chưa render kiểm tra hình ảnh vì Mermaid CLI chưa có trong cache npm offline của môi trường kiểm tra.

Các file test để thành viên tra theo vấn đề.

- [Graph controls](../../apps/api/tests/unit/test_graph_controls.py) cho ngân sách, tool boundary, privacy, evidence và guardrail.
- [Graph regressions](../../apps/api/tests/unit/test_graph_regressions.py) cho identity, context, cache và các lỗi đã gặp.
- [Graph workflow](../../apps/api/tests/integration/test_graph_workflow.py) cho routing, stream và vòng đời lượt/phiên.
- [API contracts](../../apps/api/tests/integration/test_api_contracts.py) cho HTTP, replay, SSE và end session trên SQLite cô lập.
- [Session lifecycle](../../apps/api/tests/integration/test_session_lifecycle.py) cho điều kiện mở/đóng và sở hữu phiên.

## 12. Đọc code theo câu hỏi

| Câu hỏi của thành viên | Đọc ở đâu |
|---|---|
| Vì sao graph rẽ vào nhánh này? | [builder.py](../../apps/api/src/vectoriis/agent/builder.py) |
| Vì sao hỏi lại tên/SĐT hoặc không nạp lịch sử? | [input_nodes.py](../../apps/api/src/vectoriis/agent/nodes/input_nodes.py) |
| Model nhận context gì và vì sao chọn tool? | [planner.py](../../apps/api/src/vectoriis/agent/nodes/planner.py) |
| Vì sao tool bị chặn hoặc được gọi lại từ cache? | [tool_execution.py](../../apps/api/src/vectoriis/agent/tool_execution.py), [evidence.py](../../apps/api/src/vectoriis/agent/evidence.py) |
| Vì sao câu trả lời bị từ chối hoặc chuyển người? | [safety_nodes.py](../../apps/api/src/vectoriis/agent/nodes/safety_nodes.py) |
| Vì sao phiên sau thiếu fact? | [persistence_nodes.py](../../apps/api/src/vectoriis/agent/nodes/persistence_nodes.py), [Postgres store](../../apps/api/src/vectoriis/modules/memory/working/postgres_store.py) |
| Vì sao request replay, stream hoặc khôi phục khác dự kiến? | [graph_runner.py](../../apps/api/src/vectoriis/api/routers/graph_runner.py), [sessions.py](../../apps/api/src/vectoriis/api/routers/sessions.py) |
| Cần xem checklist nghiệm thu ở đâu? | [eval README](../../tools/evaluation/README.md) |
