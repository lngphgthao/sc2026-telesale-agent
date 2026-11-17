# Toàn cảnh kiến trúc Agent SC2026 để bàn giao phân tích

## 1. Phạm vi và mức độ xác minh

Bản mô tả được đối chiếu ngày 2026-11-12 với code tại branch `fix/graph`, HEAD `ba9a737`. Working tree sạch lúc bắt đầu khảo sát. Phạm vi bao gồm HTTP backend, agent graph, model/provider, tool/MCP, memory, retrieval, ASR, persistence và evaluation. Frontend chỉ xuất hiện như một caller HTTP.

Phương pháp là đọc code, lần theo callers, kiểm tra cấu hình khai báo và đọc các ca kiểm thử liên quan. Chưa chạy backend, pytest, benchmark, ASR hoặc truy vấn dịch vụ thật trong lần khảo sát này. Tên model và giá trị mặc định bên dưới lấy từ source. Cấu hình triển khai thực tế cần đối chiếu ở runtime.

Tài liệu có thể gửi nguyên văn cho Claude để nắm bối cảnh. Các đường dẫn tương đối tính từ thư mục chứa tài liệu này, giúp mở code khi Claude có repository. Các mục “cần rà soát” mô tả quan sát tĩnh, tác động có thể xảy ra và cách kiểm chứng.

Nguồn yêu cầu chuẩn là `SUDO CODE 2026 - Đề Bài Dự Án Cuối Kì.md`, được repo xác nhận ngày 2026-11-08. Đặc tả truy vết R01–R36 và M201–M209. Các contract BTC, policy và fixture bổ sung cần giữ phiên bản riêng khi đánh giá hành vi. Thứ tự công việc của repo là hoàn thành M1 trước M2/bonus. [Đặc tả yêu cầu](spec/requirements.md), [quy tắc repo](../AGENTS.md)

## 2. Bài toán hệ thống đang giải quyết

SC2026 là harness cho trợ lý bán hàng tiếng Việt, phục vụ tư vấn sản phẩm và tiếp nối khách qua nhiều cuộc trao đổi, nhiều nhãn kênh. Một khách có thể hỏi sản phẩm ở cuộc đầu, tạm dừng để hỏi người nhà, quay lại ở cuộc sau, rồi đặt hàng hoặc hỏi đổi trả. Agent cần giữ đúng danh tính, ghi nhớ điều khách đã xác nhận, kiểm tra lại dữ liệu thay đổi theo thời gian và dùng tool để thao tác nghiệp vụ.

Các khái niệm trung tâm gồm các thành phần sau.

| Khái niệm        | Ý nghĩa và phạm vi                                                                    |
| ---------------- | ------------------------------------------------------------------------------------- |
| Customer         | Danh tính CRM dùng để liên kết các phiên và profile                                   |
| Session/call     | Một cuộc trao đổi trên một kênh, có nhiều lượt                                        |
| Turn             | Một tin khách cùng toàn bộ planning, tool execution, kiểm duyệt và phản hồi tương ứng |
| Call Brief       | Gói tóm tắt có cấu trúc để bắt đầu hoặc tiếp nối tư vấn                               |
| Working memory   | Dữ liệu từng lượt và trạng thái cuộc đang diễn ra                                     |
| Episodic memory  | Tổng kết một phiên đã kết thúc                                                        |
| Profile memory   | Fact dài hạn có nguồn, trạng thái và lịch sử cập nhật                                 |
| Tool evidence    | Kết quả nghiệp vụ gắn danh tính, ngày, thời điểm quan sát và điều kiện sử dụng        |
| Handoff          | Yêu cầu bàn giao được ghi nhận cho nhân viên cùng brief                               |
| Evaluation scope | Ngữ cảnh benchmark cô lập theo run/config/scenario                                    |

M1 có các yêu cầu ảnh hưởng trực tiếp đến kiến trúc gồm ba tầng memory, nhận diện khách quay lại, Call Brief trước tư vấn, giá/KM từ tool, MCP hoặc A2A thực sự được sử dụng, ASR local và baseline loại bỏ memory xuyên phiên. Ngưỡng latency cần chứng minh bằng đo thực tế là Brief ≤5 giây, TTFT p95 ≤3 giây và Total p95 ≤8 giây. Các mức này chưa được kiểm chứng trong tài liệu này. [Đặc tả R07, R11–R25](spec/requirements.md)

## 3. Bản đồ thành phần

```mermaid
flowchart TD
    Client[Client HTTP hoặc Telegram adapter] --> API[FastAPI]
    Audio[File audio] --> ASR[ASR local Zipformer RNNT]
    ASR --> Text[Văn bản nhận dạng]
    Text --> Client
    API --> Runner[graph_runner]
    Runner --> Live[Live session state trong process]
    Runner --> Graph[LangGraph theo lượt]
    Graph --> Intake[Model phân loại đầu vào]
    Graph --> Planner[Planner chọn tool hoặc phản hồi]
    Planner --> Providers[DeepSeek / Gemini / Groq]
    Graph --> Executor[Tool executor và validation]
    Executor --> MCP[MCP client/server trong process]
    MCP --> Tools[Business tools]
    Tools --> PG[(Supabase PostgreSQL)]
    Tools --> REST[Supabase PostgREST]
    REST --> PG
    Tools --> RAG[Hybrid retrieval]
    RAG --> Embed[Gemini dense + BM25S sparse]
    RAG --> Qdrant[(Qdrant)]
    Graph --> Review[Output reviewer DeepSeek]
    Graph --> Persist[Lưu turn]
    Persist --> PG
    Runner --> Close[Đóng phiên và commit episode/profile]
    Close --> PG
    Eval[Scenario runner] --> API
    API --> Trace[Trace và diagnostics]
    Trace --> Metrics[Validate và evaluator BTC]
```

Core runtime là một backend Python chứa các module có trách nhiệm riêng. MCP dựng năm server logic trong cùng process. HTTP MCP mount cung cấp thêm đường truy cập từ bên ngoài. Một lượt nghiệp vụ được điều phối bởi một graph, trong đó các model có vai trò intake, planner và reviewer. Các role này dùng lời gọi model riêng.

| Layer/thư mục             | Trách nhiệm hiện tại                                           | Điểm vào chính                                             |
| ------------------------- | -------------------------------------------------------------- | ---------------------------------------------------------- |
| `backend/src/api`         | Adapt HTTP, schema, lỗi, JSON/SSE, session lifecycle           | `main.py`, `routers/sessions.py`, `routers/chat.py`        |
| `backend/src/graph`       | State, routing, planning, tool execution, duyệt đầu ra, timing | `builder.py`, `nodes/`, `runtime.py`                       |
| `backend/src/tools`       | Quy tắc sản phẩm, giá/KM, đơn hàng, callback, memory tool      | `tool_repository.py`, `shared_rules.py`                    |
| `backend/src/mcp_servers` | Registry tool, phân nhóm server, MCP dispatch                  | `__init__.py`                                              |
| `backend/src/memory`      | Session/turn/episode/profile persistence, PII, retrieval       | `working/postgres_store.py`, `profile/profile_store.py`    |
| `backend/src/services`    | Adapter provider, embedding, vector store, ASR, Telegram       | `deepseek_chat.py`, `gemini_embedder.py`, `asr_service.py` |
| `backend/src/eval`        | Scope, isolation, idempotency eval, trace capture/export       | `environment.py`, `service.py`, `context.py`               |
| `eval`                    | Runner HTTP, validation và chấm artifact                       | `run_scenarios.py`, `validate_trace.py`, `evaluate.py`     |
| `data_gen`, `generated`   | Nguồn sinh và artifact dataset                                 | Tách khỏi inference theo lượt                              |

