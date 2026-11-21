# Đối chiếu repo với đề gốc

Ngày rà soát: 2026-11-08. Baseline yêu cầu: [docs/spec/requirements.md](spec/requirements.md), đã đối chiếu lại với Markdown chính thức ngày 2026-11-08. Hiện trạng bên dưới lấy từ **đọc tĩnh checkout, gồm thay đổi chưa commit**; không chạy backend, LLM, DB, ASR hay benchmark trong lần này. Không suy trạng thái từ `AGENTS.md` cũ. Tài liệu/schema bổ sung trong `data/` được ghi nhận là tài sản repo, không dùng để sửa yêu cầu đề gốc.

Ký hiệu: **Có** = thấy implementation/artifact cho phần nêu; **Một phần** = có thành phần nhưng thiếu coverage/bằng chứng; **Thiếu** = không tìm thấy trong phạm vi đã kiểm; **Chưa kiểm chứng** = cần chạy hoặc dữ liệu ngoài checkout. Không ký hiệu nào đồng nghĩa đã pass nghiệm thu runtime.

Bảng cập nhật tiến độ thường xuyên: [btc-progress.md](btc-progress.md). Lần đối chiếu này giữ các kết luận đọc tĩnh trước; chỉ kiểm lại nguồn, inventory scenario/audio/run và các điểm MCP/ASR/improvement đã nêu, không xác minh lại mọi dòng code.

## 1. Kết luận chính

Repo đã có web Next.js, FastAPI/LangGraph, tools, memory PostgreSQL/Qdrant, ASR local, MCP mount và bộ chạy eval. Không còn đúng khi nói “chưa có runner/evaluator/public sample”. Khoảng trống lớn nhất để chứng minh M1 là dataset/audio hoàn chỉnh, báo cáo paired baseline có nhãn đáng tin cậy, feedback loop xuyên các lần chạy, trước/sau vòng 0/1 và bộ artifact bàn giao thực tế. **Chưa đủ bằng chứng kết luận M1 hoàn tất.**

Không dùng thư mục rỗng `mcp_memory/` hay `mcp_catalog/` để kết luận không có MCP: implementation nằm ở module cha. Tương tự, config dataset không là dataset đã sinh.

## 2. Ma trận yêu cầu → bằng chứng → khoảng cách

