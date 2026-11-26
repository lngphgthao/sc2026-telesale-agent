# Kế hoạch nâng cấp Agent Harness: Gateway, Router, Specialized Planner

Đối chiếu ngày **2026-11-24**, branch `fix/graph`, HEAD `6736342`. Đây là **đề xuất**, chưa phải implementation. Mỗi hạng mục được đối chiếu với code hiện tại để trả lời: đã có chưa, làm được không, nên làm theo cách nào. Luồng graph chi tiết hiện tại xem [graph_flow.md](graph_flow.md); ownership layer xem [architecture.md](architecture.md).

## Trạng thái triển khai (2026-11-26)

| Phase | Trạng thái |
|---|---|
| P0 Gateway | Đã làm: rate limit, chống gửi trùng, che PII access log |
| P1 Tài liệu | Đã cập nhật mục 3 và 3.1 của [graph_flow.md](graph_flow.md) |
| P2 Dispatcher | Đã làm ở shadow mode; số misroute cần đo trên bộ eval đủ lớn |
| P3 Specialized Planners | Thử nghiệm sau cờ `SPECIALIZED_PLANNERS`, mặc định tắt (kết quả bên dưới) |
| P4 Fast Ack | Đã làm, bật mặc định |
| P5 AuthN | Chưa làm, cần nhóm duyệt |
| P6 Memory conflict | Đã làm: gắn cờ từ lịch sử version, không đổi schema DB |
| P7 Q&A Agent | Thử nghiệm sau cờ `QA_AGENT_ENABLED`, mặc định tắt (kết quả bên dưới) |

### Đo thử P3 và P7 (2026-11-26)

40 kịch bản (7 public sample và 33 từ `data_gen`), cấu hình `full`, một lần chạy mỗi biến thể, ba biến thể chạy song song. Cột dưới đây là 33 kịch bản mà cả ba cùng hoàn tất.

| Chỉ số | Tắt | P3 | P3 + P7 |
|---|---:|---:|---:|
| TSR | 23/33 | 23/33 | 23/33 |
| CCR % | 60,2 | 61,4 | 62,5 |
| RQR % | 2,9 | 7,1 | 5,9 |
| HR giá/khuyến mãi % | 8,3 | 7,1 | 9,0 |
| Total p50 / p95 ms | 5945 / 12444 | 6184 / 11847 | 7709 / 14327 |
| Lời gọi LLM mỗi lượt | 4,02 | 4,09 | 5,70 |
| Output token | 37252 | 36559 | 46992 |

Đọc kèm các giới hạn:

- DeepSeek hết số dư giữa chừng nên khoảng hai phần ba lượt chạy bằng `gpt-4.1-mini`; OpenAI hết credit ở cuối lượt P3 + P7 (mất 7 kịch bản).
- Một lần chạy, mẫu nhỏ: chênh một hai kịch bản hoặc một câu hỏi thừa nằm trong nhiễu.
- Nhãn `questions`/`claims` là heuristic, chưa rà tay; chất lượng câu chữ của P7 chưa được chấm.
- TTFT đo token đầu của bản nháp planner nên không phản ánh phần chờ thêm của P7; xem total.

Kết luận tạm: giữ cả hai ở trạng thái tắt. P3 không cho thấy cải thiện đo được; P7 tăng rõ latency và số lời gọi mà không tăng TSR. Muốn quyết định thì đo lại bằng một model duy nhất, đủ số dư.

Phần còn lại của tài liệu là bản đề xuất ngày 2026-11-24, giữ nguyên.

Kết luận ngắn:

- Khoảng một nửa đề xuất **đã có trong code** dưới tên khác (Policy Guardrail = `tool_gates`, Retrieval Gate = `lookup_gate` + `prefetch`, Tool Dedup = `evidence`, Output Guardrail, Handoff, Langfuse). Việc cần làm là gom lại và đặt tên rõ, không viết mới.
- **Gateway** là phần thiếu rõ nhất: chưa có xác thực người dùng cuối, chưa có rate limit cho request vào. Làm được ở layer API, không cần đụng graph.
- **Router + Specialized Planner** làm được bằng cách mở rộng node `input_guardrail` hiện có và tách prompt/toolset của `plan_step`, **không** thêm một LLM call mới cho mỗi lượt.
- **Q&A Agent chạy song song Planner** chỉ nên làm ở dạng câu xác nhận nhanh theo template, không phải một LLM thứ hai.

## 1. Sơ đồ hiện tại (as-is)

Vẽ theo `build_graph()` trong [builder.py](../backend/src/graph/builder.py) và router `/chat`.