Quy tắc ownership của repo đặt orchestration ở graph, nghiệp vụ ở tools và persistence/dịch vụ ngoài ở memory/services. Việc sửa cần lần theo cả caller HTTP và caller benchmark. [Kiến trúc tổng quan](architecture.md), [entrypoint backend](../backend/src/api/main.py)

## 4. Runtime và dependency

Stack chính gồm FastAPI, Pydantic v2, LangGraph, LangChain messages/tool schemas, SQLAlchemy, PostgreSQL/Supabase, Supabase Python client, Qdrant, BM25S, Gemini embedding và MCP Python SDK. ASR dùng sherpa-onnx/Zipformer qua package riêng. Một số dependency hoặc adapter lịch sử vẫn còn trong manifest và shared connections. [Manifest backend](../backend/requirements.txt), [ASR requirements](../backend/src/asr/requirements.txt)

`config.py` dựng các chat client từ biến môi trường và dùng singleton có lock cho shared connections. Các client model có thể là `None` khi thiếu key. Shared connections chứa MongoStore, QdrantVectorStore và GeminiDenseEmbedder. Mongo client được tạo lười khi truy cập thuộc tính `client`. Trong phạm vi `backend/src` đã tìm, MongoStore được wiring qua config, còn đường chat nghiệp vụ hiện đọc catalog từ Supabase và Qdrant. `ProfileStore` hiện lưu fact vào PostgreSQL. [Config](../backend/src/config.py), [Mongo adapter](../backend/src/services/mongo_store.py), [ProfileStore](../backend/src/memory/profile/profile_store.py)

Startup FastAPI thực hiện các bước sau.

1. Cài bộ lọc privacy cho log và bỏ log probe không thuộc API.
2. Khởi tạo shared connections.
3. Khởi tạo PostgreSQL checkpointer cho handle `graph`.
4. Thử warm pool PostgreSQL, ghi warning nếu warmup lỗi.
5. Gắn routers và năm MCP HTTP mount.
6. Shutdown đóng checkpointer pool, working-memory store và shared connections.

`initialize_graph_checkpointer()` nằm trước `yield` và có thể làm startup thất bại. Đường chat sau startup dùng `chat_graph()` riêng. Dependency startup và dependency thực thi turn vì thế cần được phân tích riêng khi chẩn đoán lỗi. [App lifespan](../backend/src/api/main.py), [GraphRuntime](../backend/src/graph/builder.py)

Compose khai báo backend và frontend. Các datastore và provider cần cấu hình qua môi trường. Package Python tên `src`, nên lệnh từ repo root dùng `--app-dir backend` hoặc cấu hình `PYTHONPATH` tương ứng. [Compose](../compose.yaml), [README](../README.md)

## 5. Hai API hội thoại cùng hội tụ vào graph runner

### 5.1. Session API

Các endpoint trọng tâm gồm `POST /api/sessions`, `POST /api/sessions/{session_id}/turns` và `POST /api/sessions/{session_id}/end`. Các GET phục vụ xem session, transcript và thống kê. Turn API dùng header `Accept: text/event-stream` để chọn SSE. Nếu trả JSON thì client nhận một `TurnResult` sau xử lý.

Trước chạy turn, router kiểm tra phiên, trạng thái đóng và chủ sở hữu. Nó kiểm tra turn đã lưu để replay, từ chối tái sử dụng cùng ID với tin khác, rồi claim cặp `(session_id, turn_id)` trong tập in-flight của process. SSE có các sự kiện như token, brief, memory event và response. Router truyền callback tool result nhưng wrapper `invoke_customer_turn` hiện loại callback `on_tool_result` khỏi kwargs. Việc phát tool event cần được đối chiếu với hành vi thực tế. [Session router](../backend/src/api/routers/sessions.py), [Graph runner](../backend/src/api/routers/graph_runner.py)

### 5.2. Chat API

`POST /api/chat` là đường tương thích cũ, đồng thời được runner eval sử dụng. Request chứa customer/session/turn/retry key, message, channel, metadata, cờ stream và session_ended. Eval có thêm `eval_context_id` và `eval_metadata`. `POST /api/chat/end-session` gọi finalization riêng.

Chat chọn SSE bằng trường `stream`. SSE chat dùng các payload như `session`, `delta`, `response`, `warning` và `done`. Hai API có serializer và protocol SSE riêng, nhưng cùng gọi `invoke_customer_turn` và `response_from_graph`. Benchmark qua chat vì vậy chưa bao phủ toàn bộ contract của session API. [Chat router](../backend/src/api/routers/chat.py), [Runner eval](../eval/run_scenarios.py)

### 5.3. Authentication hiện tại

`main.py` gắn dependency `require_internal_token` lên nhóm sessions/customers/products/catalog/transcriptions. Khi `BACKEND_INTERNAL_TOKEN` rỗng, dependency cho request đi qua. Router chat được include riêng, còn eval tự kiểm token eval trong handler. MCP HTTP được mount riêng ở `/mcp/crm`, `/mcp/catalog`, `/mcp/memory`, `/mcp/order`, `/mcp/knowledge`.

Do đó cần kiểm tra quyền truy cập theo từng entrypoint, bao gồm cấu hình reverse proxy khi triển khai. Tuyên bố chung trong README rằng mọi `/api/*` cần internal token rộng hơn wiring nhìn thấy trong `main.py`. [API wiring](../backend/src/api/main.py), [Token dependency](../backend/src/api/dependencies.py), [Eval router](../backend/src/api/routers/evaluation.py), [MCP mount](../backend/src/mcp_servers/__init__.py)

## 6. Vòng đời một turn từ HTTP đến persistence

1. `invoke_customer_turn` tạo `TurnRuntime` và gắn vào `ContextVar current_turn`. Nó thu identity từ metadata, chọn `call_date`, tạo privacy vault, callback phát nội dung và fingerprint của request.
2. Nếu request có `call_date`, runtime dùng ngày đó. Khi thiếu, wrapper lấy ngày hiện tại theo `Asia/Ho_Chi_Minh`. Eval chuẩn bị ngày riêng cho từng call.
3. `_invoke_customer_turn_impl` tạo hoặc xác nhận session, chuẩn hóa nhãn kênh và cấp turn ID. Các alias gồm chat→web_chat, call→hotline, facebook→chat_fanpage, zalo→zalo_oa.
4. Với canonical turn và ngoài eval scope, runner claim durable execution record. Cùng fingerprint đã completed thì replay. Trạng thái running/indeterminate hoặc fingerprint khác bị chặn.
5. Runner ưu tiên `_live_sessions` trong process. Nếu thiếu, nó đọc tối đa 20 event của session, bỏ event reservation của turn hiện tại, rồi dựng lại messages, identity, pending_need, context, evidence và brief lịch sử.
6. Các cờ riêng mỗi turn như retry_count, output_valid, reply_source và feedback được reset trước graph.
7. `chat_graph().stream(...)` chạy graph với stream modes values/debug. Callback có thể gửi brief khi brief đã đạt readiness.
8. Graph kiểm duyệt đầu ra, đi qua finalize và persist_turn.
9. Runner kiểm tra quyền phát của phản hồi cuối và kiểm tra nội dung đã phát khớp transcript cuối. Nó lưu live state, cập nhật latency và xử lý trace eval nếu có.
10. Khi `session_ended=True`, runner có thể lên lịch commit episode/profile nền. Execution record được hoàn tất ở wrapper, rồi `ContextVar` được reset.

Lịch sử đang mở tồn tại đồng thời trong process và các turn đã lưu. `chat_graph()` compile với `checkpointer=None`. Handle `graph` có PostgreSQL checkpointer là một đối tượng riêng. Khi đọc trace, cờ checkpointer trong `run_start` hiện lấy từ handle `graph`, cần đối chiếu thêm graph thực thi request. [Graph runner](../backend/src/api/routers/graph_runner.py), [Graph builder](../backend/src/graph/builder.py)

## 7. Graph và routing chi tiết

Graph đăng ký 15 node, recursion limit mặc định trong code là 64.