| ID | Trạng thái đọc tĩnh | Bằng chứng trong repo | Khoảng cách/cần kiểm chứng |
|---|---|---|---|
| R01 | Một phần | `data_gen/`, `generated/scenario-dataset/`, `tests/test_set/` | Chưa thấy corpus ≥120 transcript đã chấp nhận; test inputs không tự là hội thoại agent hoàn chỉnh |
| R02 | Thiếu ở thư mục đã kiểm | `data/asr/` và `generated/scenario-dataset/`: 0 file audio theo phần mở rộng đã quét | Cần ≥40 cuộc audio, duration ≥1h |
| R03 | Một phần | Bộ team có 32 scenario ≥2 phiên | Cần đếm ≥30 khách phân biệt trong corpus đã chấp nhận, không đồng nhất scenario với khách |
| R04 | Một phần | `channel`/`channel_identity` ở calls trong test; resolver đa định danh | Chưa đếm ≥10 khách thực sự có cả audio call và chat trong corpus |
| R05 | Một phần | Catalog/policy trong `data/`, tool repository; dataset config đúng mốc | Chưa kiểm kê SKU/industry/giọng hai miền đạt trong corpus |
| R06 | Một phần | Bộ test team có 11 nhãn persona phân biệt | Nhãn không chứng minh hành vi và coverage corpus M1 đã review |
| R07 | Một phần | `backend/src/services/asr_service.py`, `backend/src/asr/`; `data_gen` lệnh `asr` | API dùng Zipformer RNNT; pipeline dataset chấm bằng cùng engine; không thấy metric ≥20 audio |
| R08 | Một phần; phân cấp cần xác nhận S02 | `backend/src/asr/entity_primitives.py`, `callback_time.py`, `entity_extraction.py` | Cần chạy ca tiền/SĐT/ngày, kiểm tra cùng đường chat/audio |
| R09 | Một phần | `backend/src/graph/nodes/input_nodes.py` và ASR normalization | Chưa có đo chất lượng coverage tổng quát |
| R10 | Một phần | Graph state/context, ASR entity extraction, persistence | Chưa nghiệm thu toàn bộ intent/slot/outcome trên corpus |
| R11 | Một phần | `graph/privacy.py` có vault và địa chỉ; planner encode/mask trước gọi model; `memory/pii.py` | Hai helper phạm vi khác nhau; cần audit toàn bộ log/persistence/provider/error, không kết luận không mask từ formatter thô |
| R12 | Có implementation | `memory/working/postgres_store.py`, `profile/profile_store.py`, `nodes/persistence_nodes.py`, graph builder | Cần demo lifecycle xuyên phiên trên DB thật |
| R13 | Có implementation | `save_profile_facts` cập nhật `current_value`, status và version; kiểm tra owner | Đã có supersession, không cần ép cột active=0; cần runtime xác minh mọi đường ghi/read |
| R14 | Có implementation | Resolver input nodes; tests identity/session lifecycle | Chưa chạy hai cuộc thật trong lần rà soát |
| R15 | Có implementation | `build_call_brief_node`, precompute cuối phiên và refresh | Cần đối chiếu field đúng lịch sử và ≤5s |
| R16 | Một phần | Planner cấm hỏi mở slot hợp lệ; context/brief và guardrail | Chưa có RQR/CCR thực chứng minh hành vi |
| R17 | Có implementation | `tools/tool_repository.py`: CRM/catalog/inventory/order và giá tool | Có validate giá/tồn trước order; chưa kiểm tra toàn bộ parity/production bằng run |
| R18 | Một phần | `graph/builder.py`, `tool_execution.py`, safety nodes: retry/fallback/handoff; context budget | Cần thử lỗi real và đảm bảo reply không phát trước safety; chưa đo |
| R19 | Chưa kiểm chứng | Eval trace capture có TTFT/Total, UI/ASR/API có đường chạy | Không thấy report p95/Brief hay bằng chứng demo một phiên trong lần này |
| R20 | Một phần | `mcp_servers/__init__.py` tạo FastMCP crm/catalog/memory; `api/main.py` mount; dependency `mcp` | Harness gọi tool in-process; chưa chạy MCP discovery/call/lifecycle, mount có thể fail rồi chỉ log |
| R21 | Có cấu trúc test | `tests/test_set/`: 51 scenario, 32 có 2–3 calls, 30 gắn hard_case; public: 7 scenario | Chưa audit assertion/kỳ vọng từng call và nội dung nhãn khó; cần kiểm tra bằng parser |
| R22 | Một phần | `eval/check_dataset.py`, `run_scenarios.py`, `validate_trace.py`, `evaluate.py` | Có evaluator in bảng bằng một lệnh sau trace; cần chạy để chứng minh tái lập. Workflow nhiều bước không tự là vi phạm C.4; lệnh điều phối toàn pipeline là tiện ích đề xuất, không phải yêu cầu BTC riêng |
| R23 | Một phần | `backend/src/eval/trace_extractors.py`, `trace_capture.py`, exporter, evaluator BTC trong `data/eval_btc/` | Extractor heuristic được runner ghi cần audit; chưa có nhãn qualified và ASR metrics |
| R24 | Có cơ chế, thiếu kết quả | Scope/isolation trong `backend/src/eval/`; runner hai config; compare manifests | Chưa thấy paired run/report; cần kiểm tra fallback model có làm lệch cặp run |
| R25 | Chưa kiểm chứng | `eval/evaluate.py` có so ngưỡng | Không có metric thật để kết luận đạt |
| R26 | Một phần | Outcome lưu qua persistence và điểm có thể sinh từ eval | Chưa thấy thu/gắn hai nguồn feedback vào quá trình cải tiến thực |
| R27 | Thiếu bằng chứng loop | `backend/src/improvement_loop/__init__.py` rỗng; tìm theo knowledge_gap/exemplar không thấy pipeline runtime hoàn chỉnh | Chưa thấy tự ghi gap → nội dung duyệt → test mới → lần sau dùng; guardrail retry không thay loop |
| R28 | Thiếu artifact | Không có `eval/runs/`; `runs/` hiện có log/DB Telegram, chưa tìm thấy paired benchmark report | Chưa thấy vòng 0/1 cùng golden set, change/approval record |
| R29 | Có implementation | Frontend workspace/customer; `context-panel.tsx` brief; API customers memory events; transcriptions | Chưa kiểm UI end-to-end; trạng thái Git hiện tại không là bằng chứng nghiệm thu |
| R30 | Chưa kiểm chứng | Session API và smoke test trong `tests/test_docker_stack.py` | Chưa có demo hai cuộc + eval trực tiếp được quan sát |
| R31 | Có đường phù hợp | ASR service local; planner dùng API model có sẵn | Không thấy bằng chứng fine-tune; không phải audit toàn bộ lịch sử dự án |
| R32 | Chưa kiểm chứng | Chưa có audio ở hai thư mục đã quét; privacy helpers có | Cần provenance/consent khi bổ sung audio; vắng audio không chứng minh consent |
| R33 | Một phần | Planner prompt: tiếng Việt, xưng hô, trung thực AI | Cần test hội thoại thực; instruction không là bằng chứng output luôn tuân thủ |
| R34 | Có hướng dẫn | README, compose, scripts seed/migration, docs/development | Chưa chạy clean setup, seed hay kiểm secrets trong lần này |
| R35 | Một phần | Có tài liệu kỹ thuật; bộ `docs/spec/` mới và report template | Chưa thấy báo cáo đo/10 lỗi thật/video/slide đã xuất; website chưa nghiệm thu |
| R36 | Một phần | Kiến trúc phân lớp, config provider và DB | Chưa thấy ước tính chi phí/cuộc/tác động có dữ liệu; không suy từ token config |