```mermaid
flowchart TD
    C([Khách: web chat / Telegram / ASR]) --> FE[Next.js proxy<br/>allowlist route]
    FE -->|X-Internal-Token| API[FastAPI /chat<br/>retry_key, turn_id, eval claim]
    API --> IG

    subgraph G[LangGraph turn]
        IG[input_guardrail<br/>intake: proceed / refuse / medical /<br/>handoff / greetings / disclose_ai]
        IG -->|proceed| NI[normalize_input]
        IG -->|medical, human| HO[handoff_to_human]
        IG -->|trả lời ngay| FR
        NI --> RI[resolve_identity]
        RI -->|thiếu / mơ hồ| RQ[request_identity] --> FR
        RI -->|system_error, hết lượt| HO
        RI --> CB[build_call_brief]
        CB --> PF[prefetch<br/>quote / stock / policy deterministic]
        PF --> PL[plan_step<br/>1 planner, toàn bộ tool]
        PL -->|tool_calls| VT[validate_tool_calls<br/>tool_gates: consent, COD, handoff]
        VT --> TL[tools<br/>evidence reuse]
        TL --> PL
        PL -->|draft| OG[output_guardrail<br/>review + claim_check]
        OG -->|ok| FR[finalize_reply]
        OG -->|sai| RT[retry_node]
        OG -->|lookup thiếu| VT
        OG -->|hết budget| SF[safe_fallback] --> FR
        RT --> PL
        RT --> HO
        RT --> SF
        HO --> FR
        FR --> PT[persist_turn]
    end

    PT --> R([Phản hồi stream về khách])
    PT -. hậu kỳ .-> EP[session commit<br/>episode, profile, mem0 outbox]
```

Hai điểm sơ đồ trong bản đề xuất gốc vẽ chưa khớp code:

1. **Router đứng trước Identity**, không phải sau. `input_guardrail` chạy trước `resolve_identity` có chủ ý: câu hỏi giá nhập, y tế, chào hỏi được xử lý mà không bắt khách khai tên/số điện thoại. Router chi tiết (tư vấn / đặt đơn / chăm sóc) cần call brief nên phải đặt **sau** `build_call_brief`. Vì vậy cần tách thành hai bước: intake thô trước identity và dispatcher sau brief.
2. **Q&A Agent không nằm trên đường chính.** Nếu Q&A Agent nhận mọi lượt rồi mới gọi Router, mỗi lượt tốn thêm một LLM call. Q&A Agent chỉ nên chạy song song để phát câu xác nhận, và là bước diễn đạt kết quả cuối.

## 2. Sơ đồ đề xuất (to-be)

Màu: xám = đã có, xanh = mở rộng code hiện có, cam = mới.

```mermaid
flowchart TD
    C([Khách: web chat / Telegram / ASR]) --> GW

    subgraph GWY[Gateway: API layer, ngoài graph]
        GW[AuthN / SSO<br/>Supabase Auth hoặc token kênh] --> RL[Rate limit<br/>theo customer, session, IP]
        RL --> DD[Dedup / Idempotency<br/>retry_key, fingerprint, debounce]
        DD --> PII[PII tagging<br/>mask log + trace, không mask payload]
    end

    PII --> IG

    subgraph H[Agent Harness: LangGraph]
        IG[Input Guardrail + Intake Router<br/>deterministic trước, LLM sau]
        IG -->|refuse / greet / AI| QA
        IG -->|medical, xin người| HO[Human Handoff]
        IG -->|proceed| ID[Identity + Call Brief]
        ID --> DP{Planner Dispatcher<br/>intent + brief, deterministic}
        DP -. song song .-> ACK[Fast Ack<br/>template, không LLM]
        DP --> RG[Retrieval Gate<br/>Memory + Policy RAG + prefetch]
        RG --> P1[Consultation Planner<br/>catalog, quote, promo, stock]
        RG --> P2[Order Planner<br/>slot, xác nhận, order.create]
        RG --> P3[Customer Care Planner<br/>phản đối, callback, khiếu nại]
        P1 & P2 & P3 -->|tool_calls| PG[Policy Guardrail<br/>tool_gates + shared_rules]
        PG --> TX[Tool Execution<br/>MCP / in-process, evidence dedup]
        TX -->|ExecutionResult| P1 & P2 & P3
        P1 & P2 & P3 -->|cần thêm thông tin| QA
        P1 & P2 & P3 -->|hoàn thành| QA[Q&A Agent<br/>diễn đạt kết quả đã xác thực]
        QA --> OG[Output Guardrail]
        OG -->|sai| P1
        OG -->|ok| FR[finalize + persist]
        PG -->|vượt thẩm quyền| HO
        HO --> FR
    end

    ACK -.-> R
    FR --> R([Phản hồi cho khách])
    FR -. hậu kỳ .-> MM[Memory Consolidation<br/>fact validation, conflict]

    subgraph OPS[LLMOps]
        TR[Langfuse trace + timing] --> EV[Offline eval<br/>run_scenarios, judge]
        EV --> RGT[Release gate<br/>CI regression]
    end
    H -. trace .-> TR

    classDef have fill:#eee,stroke:#888,color:#222
    classDef extend fill:#dbeafe,stroke:#2563eb,color:#111
    classDef new fill:#ffedd5,stroke:#ea580c,color:#111
    class ID,PG,TX,OG,HO,FR,TR,EV have
    class IG,RG,QA,MM,DD,PII,RGT extend
    class GW,RL,DP,ACK,P1,P2,P3 new
```