```mermaid
flowchart TD
    Start([START]) --> IG[input_guardrail]
    IG -->|proceed| NI[normalize_input]
    IG -->|medical hoặc human| HH[handoff_to_human]
    IG -->|phản hồi trực tiếp| FR[finalize_reply]
    NI --> ID[resolve_identity]
    ID -->|thiếu dữ liệu| Ask[request_identity]
    ID -->|được tiếp tục| Brief[build_call_brief]
    ID -->|lỗi CRM hoặc conflict hết lượt| HH
    Ask --> FR
    Brief -->|cần hỏi thêm| Ask
    Brief --> Plan[plan_step]
    Plan -->|tool_calls| Validate[validate_tool_calls]
    Validate --> Tools[tools]
    Tools --> Plan
    Plan -->|ứng viên trả lời| Review[output_guardrail]
    Review -->|pass| Refresh[refresh_call_brief]
    Review -->|fail| Retry[retry_node]
    Review -->|hết planning budget| Fallback[safe_fallback]
    Retry -->|còn retry| Plan
    Retry -->|cần người| HH
    Retry -->|dừng| Fallback
    Refresh --> FR
    HH --> FR
    Fallback --> FR
    FR --> Persist[persist_turn]
    Persist --> End([END])
```

`persist_call_node` thực hiện lifecycle đóng phiên ở bên ngoài graph turn. Routing `route_after_guardrail` dùng nhãn nội bộ `persist_turn` cho nhánh trực tiếp nhưng map đích thực tế sang `finalize_reply`. Khi sửa sơ đồ hoặc trace cần theo mapping trong builder. [Builder](../backend/src/graph/builder.py)

### 7.1. Intake

`classify_intake` gọi model riêng với sáu action gồm `refuse_restricted`, `handoff_medical`, `handoff_human`, `greetings_other`, `disclose_ai`, `proceed`. Nhánh proceed đi vào normalization/identity. Các nhánh chào hỏi, từ chối thông tin hạn chế hoặc công bố AI có thể tạo phản hồi trực tiếp, gán `reply_source=intake`.

Nếu call model hoặc parse JSON lỗi, intake trả `proceed`. Kiểm tra độ dài trên 6.000 ký tự được trình bày trong prompt bằng character_count, với phần text hiển thị rỗng khi vượt giới hạn. Cơ chế này cần được xét cùng validation HTTP nếu muốn có hard limit đầu vào. [Intake](../backend/src/graph/nodes/input_nodes.py)

### 7.2. Normalization và context

Normalization xử lý whitespace, một bảng teencode và cách viết tiền. Nó giữ original_text và normalized_text. Context hiện mang structured facts/slots đã có, confirmations, slot_changes, ngày và timezone. Việc đọc ngân sách, diện tích, nhu cầu, số lượng và chọn tool chủ yếu thuộc planner. `update_context` giữ dữ liệu đã có qua lượt và chuẩn bị khung context cho bước sau. [Input nodes](../backend/src/graph/nodes/input_nodes.py), [Context](../backend/src/graph/context.py)

### 7.3. Identity

Identity có các trạng thái như `needs_input`, `invalid_input`, `not_found`, `ambiguous`, `identity_conflict`, `resolved`, `system_error`. Graph dùng tên/SĐT và ID kênh để tra CRM, tái sử dụng identity đã xác minh khi phù hợp và xử lý khách mới qua helper CRM tương ứng.

`MAX_IDENTITY_ATTEMPTS=3`. Mỗi lần `request_identity` hỏi phần còn thiếu rồi kết thúc turn. `pending_need` giữ yêu cầu mua hàng ban đầu trong lúc khách trả lời tên/SĐT. Conflict cần xác minh lại và loại context kế thừa có nguy cơ thuộc người khác. CRM system_error chuyển handoff. Ambiguous/conflict hết lượt cũng chuyển handoff. Các trạng thái thiếu identity khác có thể vào guest mode khi hết ba lần hỏi.

Guest mode vẫn cho planner chạy, còn executor giới hạn tool vào `catalog.search`, `inventory.check`, `policy.lookup`, `handoff.transfer`. Handoff cần SĐT hợp lệ mới submit được. Tool pricing hiện nằm ngoài allowlist guest. [Identity implementation](../backend/src/graph/nodes/input_nodes.py), [Identity routing](../backend/src/graph/builder.py), [Tool gate](../backend/src/graph/tool_execution.py)

### 7.4. Call Brief

Brief gộp danh tính, is_returning, số phiên trước, last session, nhu cầu hiện tại, constraints, profile facts, sản phẩm/giá/KM từng tư vấn, blockers, câu hỏi mở, next action, must_not_ask, lịch sử trong phiên và verification hiện tại.

Thứ tự dựng có các đường tái sử dụng brief hợp lệ của cùng session/customer, snapshot precomputed, rồi đọc memory. Các read profile và tối đa năm episode gần nhất có thể chạy song song. Working events giúp dựng current_session_history. Nếu một nguồn lỗi, code giữ memory_errors/status để phản ánh dữ liệu một phần. Sản phẩm lịch sử được kiểm tra freshness bằng tool giá/tồn khi cần. Brief có validate schema và timing readiness riêng trước callback.

`historical_call_brief` giữ lịch sử để phân biệt nguồn với dữ liệu hiện tại. `refresh_call_brief` cập nhật brief sau planning dựa vào state/tool/facts của turn. `_brief_snapshots` hỗ trợ tiếp nối nhanh và cần được kiểm tra cùng baseline isolation khi benchmark. [Call Brief nodes](../backend/src/graph/nodes/input_nodes.py), [State](../backend/src/graph/state.py)

## 8. State bền và runtime theo request

`AgentState` là `TypedDict(total=False)`. `messages` dùng reducer `add_messages`. Các field còn lại được cập nhật bởi từng node, với nhiều dict lồng nhau.

| Nhóm         | Field tiêu biểu                                                            | Điều cần hiểu                                         |
| ------------ | -------------------------------------------------------------------------- | ----------------------------------------------------- |
| Hội thoại    | messages                                                                   | Chứa HumanMessage, AIMessage, ToolMessage             |
| Danh tính    | customer_id, customer_info, identity_status, needs_identity                | Chỉ đọc memory và thao tác đúng khách sau resolution  |
| Hỏi bổ sung  | identity_attempts, missing_identity_fields, pending_need                   | Mang qua turn trong giai đoạn nhận diện               |
| Context      | current_call_context, historical_call_brief, call_brief                    | Phân biệt dữ liệu hiện tại và lịch sử                 |
| Evidence     | tool_evidence                                                              | Có TTL, ownership, call_date và dependency conditions |
| Safety       | input_valid, intake_action, reply_source, output_valid, guardrail_feedback | Quyết định nhánh và quyền phát phản hồi               |
| Lifecycle    | session_id, turn_id, session_ended, finalized, persistence_warning         | Liên kết turn với session và trạng thái ghi           |
| Retry/output | retry_count, answer_segments, answer_block_errors                          | Riêng cho quá trình tạo câu trả lời của turn          |

`TurnRuntime` chứa vault PII đảo ngược được, deadline, read/write cache, key locks, executed_tools, planner_steps, callbacks, emitted_segments, các mốc timing, provider_events, database_metrics, execution fingerprint/claim và eval metadata. Runtime được giữ bằng `ContextVar`, các worker thread nhận context qua `copy_context()` ở các điểm gọi tương ứng.

`GRAPH_TURN_TIMEOUT_SECONDS` mặc định 60 giây. `remaining()` bắt đầu trừ ngân sách khi planning_started_ns được đặt ở planner. Thời gian intake, identity và brief trước planner cần được tính riêng khi đánh giá deadline end-to-end. [State](../backend/src/graph/state.py), [TurnRuntime](../backend/src/graph/runtime.py), [Planner](../backend/src/graph/nodes/planner.py)