## 3. Inventory đọc trực tiếp

Đếm JSON có cấu trúc `calls` dạng object, không dựa số liệu cũ trong AGENTS:

| Bộ | Scenario | Calls | Customer turns | Scenario có 2–3 calls | Gắn hard_case |
|---|---:|---:|---:|---:|---:|
| `tests/test_set/` | 51 | 86 | 380 | 32 | 30 |
| `data/test_set/public_sample/` | 7 | 13 | 39 | 6 | 3 |

Đây là số cấu trúc, chưa phải số scenario chạy đạt, khách distinct hay transcript hoàn chỉnh. Public sample 39 lượt không tự chứng minh cỡ mẫu hiệu năng đủ đại diện. Không thay yêu cầu ≥120 transcript bằng 380 lời khách.

`generated/scenario-dataset/`: không thấy JSON trong các thư mục `scenarios`, `scenarios_dryrun`, `scenarios_metadata`; `pilot_text` có một JSON trong cây con; `reports` có `POLICY_AUDIT.json`. Không thấy thư mục transcript accepted/manifest chứng minh đủ corpus. Có thể dữ liệu nằm ngoài checkout hoặc đã gitignore; phải cung cấp artifact để xác nhận, không kết luận toàn dự án chưa từng sinh.

Quét audio `.wav/.mp3/.flac/.m4a` tại `data/asr/` và `generated/scenario-dataset/` trả 0. Chỉ thấy ground truth ở `data/asr/`. Không quét máy người dùng hoặc cloud. Không thấy `.pptx/.mp4/.webm` trong inventory repo được kiểm; outline mới không thay slide/video hoàn chỉnh.

## 4. Các kết luận cũ cần thay