Chú thích cạnh `OG -->|sai| P1`: retry quay lại đúng planner đã sinh draft (vẽ một cạnh cho gọn).

Cấu trúc thư mục đích, chỉ để định hướng. Các agent là **node hoặc subgraph LangGraph**, không phải service riêng:

```
backend/src/
├── api/gateway/          # mới: auth, rate_limit, dedup, pii_tagging (middleware/dependency)
└── graph/
    ├── nodes/input_nodes.py   # Intake Router (mở rộng input_guardrail)
    ├── router.py              # mới: Planner Dispatcher deterministic
    ├── planners/              # mới: consultation, order, care (prompt + tool scope)
    ├── nodes/planner.py       # giữ plan_step làm engine chung
    ├── tool_gates.py          # Policy Guardrail (đã có)
    ├── lookup_gate.py, nodes/prefetch.py   # Retrieval Gate (đã có)
    ├── evidence.py            # Tool dedup (đã có)
    └── nodes/safety_nodes.py  # Output Guardrail, Handoff (đã có)
```

## 3. Đánh giá từng hạng mục

Mức khả thi: **Có sẵn** = đã có, chỉ cần đặt tên hoặc gom lại · **Dễ** = dưới 2 ngày, ít rủi ro · **Vừa** = cần test hồi quy eval · **Cân nhắc** = có đánh đổi lớn, cần nhóm quyết.

### 3.1 Gateway

| Hạng mục | Hiện trạng trong code | Khả thi | Cách làm đề xuất |
|---|---|---|---|
| Xác thực người dùng (AuthN/SSO) | Chỉ có `X-Internal-Token` giữa Next.js và FastAPI ([dependencies.py](../backend/src/api/dependencies.py)). Proxy Next.js ([route.ts](../frontend/src/app/api/[...path]/route.ts)) không xác thực người dùng cuối; ai mở được frontend đều gọi được API. | **Vừa** | Xác thực ở Next.js (middleware) bằng Supabase Auth vì đã dùng Supabase; proxy chuyển `user_id` đã xác thực qua header ký HMAC. Telegram xác thực bằng secret webhook. Cần nhóm duyệt vì thêm dependency và đổi luồng đăng nhập UI. |
| Phân quyền (AuthZ) | Chưa có vai trò. | **Cân nhắc** | Chỉ cần nếu demo có nhiều vai trò (agent, supervisor, admin). M1 không yêu cầu; để sau. |
| Bảo vệ PII | Đã có nhiều lớp: `PrivacyVault` thay PII bằng `[PRIVATE_n]` trước khi gửi model ([privacy.py](../backend/src/graph/privacy.py)), `PrivacyLogFilter` che log, `memory/pii.py`, `trace_export.mask`. | **Có sẵn**, bổ sung **Dễ** | **Không mask payload ở gateway**: `resolve_identity` và tool cần số điện thoại thật. Gateway chỉ gắn nhãn (phát hiện có PII) và đảm bảo access log, error message, Langfuse không chứa raw PII. Việc mask thật vẫn đặt ở ranh giới model, như hiện nay. |
| Rate limiting | Chỉ có throttling phía provider LLM ([provider_calls.py](../backend/src/graph/provider_calls.py)). Chưa giới hạn request vào `/chat`. | **Dễ** | Token bucket in-memory theo `customer_id`/`session_id` và IP, dạng FastAPI dependency, không thêm dependency. Trả `429` kèm `Retry-After`. Bỏ qua request eval đã có `X-SC2026-Eval-Token`. Nếu chạy nhiều worker thì chuyển sang Postgres/Redis. |
| Lọc trùng lặp | Đã có: `retry_key` → `allocate_turn_id` (cùng key trả cùng turn), `request_fingerprint`, eval `claim_request` trả kết quả cache. | **Có sẵn**, bổ sung **Dễ** | Thêm debounce: cùng `session_id` + cùng nội dung trong N giây mà không có `retry_key` thì trả lượt đang chạy thay vì chạy graph lần hai (khách bấm gửi hai lần, ASR lặp đoạn). Không retry mù write chưa rõ đã commit (quy tắc repo). |