## 9. Planner, prompt và provider

### 9.1. Prompt được ghép thế nào

`build_planner_prompt` ghép system prompt nghiệp vụ, customer packet dạng JSON, tối đa bốn message hội thoại gần trước message khách hiện tại, chính message hiện tại, tool trace của turn và feedback validation nếu có. Customer packet chứa brief, context hiện tại/lịch sử và evidence. Vault học identity và encode dữ liệu trước khi gửi planner.

Tool trace có cơ chế tóm tắt kết quả và giới hạn riêng. `PLANNER_MAX_PROMPT_CHARS` mặc định 0. Khi bật, builder loại bớt history rồi các batch tool cũ, giữ cấu trúc cặp tool call/result. Nếu context bắt buộc còn vượt budget, nó ném lỗi trước inference. `LLM_MAX_INPUT_TOKENS` là guard khác ở provider layer, có tính cả schema tools theo ước lượng.

System prompt chứa nhiều quy tắc nghiệp vụ cụ thể, gồm batching giá/tồn, đọc budget/diện tích, mapping variant, lưu fact từ evidence, callback, đặt hàng, policy và privacy. Planner viết prose tiếng Việt. Tool calls được encode bởi adapter provider và trả về canonical names. [Planner](../backend/src/graph/nodes/planner.py), [DeepSeek adapter](../backend/src/services/deepseek_chat.py), [Provider calls](../backend/src/graph/provider_calls.py)

### 9.2. Provider và ngân sách

Thứ tự planner candidate hiện là DeepSeek → Gemini → Groq, bỏ client thiếu cấu hình. Giá trị mặc định trong source gồm `deepseek-flash`, `gemini-3.6-flash`, `qwen/qwen3.8-27b`. DeepSeek đặt thinking disabled và temperature 0,3. Các SDK client cấu hình max_retries=0, còn retry/fallback được điều khiển tại layer provider.

`call_model` có admission lock theo provider/model trong process, cấu hình RPM/TPM, cooldown, ước lượng input, error diagnostics và ghi usage nếu provider trả. Nó có một retry dùng chung trong lượt gọi qua các candidate, chỉ khi điều kiện chưa phát nội dung và còn ngân sách cho phép. Khi stream prefix chưa công bố bị lỗi, `ResetStream` yêu cầu bỏ prefix trước retry/fallback.

Planner giới hạn tối đa sáu bước mỗi TurnRuntime. Giới hạn tool quan sát trong executor là 16. Output retry có hai lần quay lại planner, nhưng vẫn chịu ngân sách planner tổng. [Config](../backend/src/config.py), [Provider admission/retry](../backend/src/graph/provider_calls.py), [Planner](../backend/src/graph/nodes/planner.py)

### 9.3. Ràng buộc thứ tự đặt hàng

Prompt yêu cầu khi model xác định khách đồng ý mua thì gọi `order.create` trước thao tác đọc địa chỉ, truyền địa chỉ đã biết hoặc null. Sau kết quả tạo đơn mới gọi `memory.read` địa chỉ. `_hold_address_read` hiện thực một phần thứ tự này bằng cách bỏ address read khi đi cùng order.create, hoặc trả feedback nếu address read xuất hiện trước khi có đơn thành công trong hội thoại.

Executor có `_complete_order_args` để bổ sung SKU đã chọn, giá từ quote, payment/promo/address phù hợp và customer_id. Tool tiếp tục validate nghiệp vụ. Đây là khu vực giao nhau giữa quyết định của model, defaults của executor và invariant tool, cần giữ rõ khi thay đổi hành vi. [Planner order sequencing](../backend/src/graph/nodes/planner.py), [Argument preparation](../backend/src/graph/tool_execution.py), [Order tool](../backend/src/tools/tool_repository.py)

## 10. Tool executor, MCP và idempotency

### 10.1. Registry hiện tại

| MCP server      | Tools được gắn                                                                    |
| --------------- | --------------------------------------------------------------------------------- |
| `mcp-crm`       | `crm.get_customer`, `handoff.transfer`                                            |
| `mcp-catalog`   | `catalog.search`, `inventory.check`, `pricing.get_quote`, `pricing.quote_order`   |
| `mcp-memory`    | `memory.read`, `memory.write`, `memory.close_episode`, `privacy.request_deletion` |
| `mcp-order`     | `order.create`, `order.update`, `order.status`, `schedule.callback`               |
| `mcp-knowledge` | `policy.lookup`                                                                   |

`graph_tools()` trả `TOOLS` từ `tool_repository.py`. `validate_tool_calls_node` ghi tên tool lạ. `execute_tools_node` mới tra tool thật và tạo ToolMessage chứa kết quả hoặc lỗi. Tool đăng ký được gửi qua MCP client session. Test double có thể invoke local. [MCP registry](../backend/src/mcp_servers/__init__.py), [Executor](../backend/src/graph/tool_execution.py)

### 10.2. Trình tự validation

1. Decode private references bằng vault.
2. Chèn `on` từ runtime call_date khi schema hỗ trợ.
3. Chèn phone/customer_id đã resolve, chặn xung đột identity và provenance_session_id.
4. Chuẩn hóa category catalog theo danh mục hợp lệ và kiểm tra target tìm kiếm.
5. Bổ sung order args từ state/evidence, mặc định qty quote phù hợp.
6. Validate Pydantic schema.
7. Áp guest-mode allowlist, kiểm ownership order và deadline.
8. Thử cache/evidence/replay hoặc claim effect trước I/O.
9. Gọi MCP, decode kết quả, ghi effect state và trả ToolMessage.

Validation business tiếp tục ở tool, bao gồm giá, tồn, khuyến mại, COD, danh tính và trạng thái đơn tương ứng. [Executor](../backend/src/graph/tool_execution.py), [Business tools](../backend/src/tools/tool_repository.py)

### 10.3. Parallelism

Read tools chạy bằng `ThreadPoolExecutor(max_workers=2)`. Executor chờ tất cả read pending trước mỗi write. Các write trong batch thực hiện tuần tự. Kết quả được đặt vào vị trí tương ứng để giữ thứ tự ToolMessage với danh sách tool calls.

Đây là cách thực thi batch do planner chọn. Quan hệ phụ thuộc trong batch vẫn cần được model biểu diễn qua các vòng planning phù hợp. [execute_tools_node](../backend/src/graph/tool_execution.py)

### 10.4. MCP transport

Mỗi `call_mcp_tool` xác định server/access, tạo MCP client/server session bằng `create_connected_server_and_client_session`, gửi `tools/call`, decode structuredContent hoặc text JSON. Session được tạo cho từng lời gọi, chạy bằng `asyncio.run` tại đường sync. HTTP mount là một entrypoint bổ sung và cần smoke test transport riêng khi demo.

`write_permitted` kiểm tra nhóm server được phép write. Handler MCP gọi trực tiếp `_live_tool(name).invoke(kwargs)`. Những invariant nằm riêng ở `invoke_checked` cần được rà soát khi tool được gọi qua HTTP MCP bên ngoài. [MCP implementation](../backend/src/mcp_servers/__init__.py)

### 10.5. Replay và ghi chưa rõ kết quả

Runtime cache dùng hash của tool name/args. Durable effect claim áp dụng cho order.create/update, callback, handoff và deletion request. PostgreSQL claim dùng advisory transaction lock và lưu trạng thái trong payload turn. Effect đã completed có thể trả kết quả lưu. Running/indeterminate bị chặn với lỗi write_indeterminate. Một write cùng loại đã thành công trong turn cũng có thể chặn thao tác tiếp theo với args khác.

Nếu exception xuất hiện sau khi claim write, executor đánh dấu indeterminate. Một số kết quả system_error/database_write_failed cũng được xem là chưa rõ. Handoff có key theo session để chống submit lặp qua nhiều turn. `memory.write` đi theo lifecycle queued fact riêng.