| Nội dung AGENTS cũ | Kết quả rà soát này |
|---|---|
| Chưa có runner/evaluator/public sample | Đã có `eval/run_scenarios.py`, `data/eval_btc/reference_eval.py`, public sample |
| Callback là stub | `schedule_callback` có shift lịch và transaction DB; chưa nghiệm thu quy tắc |
| Chưa thấy order boundary kiểm giá/COD | Có quote/stock revalidation và shared_rules COD; không coi COD limit là yêu cầu đề chính thức |
| Episodic dùng `hen_lai` | Persistence hiện dùng `hen_goi_lai`; không giữ cáo buộc cũ |
| Profile chưa thấy vô hiệu cũ | Store có current_value/status/version, đáp ứng ý tưởng supersession bằng mô hình khác |
| Năm chỉ số chưa rõ số thứ năm | WER/CER kèm Entity Accuracy theo C.4/A.5 |
| M1 ≥150 cuộc/12 persona | Đề chính thức là ≥120 transcript/3 persona, cộng các quota audio/khách/ngành |
| Xóa dữ liệu, TTL, mọi tool nâng cao đều M1 | Trong đề chính thức các mục này thuộc M2; policy bổ sung có thể yêu cầu mạnh hơn |
| Hai vòng cải tiến đồng nghĩa hai lần sửa | Đề đủ vòng 0 rồi vòng 1; M2 ≥3 vòng |

Các contract BTC bổ sung hiện có như `on=call_date`, lịch giả lập, chính sách COD/KM và schema trace vẫn cần tôn trọng khi chạy harness đó; chúng được giữ ở AGENTS như **quy tắc repo**, không được gán nhầm nguồn đề chính thức.

## 5. Thứ tự xử lý gap đề xuất — chưa sửa code

1. **P0 — khóa baseline yêu cầu:** đã dùng Markdown chính thức; còn xác nhận phân cấp ITN tại S02 và tách contract chấm bổ sung. Kiểm corpus tồn tại ngoài checkout trước khi sinh thêm.
2. **P0 — dữ liệu/audio:** hoàn tất transcript/audio đã review và manifest đủ R01–R06, R32; dùng đúng ASR runtime cho báo cáo ≥20 file.
3. **P0 — bằng chứng continuity/MCP:** chạy hai cuộc khách thật synthetic, verify memory đổi ý và MCP discovery/call/lifecycle; ghi giới hạn in-process trung thực.
4. **P0 — benchmark:** audit extractor, paired run không rò memory, đủ assertion, A.6 và latency; ghi 10 lỗi thật. Không công nhận metric nếu labels provisional.
5. **P0 — feedback:** triển khai/kiểm chứng ít nhất một loop với hai nguồn feedback và người duyệt, đo vòng 0/1 cùng golden set.
6. **P1 — bàn giao:** clean setup, demo website, video 5–8 phút, slide ≤15 trang, chi phí/tác động. Chỉ sau đó mở M2.

## 6. Giới hạn của lần rà soát

Không chạy pytest/build, không mở website, không gọi LLM/ASR/DB, không đọc `.env`, không chạy seed/migration và không tạo metric giả. Các test hiện diện là bằng chứng intent/coverage thiết kế, chưa phải kết quả xanh. Không truy tìm dữ liệu ngoài repo. Các thay đổi frontend sẵn có được giữ nguyên và chỉ đọc như snapshot đang làm việc. Kiểm tra tài liệu/liên kết và phạm vi diff được thực hiện riêng trước bàn giao.

`AGENTS.md` hiện bị bỏ qua bởi `.gitignore` (dòng 65) và không được Git theo dõi. Bản cập nhật đã ghi local; chưa thay quy tắc ignore hoặc stage/commit. Khi bàn giao qua Git cần chủ động quyết định cách mang file này theo.

Đối chiếu nguồn mới: quota và tiêu chí giữ nguyên; sửa thẩm quyền nguồn từ PDF sang Markdown chính thức, bỏ tham chiếu số trang, ghi nhận S01–S04 và cập nhật inventory `runs/`. Bảng tiến độ ghi đúng 8 trọng số ở G, chưa chấm điểm hoặc xác nhận pass từ đọc tĩnh.