### 3.2 Routing và Agent

| Hạng mục | Hiện trạng | Khả thi | Cách làm đề xuất |
|---|---|---|---|
| Intake Router (intent thô) | `input_guardrail_node` đã là router: regex deterministic (giá nhập, y tế) rồi model `classify_intake` chọn action. | **Có sẵn** | Giữ nguyên, đổi tên trong tài liệu thành Intake Router. Không thêm LLM call. |
| Planner Dispatcher (intent nghiệp vụ) | Chưa có; một `plan_step` dùng toàn bộ tool. | **Vừa** | Hàm deterministic sau `build_call_brief`: dùng `lookups` từ intake, `pending_need`, `open_order_gaps`, từ khóa đặt hàng/khiếu nại để chọn `consultation` / `order` / `care`. Không chắc thì về `consultation` (planner tổng quát nhất). Ghi lựa chọn vào state và trace để đo misroute. |
| Specialized Planners | `plan_step` một prompt lớn ([planner.py](../backend/src/graph/nodes/planner.py), ~1.000 dòng). | **Vừa** | Giữ `plan_step` làm engine, mỗi planner là **cấu hình**: đoạn prompt riêng + danh sách tool được phép (tận dụng ý tưởng `eval/tool_scope.py`). Lợi ích: prompt ngắn hơn, giảm gọi nhầm tool. Rủi ro: khách đổi ý giữa lượt ("ừ vậy chốt luôn") thì Order Planner phải được gọi; cho phép planner trả `switch_planner` một lần mỗi lượt. |
| Q&A Agent (diễn đạt) | Planner tự viết câu trả lời; `write_customer_text` đã tách một phần. | **Cân nhắc** | Tách hẳn thành node thứ hai làm tăng latency một LLM call mỗi lượt. Đề xuất: chỉ tách khi planner trả kết quả có cấu trúc (`ExecutionResult`) và đo được chất lượng câu cải thiện trên eval. |
| Fast Ack song song | Đã có streaming theo segment (`TurnRuntime.emit` → SSE `delta`). | **Dễ** | Khi dispatcher chọn planner có tool chậm, emit một câu template ("Dạ, em kiểm tra giúp mình ngay ạ.") trước khi planner chạy. Không dùng LLM. Với kênh voice cần kiểm tra câu ack không bị `output_guardrail` và eval tính là câu trả lời. |
| Human Handoff | `handoff_to_human_node` + `handoff_gate`. | **Có sẵn** | Không đổi. |

### 3.3 Runtime, Knowledge và Safety

| Hạng mục | Hiện trạng | Khả thi | Ghi chú |
|---|---|---|---|
| Retrieval Gate | `lookup_gate.py` (câu hỏi cần tra) + `prefetch_node` (quote/stock/policy deterministic). | **Có sẵn** | Thêm điều kiện bỏ qua memory retrieval cho lượt chào hỏi/xác nhận ngắn, nếu đo thấy tốn thời gian. |
| Tool Deduplication | `evidence.py`: `evidence_key`, `reusable_evidence` theo session/customer/ngày/điều kiện. | **Có sẵn** | Không đổi. |
| Policy RAG | `memory/semantic_rag/policy_catalog.py`, hybrid search. | **Có sẵn** | Tách tên rõ khỏi Memory Retrieval trong tài liệu, như bảng ở mục 4. |
| Policy Guardrail | `tool_gates.py` (consent đặt đơn, handoff, bind policy) + `tools/shared_rules.py` (`COD_LIMIT_VND = 10_000_000`, ngày lễ, vùng giao). | **Có sẵn** | Quy định cứng tiếp tục là code deterministic, không giao cho LLM hay RAG. |
| Output Guardrail | `output_guardrail_node` + `claim_check.py` + `internal_disclosure_reasons`. | **Có sẵn** | Không đổi. |
| Structured ExecutionResult | Tool trả JSON, planner đọc `ToolMessage`. | **Vừa** | Cần nếu tách Q&A Agent. Có thể để sau. |
| Procedural Memory (skills) | Chưa có. | **Cân nhắc** | Prompt theo planner ở mục 3.2 đã đáp ứng phần lớn nhu cầu. |