Phạm vi bảo vệ gồm từng logical turn và từng effect theo key/loại tool. Cần kiểm tra thêm với concurrent turn khác ID, crash sau business commit, missing optional idempotency column và thay đổi schema. [Executor effect handling](../backend/src/graph/tool_execution.py), [Durable claims](../backend/src/memory/working/postgres_store.py)

## 11. Nguồn dữ liệu nghiệp vụ và retrieval

### 11.1. Catalog

`catalog.search` có các đường tìm theo SKU chính xác, tên qua Supabase `ilike`, hoặc hybrid search. Hybrid embed query dense Gemini và sparse BM25S song song, tìm trên Qdrant rồi fusion RRF. Nó lấy candidate để hydrate products, variants và inventory snapshots từ Supabase, áp category, room area, budget, discontinued và ngày, rồi giữ tối đa năm sản phẩm.

Nếu có named_candidates thì danh sách đó được ưu tiên làm shortlist. Các Qdrant hits cung cấp thêm description text. Với query semantic thông thường, thứ tự RRF được giữ qua hydration/filter. Hiện pipeline đã bỏ reranker. Budget filter xét giá list và variant delta trong catalog. Final promotion quote cần lấy riêng từ pricing tool.

Nếu Qdrant retrieval lỗi, exact SKU/name có thể vẫn có candidate từ Supabase, còn semantic query có thể trả items rỗng. Phân biệt “không khớp sản phẩm” và “retrieval hỏng” là một điểm observability cần xem thêm. [Catalog tool](../backend/src/tools/tool_repository.py), [Hybrid search](../backend/src/memory/semantic_rag/hybrid_search.py), [Qdrant adapter](../backend/src/services/vector_store.py)

### 11.2. Pricing, inventory, order

Pricing lấy sản phẩm, variant và promotion rồi áp eligibility, hiệu lực ngày, stacking, giá cuối và quà/freeship theo các helper hiện có. `pricing.quote_order` xử lý lines và các điều kiện nhiều máy. Inventory dùng dữ liệu stock/snapshots theo ngày khi có.

`order.create` validate phone, line/qty/price, discontinued, thông tin catalog/quote trên đường PostgreSQL, phí giao hàng, COD và customer identity. Trong transaction nó ghi order, order_items và promotion usage. Nếu schema có cột idempotency_key và request có key, tool tìm order hiện có trước khi insert. Response gồm status, order_id, estimated_delivery và charges liên quan.

Address nullable được hỗ trợ. Tạo đơn có thể thành công trước khi thu đủ địa chỉ. Trong phạm vi đã đọc, đường create đọc tồn để kiểm nghiệp vụ, còn reservation/trừ tồn và khóa hàng cần được kiểm chứng riêng nếu cần hỗ trợ cạnh tranh mua hàng thật. SQLite test branch có điều kiện khác PostgreSQL tại bước catalog validation. [Business repository](../backend/src/tools/tool_repository.py), [Shared rules](../backend/src/tools/shared_rules.py)

### 11.3. Policy

`policy.lookup` nhận topic, order_id/sku/on tùy trường hợp. Nếu có order_id, tool đọc ngày đơn để chọn policy version và kiểm owner khi runtime hiện diện. Nó đọc file policy được chọn, parse sections/facts, thử lấy text của section từ Qdrant đã lọc source_file/topic/visibility, rồi áp milestone facts. Khi Qdrant lỗi, sections từ file vẫn được dùng.

Kết quả có status, effective_on, version, source, facts và sections. Một số fact như return_days/exchange_fee được parse từ Markdown có định dạng cụ thể. Warranty có thể phụ thuộc SKU. Logic shipping/calendar/callback và milestone version còn có phần mã hóa trực tiếp trong helper. [Policy implementation](../backend/src/tools/tool_repository.py), [Policy catalog](../backend/src/memory/semantic_rag/policy_catalog.py)

### 11.4. Evidence và freshness

Evidence lưu name, args, result, on, session_id, customer_id, source_turn_id, observed_at và conditions. TTL mặc định 300 giây. Evidence lịch sử trong session chỉ hợp lệ khi đúng customer/session/ngày. Quote/inventory còn phụ thuộc selection, quantity, address, payment, region và cart. Catalog browse phải khớp budget active để được tái sử dụng.

Kết quả refresh lỗi loại evidence cũ tương ứng để tránh hồi sinh dữ liệu thành công trước đó. Tập evidence được giới hạn 32 entry. Runtime cũng có cache trong request. `collect_evidence` thu cả ToolMessage và observed tool calls, nên normalization args/key cần nhất quán giữa hai nguồn. [Evidence](../backend/src/graph/evidence.py), [Tool observer](../backend/src/graph/tool_observer.py)

## 12. Memory và persistence

### 12.1. Working memory

`persist_turn` lưu messages của turn hiện tại, identity snapshot, tool calls/results, brief hiện tại/lịch sử, facts_available_for_trace, context, evidence, handoff state và status. Metadata provider/reasoning trong serialized messages được rút bỏ ở bước này.

`PostgresMemoryStore` sở hữu session lifecycle, allocation ID, append turn, tool logs, replay records, episodes, profile và deletion processing. Code có reflection/cột optional để tương thích schema hiện tại và một số schema lịch sử. Các bảng trọng tâm gồm customers/channel identities, sessions, turns, tool_calls, episodes, profile_facts/profile_fact_versions và orders/order_items cùng catalog/promotion tables. Trạng thái live database chưa được xác minh ở lần đọc này. [Persistence node](../backend/src/graph/nodes/persistence_nodes.py), [Store](../backend/src/memory/working/postgres_store.py), [Schema docs](database/schema.md)

### 12.2. Ghi fact

`memory.write` yêu cầu key/value/evidence/layer/confirmation/op. Evidence phải là span trong lời khách hiện tại sau normalization. Fact từ small talk, transcript dài nguyên khối, các PII keys và các chuỗi số bị nhận diện là PII bị chặn. Pending fact chuyển về working. Profile chặn point-in-time keys như stock, promotion và price. Giá trị đổi có thể chuyển op thành supersede.

Tool trả `accepted` cho working hoặc `queued_for_session_commit` cho profile. Fact được thu qua tool results trong turn, và profile có bước commit khi đóng phiên. Việc span tồn tại trong lời khách là điều kiện kỹ thuật hiện có. Quan hệ ngữ nghĩa giữa key/value và span cần kiểm tra riêng để đánh giá chống memory poisoning. [memory.write](../backend/src/tools/tool_repository.py), [Fact extraction khi đóng phiên](../backend/src/graph/nodes/persistence_nodes.py)

### 12.3. Episode và profile commit

`persist_call_node` chỉ xử lý khi session_ended. Nó đọc tối đa 1.000 event của session, xử lý phiên rỗng, đối chiếu event IDs để tránh tổng kết trùng, dựng episode và lưu snapshot brief. Episode tổng hợp sản phẩm thực sự tư vấn, giá được nói, outcome/blocker/next action và các fact có nguồn. Một số quyết định sản phẩm đã được tư vấn dùng model riêng qua `advise_products`.

Node gọi MCP `memory.close_episode` trong lifecycle context được cho phép, lưu episode ở store rồi commit profile updates đã được ghi rõ qua tool. Store giữ current fact và version/provenance để hỗ trợ sửa/xóa/expiry.

`ProfileStore.add_profile_facts` hiện gọi `save_profile_facts` PostgreSQL rồi return. Các docstring/import Qdrant cũ vẫn còn. Đường triển khai này hiện chỉ ghi profile vào PostgreSQL. [Session persistence](../backend/src/graph/nodes/persistence_nodes.py), [ProfileStore](../backend/src/memory/profile/profile_store.py)

### 12.4. Background commit

Đường turn kết thúc phiên có thể dùng daemon Thread để commit sau khi phản hồi. Snapshot brief được nhớ ngay. Worker giữ evaluation context nhưng tách current_turn và request timing. Exception được log. Dictionary `_session_commits` theo dõi thread đang chạy, và `wait_for_session_commit` hỗ trợ chờ.

Sau khi schedule, runner có thể đặt `finalized=True` trước durable commit hoàn tất. Cần xem ý nghĩa cờ này trong caller và khả năng phục hồi khi process dừng. Endpoint end-session explicit có đường finalize riêng. [Background lifecycle](../backend/src/graph/nodes/persistence_nodes.py), [Runner finalize_session](../backend/src/api/routers/graph_runner.py)

## 13. Safety, privacy và quyền phát phản hồi

### 13.1. Output review

`output_guardrail` yêu cầu AIMessage có text, không có answer_block_errors, rồi dựng review case từ reply, customer_text, call_date và evidence các tool pricing/inventory/order.create/policy. Một kiểm tra deterministic phát hiện một số mâu thuẫn policy trước khi gọi model.

Reviewer hiện gọi trực tiếp `deepseek_llm.invoke`. Nó yêu cầu JSON pass/fail và lý do. Thiếu client, lỗi provider hoặc JSON không hợp lệ đều cho verdict fail. Reviewer có quy tắc giá/tồn/KM, đơn hàng, COD, privacy, y tế và một số policy cụ thể. Prompt cũng yêu cầu có order.create khi khách đồng ý mua.

Pass cho phép phát response qua callback. Fail quay lại planner, tối đa hai retry. Sau đó model quyết định handoff khi cần người/y tế, còn các trường hợp khác dùng safe_fallback. Fallback mặc định là câu “Dạ, em đã ghi nhận thông tin mình vừa chia sẻ ạ.” [Safety nodes](../backend/src/graph/nodes/safety_nodes.py)

### 13.2. Publication gate

Planner có thể nhận stream từ provider nhưng gom thành response ứng viên. Nội dung chỉ được phát sau output review thành công. `finalize_reply` cho qua nguồn intake/identity/handoff/fallback và planner đã output_valid. Nguồn khác bị thay bằng fallback. Runner kiểm lại source và tính đồng nhất giữa emitted text và transcript.

Vì vậy, TTFT nhìn thấy ở client bao gồm thời gian chờ ứng viên và reviewer. Các phản hồi trực tiếp từ intake/identity/handoff/fallback theo đường kiểm riêng được cho phép bởi reply_source. [Planner](../backend/src/graph/nodes/planner.py), [Publication gate](../backend/src/graph/nodes/safety_nodes.py), [Runner](../backend/src/api/routers/graph_runner.py)

### 13.3. Privacy boundaries

`PrivacyVault` học thông tin cá nhân có cấu trúc và regex phone/email/ID/address/bank/secret, thay bằng `[PRIVATE_n]` trong planner prompt, rồi decode tool args tại backend. Nó bỏ dict keys bắt đầu `_internal` khi encode. Log filter dùng vault của request hoặc vault tạm. Trace export có masking một chiều riêng dùng cùng detector nền.

Persistence có `_mask_stored_payload` để mask CCCD/tài khoản trong message/context text. Structured identity vẫn được lưu để nhận diện. Các cơ chế mask ở model boundary, log, trace và storage có phạm vi khác nhau, cần kiểm tra cả payload lồng nhau và exception tracebacks.

Trong source đã đọc, `classify_intake` ghép raw customer text vào messages rồi gọi `call_model`. `review_output` gửi review case trực tiếp cho DeepSeek. `customer_needs_human` cũng gửi text hiện tại trực tiếp. `call_model` quản lý provider admission và retry, còn planner có bước vault.messages riêng. Các đường model ngoài planner là điểm audit PII ưu tiên. [PrivacyVault](../backend/src/graph/privacy.py), [Input model call](../backend/src/graph/nodes/input_nodes.py), [Reviewer/handoff model calls](../backend/src/graph/nodes/safety_nodes.py), [Storage masking](../backend/src/memory/working/postgres_store.py)

### 13.4. Deletion và handoff

`privacy.request_deletion` ghi fact trạng thái pending với deadline 72 giờ. `resolve_identity` gọi `apply_due_privacy_deletions` theo call_date. Hàm store xử lý các request đến hạn, ẩn danh trường customer có hỗ trợ, xóa episodes và đổi status profile facts. Cần kiểm tra coverage dữ liệu ở turns/tool logs/version history/orders/checkpoints và các cache process, cũng như thời điểm chạy khi hệ thống không có request mới.

Handoff cần số điện thoại hợp lệ và brief. Graph giữ handoff_state để giảm submit trùng, và executor có durable effect theo session. Response queued/success chứng minh yêu cầu đã được ghi nhận ở tool. Luồng nhân viên nhận, xử lý và hoàn tất ticket cần bằng chứng vận hành riêng. [Deletion tool](../backend/src/tools/tool_repository.py), [Deletion store](../backend/src/memory/working/postgres_store.py), [Handoff node](../backend/src/graph/nodes/safety_nodes.py)

## 14. ASR local và kết nối với Agent

`POST /api/transcriptions` nhận file tối đa 25 MiB, cho các định dạng wav/mp3/m4a/webm theo suffix hoặc MIME được hỗ trợ, ghi file tạm, chạy ASR trong threadpool và xóa file trong finally. Endpoint trả text, segments, duration, model và processing time. Caller gửi text sang chat với input mode phù hợp. [Transcription router](../backend/src/api/routers/transcriptions.py)

Service ASR dùng `ASR_MODEL_DIR`, model label `zipformer-30m-rnnt`. `transcribe_file` preprocess audio, load ZipFormerEngine, transcribe, build dialogue turns, attach entities và callback time. Recorded_at nếu được cung cấp phải có timezone. Segmentation có nhãn silence. Speaker A/C được xử lý theo logic build_turns/role inference, các nhãn khác được giữ dưới speaker_segments.

API service hiện gọi pipeline với audio/call_id/model_dir, còn recorded_at chưa được truyền từ endpoint này. Pipeline nạp engine mỗi request, đã có shortcut comment về chi phí khoảng một giây và điều kiện cache engine khi latency cần tối ưu. Tham số language của service hiện được bỏ qua vì model tiếng Việt. Metrics ASR cần đúng engine/config/file đầu vào thực sự đo. [ASR service](../backend/src/services/asr_service.py), [Pipeline](../backend/src/asr/pipeline.py), [ASR README](../backend/src/asr/README.md)

## 15. Evaluation, trace và timing

Scenario runner đi qua backend HTTP thật, chuẩn bị scenario/call bằng eval API, gửi tuần tự lời khách, thu trace từ chính execution, validate rồi gọi evaluator BTC. `data/eval_btc/mock_tools.py` là nguồn đối chiếu contract. Tool execution benchmark đi qua tool runtime của backend.

Eval dùng cùng database nhưng schema riêng và namespace run/config/scenario. `EvaluationScope` giữ config, customer IDs, session, call_date và executed_tools. Scope được truyền qua ContextVar, database search path và tool scope validation. Khi có eval_context_id, request được authorize bằng token eval và có claim/replay riêng. Nội dung `seed_history` hiện bị báo unsupported theo workflow trong README eval.

`full` giữ memory xuyên phiên. `baseline_no_memory` chặn các read profile/episode cũ theo gate `cross_session_memory_enabled`, còn hội thoại trong phiên vẫn được giữ. Helper nhớ/đọc brief snapshot và tra phone cache cũng kiểm gate này. Cần giữ cùng test/model/tham số/reference snapshot khi so sánh. Audit baseline cần bao phủ cả CRM history và các đường dựng lại state.

Grading fields như success_if, must_not_ask, must_carry_over, ground truth và memory_expectation cần ở harness/exporter. Luồng chuẩn tách chúng khỏi prompt. [Eval service](../backend/src/eval/service.py), [Scope](../backend/src/eval/context.py), [Isolation](../backend/src/eval/environment.py), [Eval hướng dẫn](../eval/README.md)