### 3.4 Memory, Observability, LLMOps

| Hạng mục | Hiện trạng | Khả thi | Ghi chú |
|---|---|---|---|
| Memory Consolidation | `persist_call_node` tổng hợp episode, profile có version, `mem0_outbox`. | **Có sẵn** một phần | Fact validation / conflict resolution: thêm quy tắc "giá trị mới khác giá trị cũ thì giữ cả hai version và đánh dấu xung đột". **Vừa.** |
| Trace, latency, token | Langfuse ([langfuse.md](langfuse.md)), `timing.py`, `provider_calls` ghi usage. | **Có sẵn** | Bổ sung tag `planner=...`, `router_decision=...`. Đo tách **TTFT**, **thời gian câu ack** và **task completion latency**. |
| Offline eval, regression | `eval/run_scenarios.py`, `judge.py`, `latency_report.py`, CI. | **Có sẵn** | Thêm chỉ số misroute rate của dispatcher. |
| Release gate, rollback | CI chạy test; Langfuse prompt có version. | **Vừa** | Gate: không merge nếu eval subset tụt quá ngưỡng nhóm chọn. Rollback prompt bằng label Langfuse. |

## 4. Memory Retrieval và Policy RAG

| Tiêu chí | Memory Retrieval | Policy RAG |
|---|---|---|
| Mục đích | Hiểu khách hàng | Hiểu quy định doanh nghiệp |
| Dữ liệu | Profile facts, episode, lịch sử gọi | FAQ, chính sách, quy trình |
| Phạm vi | Theo từng khách | Dùng chung |
| Code | `memory/profile`, `memory/episodic`, call brief | `memory/semantic_rag/policy_catalog.py` |
| Dùng bởi | Call Brief, Planner | Planner, Policy Guardrail (tham chiếu) |

Hạn mức 10 triệu, xác nhận đặt hàng, idempotency vẫn kiểm bằng code, không dựa vào RAG.

## 5. Lộ trình đề xuất

Thứ tự theo giá trị so với rủi ro. Mỗi phase là một PR riêng theo quy tắc repo.

| Phase | Nội dung | Khả thi | Phụ thuộc | Kiểm tra |
|---|---|---|---|---|
| **P0. Gateway cơ bản** | Rate limit, debounce trùng lặp, rà PII trong access/error log | Dễ | Không | Unit test dependency; test 429; test gửi trùng |
| **P1. Tài liệu hoá** | Cập nhật `graph_flow.md` theo tên mới (Intake Router, Retrieval Gate, Policy Guardrail) | Dễ | Không | Review tài liệu |
| **P2. Dispatcher + trace** | Planner Dispatcher chỉ ghi quyết định vào trace, **chưa đổi hành vi** (shadow mode) | Dễ | Không | Đo misroute trên eval hiện có |
| **P3. Specialized Planners** | Tách prompt + tool scope theo planner, bật dispatcher | Vừa | P2 cho thấy misroute thấp | Eval full so với baseline, cùng model và tham số |
| **P4. Fast Ack** | Câu xác nhận template qua SSE | Dễ | P2 | Đo TTFT, ack time, completion latency tách riêng |
| **P5. AuthN** | Supabase Auth ở Next.js, chuyển `user_id` có ký | Vừa | Nhóm duyệt dependency và luồng UI | Test proxy từ chối khi chưa đăng nhập |
| **P6. Memory conflict** | Đánh dấu fact xung đột | Vừa | Không | Unit test profile store |
| **P7. Q&A Agent tách riêng** | Chỉ khi P3 ổn và có ExecutionResult | Cân nhắc | P3 | So latency và chất lượng câu |

Không khuyến nghị: mỗi agent là một service hoặc một LLM riêng ngay từ đầu; Q&A Agent đứng trước Router trên đường chính; mask PII ở gateway trước khi vào graph.

## 6. Rủi ro cần theo dõi

- **Latency**: mỗi LLM call thêm khoảng 0,5–2 giây. Dispatcher và Fast Ack phải deterministic.
- **Misroute**: khách đổi ý giữa chừng. Có fallback về planner tổng quát và cho đổi planner một lần.
- **Eval so sánh công bằng**: khi bật P3, baseline và bản mới phải cùng test, model, tham số ([eval/README.md](../eval/README.md)).
- **Rate limit chặn eval**: miễn trừ request có eval token hợp lệ.
- **Gateway PII mask quá sớm** sẽ làm hỏng nhận diện khách; giữ mask ở ranh giới model và log.