Timing protocol v2 dùng middleware timestamp nhận request. TTFT/Total đến nội dung đầu/cuối được phép phát. JSON buffered có TTFT=Total ở thời điểm response cuối sẵn sàng. Brief tính từ lúc nhận diện SĐT trong request hiện tại đến readiness sau freshness/validation/persistence bắt buộc. Diagnostic spans có parent, inclusive/exclusive và database metrics. Background episode commit được tách khỏi collector request.

Các artifact gồm JSONL trace, run manifest, diagnostics, báo cáo BTC và summary. `execution completed`, `schema valid` và `task success` có tiêu chí riêng. Eval status hiện khai báo extractor `conservative-rules-v3`, `metric_ready=false`. README eval cũng yêu cầu audit nhãn questions/claims/facts_used. Tài liệu này chưa sử dụng artifact run để tuyên bố KPI hoặc M1 hoàn tất. [Timing](../backend/src/graph/timing.py), [Extractors](../backend/src/eval/trace_extractors.py), [Eval status](../backend/src/api/routers/evaluation.py), [Eval README](../eval/README.md)

Feedback trong một turn hiện có vòng reviewer → guardrail_feedback → planner retry. R26–R28 còn yêu cầu feedback cải tiến xuyên lần chạy, Knowledge Gap Loop hoặc Exemplar Bank và đối chiếu vòng 0/1. Tìm kiếm `knowledge_gap`, `exemplar`, `feedback` trong backend/src và scripts ở lần khảo sát này thấy chủ yếu feedback guardrail theo turn. Cần lần tiếp workflow dữ liệu/artifact và bằng chứng tracker trước khi kết luận coverage cơ chế cải tiến xuyên run. [Yêu cầu feedback](spec/requirements.md), [Tracker](btc-progress.md)

## 16. Ví dụ luồng xuyên phiên để đọc cùng code

Đây là ví dụ minh họa kiến trúc, chưa được chạy như một scenario trong lần khảo sát.

1. Khách nêu nhu cầu và budget. Intake chọn proceed, identity hỏi tên/SĐT còn thiếu. Pending_need giữ nhu cầu.
2. Khách cung cấp danh tính. CRM resolve hoặc tạo hồ sơ phù hợp. Brief được dựng cho customer/session hiện tại.
3. Planner chọn catalog.search với query và budget, đọc kết quả, rồi gọi quote/inventory cho SKU phù hợp. Executor validate identity/date, gọi MCP, thu evidence.
4. Planner viết câu trả lời. Reviewer duyệt, phản hồi được phát và turn được lưu.
5. Khách nói cần hỏi người nhà. Planner có thể lưu blocker phù hợp bằng memory.write. Callback chỉ được tạo khi có yêu cầu và thời điểm hợp lệ theo tool.
6. Đóng phiên tạo episode và commit các profile facts queued. Brief snapshot có thể giúp cuộc sau dựng nhanh.
7. Cuộc sau nhận diện cùng khách, nạp lịch sử/profile và xác minh dữ liệu nghiệp vụ cần freshness. Planner thấy lịch sử cùng nhu cầu hiện tại.
8. Khi khách đồng ý mua, planner chọn order.create theo contract hiện hành. Tool kiểm lại dữ liệu, ghi đơn và trả order_id. Reviewer kiểm claim tạo đơn dựa trên kết quả.
9. Turn, order và episode/profile có thời điểm commit riêng. Client retry cần giữ logical turn key để hệ thống replay an toàn.

## 17. Invariant cần giữ khi cải thiện

- Mỗi read/write riêng tư phải gắn đúng customer và session. Conflict danh tính cần chặn kế thừa lịch sử trước khi tư vấn tiếp.
- Giá/KM/tồn/COD/ngày giao/callback phải có nguồn tool và ngày nghiệp vụ đúng call.
- Fact lịch sử và verification hiện tại cần có nguồn phân biệt. Giá trị khách sửa thay thế giá trị cũ theo lifecycle hiện có.
- Side effect chưa rõ trạng thái phải giữ logical key và có reconciliation trước khi thực thi tiếp.
- Mọi nhánh phản hồi cần đi qua publication gate phù hợp. Transcript cuối phải khớp nội dung đã phát.
- Profile fact cần nguồn từ lời khách và lifecycle commit rõ. Dữ liệu thay đổi nhanh cần freshness riêng.
- Eval cần cô lập dữ liệu, tách grading metadata khỏi model, giữ baseline/full tương đương ở các tham số còn lại.
- Tối ưu latency cần giữ validation, ownership, privacy, persistence safety và các tool/API M2 đang có.

Các invariant được thể hiện ở nhiều layer hiện tại. Khi sửa một điểm cần trace cả caller, executor, tool, store và tests tương ứng. [Quy tắc repo](../AGENTS.md), [Executor](../backend/src/graph/tool_execution.py), [Store](../backend/src/memory/working/postgres_store.py)

## 18. Các điểm nhỏ nên đưa Claude rà soát sâu

Mức ưu tiên dưới đây là đề xuất phân tích dựa trên tác động. Chưa có patch hoặc ca tái hiện runtime trong lần khảo sát này.

| Ưu tiên            | Quan sát trong source                                                                                             | Tác động cần kiểm chứng                                                         | Hướng kiểm tra nhỏ, cụ thể                                                                                           |
| ------------------ | ----------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| Cao                | Planner có vault.messages, intake/reviewer/handoff decision dùng các lời gọi model riêng                          | Raw PII có thể ra provider ở đường ngoài planner                                | Mock từng model, chụp outbound messages với phone/name/address/CCCD lồng nhau                                        |
| Cao                | Nhóm session API có internal token dependency, chat và MCP mount có wiring riêng                                  | Phạm vi truy cập có thể rộng hơn README mô tả                                   | Gọi từng entrypoint có/thiếu token, kiểm reverse proxy và quyền tool qua MCP HTTP                                    |
| Cao                | HTTP MCP handler invoke tool trực tiếp, còn guest/date/ownership/effect guards có phần ở invoke_checked           | Caller MCP ngoài graph có thể đi qua tập guard khác                             | So sánh cùng request qua graph executor và HTTP MCP, nhất là order.status/update/create                              |
| Cao                | Live state có lock dictionary, in-flight claim session API theo turn ID                                           | Hai turn khác ID cùng session có thể đọc cùng state và ghi đè tiến triển        | Chạy hai request đồng thời trên một session, kiểm messages/slots/effects và thứ tự lưu                               |
| Cao                | Background commit là daemon Thread, runner đặt finalized sau schedule                                             | Process dừng có thể để episode/profile chưa commit, caller hiểu nhầm trạng thái | Tái hiện dừng process giữa response và save_episode, kiểm đường retry/finalize                                       |
| Cao                | Deletion được kích hoạt ở resolve_identity và xử lý một tập bảng/cột                                              | Deadline và phạm vi xóa có thể chưa bao phủ các bản sao                         | Kiểm turns.trace_json, tool logs, version history, orders/address, checkpoints, caches và thời gian không có request |
| Trung bình         | Budget turn bắt đầu trừ khi vào planner, reviewer gọi DeepSeek trực tiếp                                          | Total request có thể vượt ngân sách dự kiến và reviewer thành dependency riêng  | Mock slow intake/CRM/review, đo middleware spans và deadline từng stage                                              |
| Trung bình         | Planner fallback nhiều provider, output reviewer phụ thuộc DeepSeek                                               | Planner chạy được với Gemini/Groq nhưng phản hồi có thể liên tục fail review    | Cấu hình thiếu/hỏng DeepSeek, kiểm retry/fallback, thông báo và execution_status                                     |
| Trung bình         | Intake lỗi mặc định proceed, nhánh intake được finalize cho qua                                                   | Hành vi khi classifier lỗi hoặc bị prompt injection cần bằng chứng              | JSON sai, timeout, yêu cầu nội bộ/medical ghép với mua hàng và text quá dài                                          |
| Trung bình         | Order có thể được tạo với address null, reviewer yêu cầu order khi đồng ý mua                                     | Partial order có thể tồn tại trong khi khách vẫn cần xác minh giao hàng         | Theo flow UI/backend của đơn thiếu địa chỉ, cancellation, retry và khách đổi ý                                       |
| Trung bình         | Order validation PostgreSQL có nhánh mà SQLite bỏ qua                                                             | Unit test SQLite có thể chưa chứng minh invariant giá/tồn trên production       | Chọn test integration PostgreSQL cho quote mismatch, stock, identity và idempotency                                  |
| Trung bình         | Checkpointer được khởi tạo startup, chat dùng graph khác                                                          | Dependency startup và cờ trace có thể gây chẩn đoán sai                         | Cấu hình checkpointer lỗi, so trace.checkpointer với đối tượng graph được chạy                                       |
| Trung bình         | Profile queued commit và brief snapshot tồn tại ở các thời điểm khác nhau                                         | Phiên sau có thể thấy bộ nhớ khác tùy worker/process/restart                    | Đóng/mở phiên ngay, đổi worker hoặc restart trước commit                                                             |
| Trung bình         | Cache/evidence dùng args hash ở vài vị trí với normalization riêng                                                | Equivalent call có thể miss cache, điều kiện đổi có thể còn evidence cũ         | omitted/default/null args, qty=1, phone token decode, budget/address/cart thay đổi                                   |
| Trung bình         | memory.write kiểm span tồn tại nhưng key/value do model cung cấp                                                  | Span đúng có thể đi kèm fact diễn giải sai hoặc key lách denylist               | Ca number/boolean phủ định, quote người khác, key alias và correction/delete                                         |
| Trung bình         | Semantic retrieval lỗi có thể thành shortlist rỗng                                                                | Agent có thể hiểu sự cố thành thiếu sản phẩm                                    | Mock Qdrant/embedding down, giữ exact-name path và semantic path để so sánh                                          |
| Trung bình         | Policy facts parse Markdown và có thêm milestone/helper hardcode                                                  | Sửa policy có thể làm text/facts/reviewer bất đồng                              | Contract test từ policy file đến facts, tool response và reviewer case theo ngày                                     |
| Thấp               | Session/chat có hai contract replay/SSE, callback tool result bị bỏ ở wrapper                                     | Client có trải nghiệm event hoặc error code khác nhau                           | So sánh test JSON/SSE/replay cho cùng logical turn ở hai API                                                         |
| Thấp               | ASR load model mỗi request, service không truyền recorded_at                                                      | Tăng latency và thiếu neo ngày cho entity/callback ở API audio                  | Đo load/transcribe riêng, test audio có ngày tương đối qua endpoint                                                  |
| Thấp               | QueryRouter chưa có caller khác trong tìm kiếm backend/src, Mongo wiring và ProfileStore docstring còn dấu vết cũ | Người đọc dễ chọn sai entrypoint hoặc dựng thừa dependency                      | Tìm caller toàn repo trước khi đề xuất xóa hoặc sửa tài liệu                                                         |
| Thấp               | README còn mô tả profile sync Qdrant, USE_GROQ_PRIMARY và mặc định ngày trong API rộng hơn luồng code đã đọc      | Setup hoặc review có thể dựa vào hành vi cũ                                     | Đối chiếu từng caller/config rồi sửa đúng đoạn tài liệu lệch                                                         |
| Theo nghiệm thu M1 | Diagnostics/metrics có nhiều thành phần nhưng extractor metric_ready=false                                        | Báo cáo có thể bị diễn giải vượt bằng chứng                                     | Audit nhãn trên transcript thật và paired run trước kết luận RQR/CCR/TSR/HR                                          |

Điểm vào cho các hàng trên nằm ở `api/main.py`, `api/routers/graph_runner.py`, `graph/nodes/input_nodes.py`, `graph/nodes/safety_nodes.py`, `graph/tool_execution.py`, `mcp_servers/__init__.py`, `memory/working/postgres_store.py` và `graph/nodes/persistence_nodes.py`. [Backend source](../backend/src), [Test inventory](../backend/tests)

## 19. Bản đồ tests để kiểm chứng từng nhận định

| Phạm vi                                           | File nên đọc hoặc chọn chạy                                                                                     |
| ------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| Graph controls, safety, MCP, memory, deletion     | `backend/tests/unit/test_graph_controls.py`                                                                     |
| Identity, context, query, quote/order regressions | `backend/tests/unit/test_graph_regressions.py`                                                                  |
| Provider retry, usage, evidence và budget         | `backend/tests/unit/test_provider_evidence.py`                                                                  |
| Timing protocol và stage spans                    | `backend/tests/unit/test_latency_protocol.py`, `test_latency_p1.py`, `test_latency_report.py`                   |
| HTTP chat/SSE và session contracts                | `backend/tests/unit/test_api.py`, `backend/tests/integration/test_api_contracts.py`                             |
| Masking/trace/extractors                          | `backend/tests/unit/test_trace_export.py`, `test_trace_extractors.py`, `test_tool_observer.py`                  |
| PostgreSQL lifecycle và ownership                 | `backend/tests/integration/test_session_lifecycle.py`, `test_identity_enforcement.py`, `test_postgres_store.py` |
| Memory continuity                                 | `backend/tests/integration/test_customer_memory_retrieval.py`, `test_identity_brief_prompt.py`                  |
| Pool/checkpointer                                 | `backend/tests/integration/test_pool_recovery.py`, `test_checkpoint_postgres_live.py`                           |
| Catalog/RAG                                       | `backend/tests/unit/test_hybrid_retriever.py`, `backend/tests/integration/test_supabase_tools.py`               |
| ASR                                               | `backend/tests/unit/test_asr_service.py`, `test_asr_pipeline.py`                                                |
| Eval isolation và runner                          | `backend/tests/unit/test_scenario_runner.py`, `test_eval_collection.py`, `test_eval_call_identity.py`           |

Tên test chỉ thể hiện ý định kiểm tra. Nhiều test dùng mock nên cần đọc assertions và fixture trước khi suy ra coverage. Một số tên còn thuật ngữ implementation lịch sử như manifest/renderer. Bộ integration có thể cần dịch vụ thật. Lệnh và điều kiện chạy cần theo README và conftest tương ứng. [README kiểm thử](../README.md#kiểm-thử), [Backend tests](../backend/tests), [Conftest](../backend/tests/conftest.py)

## 20. Cách sử dụng bản bàn giao khi review

Claude nên bắt đầu từ builder → graph_runner → planner/tool_execution → business tools/store, sau đó đọc các test gắn với giả thuyết. Với mỗi đề xuất cải thiện, cần nêu hành vi hiện tại, điều kiện lỗi, vị trí code sở hữu invariant, thay đổi nhỏ đủ giải quyết và cách tái hiện hoặc kiểm chứng.

Các thay đổi có khả năng ảnh hưởng public API/schema, dependency, dữ liệu khó hoàn tác hoặc module đang có người phụ trách cần theo quy tắc phối hợp của repo. Người dùng quản lý branch, commit, push và PR. Việc review nên ưu tiên gap M1 và giữ tương thích các tool M2 đã có. [AGENTS.md](../AGENTS.md)

Các giới hạn đã xác định của bản bàn giao gồm khảo sát tĩnh trên HEAD nêu ở đầu tài liệu, chưa xác minh database triển khai và chưa chạy test/benchmark. Kết luận hiệu năng, độ chính xác model, KPI, xóa dữ liệu hoàn tất và transport MCP HTTP cần bằng chứng execution riêng.
