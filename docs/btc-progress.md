# Theo dõi tiến độ repo theo tiêu chí BTC

Cập nhật **2026-11-10**, branch `fix/graph`, HEAD `f170ae9c34e5122e49aa8812c9c13605d9031c32`, gồm tài liệu chưa commit trong working tree. Nguồn chuẩn là [đề Markdown chính thức](../SUDO%20CODE%202026%20-%20Đề%20Bài%20Dự%20Án%20Cuối%20Kì.md), mục C–G và phụ lục A/B. SHA-256 nguồn theo lần đối chiếu 2026-11-08 là `7856db4f14101afa65412a6582e1383ed4d18d384913b62970cf070f59501922`.

Đây là **bảng sống để nhóm cập nhật**, khởi tạo từ đọc tĩnh repo. [Repo-assessment](repo-assessment.md) là snapshot ngày 2026-11-08, còn phần kiểm lại branch hiện tại và kết quả kiểm tra nằm ở mục 12 bên dưới. Định nghĩa R01–R36 ở [requirements.md](spec/requirements.md). Không có tỷ lệ hoàn thành hay điểm tự chấm vì trọng số BTC không thể suy ra từ số file/code/checklist.

**Cổng hiện tại: chưa đủ bằng chứng hoàn tất M1.** Chưa có báo cáo đủ điều kiện chứng minh baseline, KPI và cải tiến vòng 0/1; chưa có corpus/audio đủ quota trong checkout đã kiểm. M2/bonus chờ cổng M1.

## 1. Cách cập nhật

Trạng thái dùng thống nhất:

- **Có mã/chờ kiểm chứng**: có implementation nhưng chưa có lần chạy đủ bằng chứng.
- **Một phần**: chỉ một phần yêu cầu có code/dữ liệu/artifact.
- **Thiếu bằng chứng**: chưa tìm thấy artifact cần thiết trong phạm vi kiểm; có thể nằm ngoài checkout.
- **Cần xác nhận**: nguồn hoặc cách phân cấp còn mơ hồ, chưa tự chốt.
- **Đã kiểm chứng**: có run/test/demo và artifact đáp ứng toàn bộ điều kiện ở dòng đó. Chỉ dùng khi bổ sung được đường dẫn, ngày và cấu hình.

Mỗi lần cập nhật: giao owner/hạn trong bảng tiêu chí → chọn dòng Rxx → làm việc → thêm link test/run/report/demo, ngày và phiên bản → đối chiếu “xong khi” → đổi trạng thái. Không dùng file test chưa chạy, log không liên quan, mock trace hay slide chép tay để công nhận hoàn tất. Artifact `runs/` được gitignore: ghi ref/run ID và nơi lưu riêng có quyền truy cập, không commit PII/log/DB.

P0 là việc chặn bằng chứng M1 hoặc rủi ro bị trừ nặng; P1 là hoàn thiện bàn giao/giải trình; đây là ưu tiên nội bộ, không phải mức điểm của BTC. Owner/hạn để “Chưa giao/—” vì chưa có phân công hay deadline được xác nhận. Không coi bảng này là tác vụ tự động đang chạy.

## 2. Tổng quan đúng 8 tiêu chí ở mục G

| BTC      | Tiêu chí                   | Trọng số | Trạng thái hiện tại      | Bằng chứng còn thiếu chính                                          | Owner     | Hạn |
| -------- | -------------------------- | -------: | ------------------------ | ------------------------------------------------------------------- | --------- | --- |
| G1       | Dữ liệu & xử lý tiếng Việt |      12% | Một phần                 | Corpus đủ quota, audio/duration, ASR/entity đúng runtime, audit PII | Chưa giao | —   |
| G2       | Kiến trúc & Harness Agent  |      22% | Có mã/chờ kiểm chứng     | Hai phiên continuity, đổi ý, tools/fallback và latency thực         | Chưa giao | —   |
| G3       | Áp dụng MCP / A2A          |      15% | Một phần                 | Discovery/call/lifecycle MCP và lý do chọn, hoặc phối hợp A2A thật  | Chưa giao | —   |
| G4       | Đánh giá hệ thống          |      15% | Một phần                 | Paired baseline, nhãn audit, A.6/KPI, ≥10 lỗi và lệnh tái lập       | Chưa giao | —   |
| G5       | Cơ chế cải tiến            |      13% | Thiếu bằng chứng         | Hai nguồn feedback, một loop có duyệt, số liệu vòng 0/1             | Chưa giao | —   |
| G6       | Trải nghiệm & demo         |      13% | Có mã/chờ kiểm chứng     | Website/demo hai cuộc, eval trực tiếp, video, tác động kinh doanh   | Chưa giao | —   |
| G7       | Khả năng mở rộng & chi phí |       5% | Một phần                 | Ước tính chi phí/cuộc và giải thích thêm khách/ngành/kênh           | Chưa giao | —   |
| G8       | Trình bày & phản biện      |       5% | Một phần                 | Hồ sơ nộp thật, slide ≤15, hạn chế và bằng chứng trả lời phản biện  | Chưa giao | —   |
| **Tổng** |                            | **100%** | **Chưa kết luận đạt M1** | Bonus tối đa +5% chỉ sau M1 hoàn chỉnh                              |           |     |

Mỗi Rxx được xếp vào một tiêu chí chính để dễ giao việc; nhiều yêu cầu tác động tiêu chí khác. Không cộng số Rxx thành điểm. Ví dụ R35 gồm báo cáo (G4), video (G6), tài liệu/slide (G8); R36 gồm tác động kinh doanh (G6) và chi phí/mở rộng (G7).

## 3. G1 — Dữ liệu & xử lý tiếng Việt (12%)

| ID  | Ưu tiên | Trạng thái           | Hiện có / bằng chứng                                                                                                            | Xong khi                                                                                                   |
| --- | ------- | -------------------- | ------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| R01 | P0      | Một phần             | [data_gen](../data_gen/README.md); chưa có manifest corpus accepted                                                             | ≥120 transcript cuộc hoàn chỉnh đã review, manifest liên kết file                                          |
| R02 | P0      | Thiếu bằng chứng     | Quét `data/asr/` và `generated/scenario-dataset/`: 0 audio `.wav/.mp3/.flac/.m4a`                                               | ≥40 cuộc có audio và duration tổng ≥1h, file tồn tại                                                       |
| R03 | P0      | Một phần             | 32 scenario team có 2–3 calls; chưa đếm khách distinct trong corpus                                                             | ≥30 khách phân biệt có ≥2 cuộc, không chỉ số scenario                                                      |
| R04 | P0      | Một phần             | Test có nhãn kênh/identity; chưa đủ corpus call+chat                                                                            | ≥10 khách có cả cuộc gọi và chat nối cùng danh tính                                                        |
| R05 | P0      | Một phần             | Catalog/policy và config hiện có; chưa audit phân bố                                                                            | ≥30 SKU, policy giá/KM/đổi trả/ship, 1 ngành và giọng 2 miền trong dữ liệu                                 |
| R06 | P0      | Một phần             | 11 nhãn persona trong bộ test team, chưa review corpus                                                                          | ≥3 persona bắt buộc thể hiện đúng hành vi, có phân bố                                                      |
| R07 | P0      | Một phần             | [ASR runtime](../backend/src/services/asr_service.py) Zipformer; [eval ASR](../data_gen/transcripts/asr_eval.py) faster-whisper | ASR local thực dùng có WER/CER ≥20 file và Entity Accuracy tiền/SĐT, normalization công bố                 |
| R08 | P0      | Cần xác nhận         | Có entity/ITN/callback parser; lỗi bố cục nguồn **S02**                                                                         | Xác nhận phân cấp ITN; kiểm tiền/SĐT/ngày và đánh giá exact entity A.5; không tự suy BTC đã xác nhận M1/M2 |
| R09 | P0      | Có mã/chờ kiểm chứng | [input_nodes.py](../backend/src/graph/nodes/input_nodes.py) và normalization                                                    | Bộ ca teencode/không dấu/viết tắt/Việt–Anh có input→output/slot đúng                                       |
| R10 | P0      | Một phần             | Graph context/state, ASR extraction, persistence                                                                                | Kiểm intent, sản phẩm/size/màu, giá, callback, người quyết định, outcome trên mẫu đã review                |
| R11 | P0      | Một phần             | [privacy vault](../backend/src/graph/privacy.py), [PII helper](../backend/src/memory/pii.py)                                    | Audit payload model ngoài và log/error/persistence bằng PII synthetic, không lộ dữ liệu khách khác         |
| R32 | P0      | Thiếu bằng chứng     | Chưa có provenance/consent cho bộ audio đủ quota                                                                                | Synthetic có nguồn; thu thật có đồng ý và ẩn danh; kiểm trước khi dùng/nộp                                 |

S01: cột `a1/a2` dataset được diễn giải trái=M1/phải=M2 theo thứ tự mức và PDF đối chiếu; S02: đoạn ITN nằm lẫn trong ô M2 ở Markdown. Xem [biên bản nguồn S01–S04](spec/requirements.md). Giữ nguyên đề, không lấy lỗi bố cục làm lý do bỏ exact entity A.5.

## 4. G2 — Kiến trúc & Harness Agent (22%)

| ID  | Ưu tiên | Trạng thái           | Hiện có / bằng chứng                                                                                                                                                                                                                                                                            | Xong khi                                                                                              |
| --- | ------- | -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| R12 | P0      | Có mã/chờ kiểm chứng | [persistence](../backend/src/graph/nodes/persistence_nodes.py), working/profile stores; HEAD thêm [migration checkpoint](../supabase/migrations/20261109154944_secure_runtime_checkpoints.sql) và [live test](../backend/tests/integration/test_checkpoint_postgres_live.py), chưa chạy DB thật | Working trong phiên, episode cuối phiên, profile dùng lại được ở phiên mới                            |
| R13 | P0      | Có mã/chờ kiểm chứng | [save_profile_facts](../backend/src/memory/working/postgres_store.py) có current_value/status/version                                                                                                                                                                                           | Khách đổi ý: một slot chỉ một giá trị hiệu lực; tool và brief dùng giá trị mới                        |
| R14 | P0      | Có mã/chờ kiểm chứng | [Resolver](../backend/src/graph/nodes/input_nodes.py) có `_fill_known_customer` nạp SĐT/tên/xưng hô đã lưu khi context thiếu, commit `5090f5f`; chưa demo hai phiên                                                                                                                             | Hai session cùng SĐT resolve đúng khách; không nạp lịch sử người khác                                 |
| R15 | P0      | Có mã/chờ kiểm chứng | [build_call_brief_node](../backend/src/graph/nodes/input_nodes.py); [public brief](../backend/src/api/routers/graph_runner.py) bổ sung sản phẩm, cảnh báo cũ, returning và latency ở `5090f5f`                                                                                                  | Brief trước tư vấn đủ khách/lần gọi/sản phẩm/giá-KM lịch sử/blocker/next action                       |
| R16 | P0      | Một phần             | [Planner](../backend/src/graph/nodes/planner.py) hướng dẫn dùng SĐT đã xác minh, kể cả token privacy, tránh hỏi lại ở `5090f5f`; chưa có RQR/CCR thật                                                                                                                                           | Lời chào xác nhận, không hỏi mở slot hợp lệ; fact dùng đúng mục đích                                  |
| R17 | P0      | Có mã/chờ kiểm chứng | [tool_repository.py](../backend/src/tools/tool_repository.py)                                                                                                                                                                                                                                   | CRM/catalog/inventory/order có schema và execution thật; mọi giá/KM từ tool                           |
| R18 | P0      | Một phần             | [builder](../backend/src/graph/builder.py), [tool boundary](../backend/src/graph/tool_execution.py), safety                                                                                                                                                                                     | Tái hiện timeout/ASR rác/format sai; fallback/handoff hữu ích; giải thích cắt context và khi gọi tool |
| R19 | P0      | Thiếu bằng chứng     | Có capture latency, chưa thấy report đủ điều kiện                                                                                                                                                                                                                                               | Brief ≤5s, TTFT p95 ≤3s, Total p95 ≤8s; protocol/cỡ mẫu rõ; demo 1 phiên                              |
| R31 | P0      | Có mã/chờ kiểm chứng | ASR local và model API có sẵn                                                                                                                                                                                                                                                                   | Công bố model/config; không fine-tune; ASR chạy local trong demo/eval                                 |

Tài liệu mục tiêu [system design](spec/system-design.md) và [memory design](spec/memory-and-data-design.md) đã có; cần nhóm xác nhận quyết định thực tế và gắn test/run trước khi coi đạt runtime.

## 5. G3 — Áp dụng MCP / A2A (15%)

| ID  | Ưu tiên | Trạng thái | Hiện có / bằng chứng                                                                                      | Xong khi                                                                                                                                    |
| --- | ------- | ---------- | --------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| R20 | P0      | Một phần   | [mcp_servers](../backend/src/mcp_servers/__init__.py) có FastMCP CRM/catalog/memory; graph gọi in-process | Chọn và bảo vệ kiến trúc; demo ≥2 MCP server có memory, discovery/call/lifecycle và lỗi; hoặc A2A router/memory/sales có state/handoff thực |

Không công nhận chỉ từ tên thư mục, import SDK hay route mount. Nêu trung thực graph gọi in-process hay qua transport MCP. Không bắt buộc làm cả hai hướng. [Contract đề xuất](spec/interfaces-and-tools.md) đã ghi phạm vi.

## 6. G4 — Đánh giá hệ thống (15%)

| ID  | Ưu tiên | Trạng thái           | Hiện có / bằng chứng                                                               | Xong khi                                                                                                                           |
| --- | ------- | -------------------- | ---------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| R21 | P0      | Một phần             | Team: 51 scenario/86 calls/380 turns; 32 đa phiên, 30 gắn hard_case                | Audit ≥20 scenario 2–3 cuộc cùng khách, kỳ vọng từng cuộc + ≥5 ca khó và assertions thật                                           |
| R22 | P0      | Một phần             | [eval README](../eval/README.md): runner/validator/evaluator, workflow nhiều lệnh  | Một lệnh script sinh/in bảng từ input công bố, README tái lập được; phân biệt yêu cầu in bảng với tiện ích điều phối toàn pipeline |
| R23 | P0      | Một phần             | [extractors](../backend/src/eval/trace_extractors.py), capture/export và evaluator | Đủ RQR/CCR/TSR/HR/WER-CER/entity; tử số/mẫu số, nhãn audit; không `qualified_for_metrics=false` cho số liệu nghiệm thu             |
| R24 | P0      | Có mã/chờ kiểm chứng | Isolation scope, full/baseline, compare manifests                                  | Cặp run cùng test/model/tham số, chỉ khác memory xuyên phiên; A.6 và lượt trung bình/kịch bản từ trace thật                        |
| R25 | P0      | Thiếu bằng chứng     | Có logic so ngưỡng, chưa có paired report                                          | Báo RQR giảm tương đối ≥40%, TSR ≥70%, HR giá/KM ≤5% đạt/chưa đạt bằng số; không chia khi baseline RQR=0                           |

Phải phân tích ≥10 lỗi thật trong báo cáo R35. Không coi 380 lời khách là ≥120 transcript đã chạy. Không đọc raw log/DB Telegram để lấy số benchmark: chúng không phải paired evaluation artifacts. [Mẫu báo cáo](spec/report-template.md) chưa có số thực.

## 7. G5 — Cơ chế cải tiến (13%)

| ID  | Ưu tiên | Trạng thái       | Hiện có / bằng chứng                                                                                                                   | Xong khi                                                                                                               |
| --- | ------- | ---------------- | -------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| R26 | P0      | Một phần         | Có outcome và khả năng sinh điểm evaluator                                                                                             | ≥2 loại feedback được lưu và liên kết vào lần cải tiến thật                                                            |
| R27 | P0      | Thiếu bằng chứng | Kiểm lại 2026-11-10 không còn thấy đường dẫn `backend/src/improvement_loop/__init__.py`; chưa có run/report chứng minh loop hoàn chỉnh | Knowledge Gap Loop hoặc Exemplar Bank chạy xuyên lần gọi; nếu gap loop: tự ghi gap→bổ sung tài liệu→tự thêm regression |
| R28 | P0      | Thiếu bằng chứng | [Thiết kế loop](spec/feedback-and-improvement.md); chưa có change/run thực                                                             | Vòng 0/1 cùng golden test, số trước/sau, người duyệt/change record; không fine-tune                                    |

Guardrail retry trong một lượt không thay feedback loop theo thời gian. Regression mới giữ riêng, không thay mẫu số golden set vòng 0/1. Không lưu ví dụ cam kết sai chỉ vì đã chốt đơn.

## 8. G6 — Trải nghiệm & demo (13%)

| ID  | Ưu tiên | Trạng thái           | Hiện có / bằng chứng                                                                                                                                                                    | Xong khi                                                                                                |
| --- | ------- | -------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| R29 | P0      | Có mã/chờ kiểm chứng | Web workspace/customer, brief/timeline/audio wiring; commit `76b7d99` sửa proxy và chat stream; [Telegram bridge](../docs/telegram.md) được sửa tiếp ở `197d6e1`, chưa quan sát demo UI | Website chạy với state thật: chat, brief lúc quay lại, memory timeline                                  |
| R30 | P0      | Thiếu bằng chứng     | [Storyboard/runbook](spec/delivery-and-operations.md)                                                                                                                                   | Demo trực tiếp cuộc 1 tư vấn/hỏi người nhà, cuộc 2 nhận diện/brief/tiếp nối/chốt, chạy eval so baseline |
| R33 | P0      | Có mã/chờ kiểm chứng | Planner có xưng hô/tiếng Việt và trung thực AI                                                                                                                                          | Quan sát transcript/demo: tự nhiên, trả lời đúng khi hỏi AI hay người                                   |

Video R35 phải 5–8 phút và chứa demo hai cuộc. Tác động kinh doanh R36 phải là ước tính có giả định, không gọi chênh lệch synthetic TSR là doanh thu thật. UI đẹp hơn không bù thiếu continuity/baseline.

## 9. G7 — Khả năng mở rộng & chi phí (5%)

| ID  | Ưu tiên | Trạng thái | Hiện có / bằng chứng                                                                           | Xong khi                                                                                                                               |
| --- | ------- | ---------- | ---------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| R36 | P1      | Một phần   | [System design](spec/system-design.md) và [công thức chi phí](spec/delivery-and-operations.md) | Đơn giá có ngày/nguồn, token/compute/storage thực hoặc assumptions rõ; chi phí/cuộc; cách thêm khách/ngành/kênh và tác động kinh doanh |

Đề không yêu cầu SLA production hay số concurrency vượt M1 để tính tiêu chí này. Không tạo benchmark/tổng tiền giả để điền ô trống.

## 10. G8 — Trình bày & phản biện (5%) và sản phẩm nộp F

| ID  | Ưu tiên | Trạng thái           | Hiện có / bằng chứng                                                                                                                                                                                 | Xong khi                                                                                                              |
| --- | ------- | -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| R34 | P1      | Có mã/chờ kiểm chứng | [README](../README.md), compose, [migration runner](../scripts/database/run_migration.py) và [hướng dẫn DB](database/local_and_remote.md) đã cập nhật ở `f170ae9`; chưa clean setup hay áp migration | Người khác clean setup/seed/run theo hướng dẫn thành công; không lộ secret hoặc reset dữ liệu thật                    |
| R35 | P1      | Một phần             | [Bộ docs](spec/README.md), report template, outline demo/slide                                                                                                                                       | Có đủ artifact thật trong checklist F phía dưới, số liệu truy được về code/run, hạn chế và quyết định giải thích được |

| Artifact nộp F                                | Trạng thái                            | Cần bổ sung / vị trí cập nhật                                                 |
| --------------------------------------------- | ------------------------------------- | ----------------------------------------------------------------------------- |
| Repo + README + khởi tạo dữ liệu              | Có hướng dẫn/chờ clean setup          | Link test setup và phiên bản                                                  |
| Dataset + mô tả cách sinh/phân bố/hạn chế/PII | Có đặc tả, thiếu corpus đủ bằng chứng | Manifest accepted + file/duration/provenance                                  |
| Kiến trúc: sơ đồ, loop, memory, tools, lý do  | Có docs đề xuất/chờ xác nhận as-built | [docs/spec](spec/README.md), [architecture hiện tại](architecture.md) và demo |
| Báo cáo: metric/baseline/trước-sau/≥10 lỗi    | Có mẫu, chưa có kết quả               | Paired run và báo cáo được kiểm chứng                                         |
| Website                                       | Có implementation/chưa nghiệm thu     | URL/cách chạy và demo chat/brief/timeline                                     |
| Video 5–8 phút                                | Chưa thấy artifact                    | File/link có quyền xem, hai cuộc và eval trực tiếp                            |
| Slide ≤15 trang                               | Có outline, chưa thấy bản xuất        | File/link, số trang và nguồn mọi con số                                       |

## 11. M2/bonus và rủi ro chấm

M201–M209/B01 theo [requirements.md](spec/requirements.md): **chưa mở rộng công việc trước cổng M1**. Chức năng M2 đã có không bị xóa; không tính thành M1 đã hoàn tất. Bonus tối đa +5% chỉ sau M1 hoàn chỉnh.

| Rủi ro đề nêu ở G                       | Dấu hiệu cần theo dõi                        | Cổng chặn                                   |
| --------------------------------------- | -------------------------------------------- | ------------------------------------------- |
| Thiếu Session Continuity                | Không có demo khách quay lại; hỏi lại từ đầu | R12–R16/R30                                 |
| Thiếu baseline                          | Chỉ có full hoặc chỉ có số trong slide       | R24/R35                                     |
| Số không tái lập                        | Không có trace/config/test/model và lệnh     | R22–R25                                     |
| Dữ liệu thật trái phép — có thể bị loại | Không có ẩn danh/consent/provenance          | R11/R32 trước khi đưa dữ liệu vào eval/demo |

## 12. Lần cập nhật và việc ưu tiên

| Ngày       | Phạm vi                                                       | Kết quả / bằng chứng                                                                                                                                                                                          | Người xác minh                                   |
| ---------- | ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| 2026-11-08 | Đối chiếu Markdown chính thức, inventory local và tạo tracker | Nguồn C–G/A/B; count JSON/audio; kiểm MCP/ASR/improvement và tên artifact `runs/`; không chạy runtime                                                                                                         | Agent đọc tĩnh; chưa có nghiệm thu nhóm          |
| 2026-11-10 | `fix/graph` tại `f170ae9` và working tree tài liệu            | Đối chiếu commit `76b7d99`, `5090f5f`, `197d6e1`, `f170ae9` với resolver/planner/public brief/store, migration và tests liên quan; bổ sung R12/R14–R16/R29/R34, sửa đường dẫn cũ ở R27                        | Agent đọc tĩnh; chưa có nghiệm thu nhóm          |
| 2026-11-10 | Kiểm lại inventory có cấu trúc `calls` dạng object            | Team vẫn 51 scenario/86 calls, 32 scenario có 2–3 calls, 30 gắn hard_case; public sample 7/13, 6 đa phiên, 3 hard_case. Audio `.wav/.mp3/.flac/.m4a` vẫn 0 trong `data/asr/` và `generated/scenario-dataset/` | Agent kiểm đếm local; chưa audit corpus accepted |
| 2026-11-10 | Kiểm tra tài liệu và thử nhóm test liên quan                  | `git diff --check` thành công; script kiểm toàn bộ liên kết file trong tracker trả `missing_local_links []`. Pytest có giới hạn ghi bên dưới, chưa đủ kết luận nhóm test xanh                                 | Agent chạy local                                 |

### Phạm vi bằng chứng branch hiện tại

- Migration `20261109154944_secure_runtime_checkpoints.sql` tạo/bổ sung bốn bảng checkpoint, index, RLS và thu hồi quyền client. Chưa xác minh role backend, tương thích schema hiện hữu hay resume checkpoint trên PostgreSQL thật. Có file SQL và live test chưa đủ nâng R12/R34 lên “Đã kiểm chứng”.
- Telegram có [unit test](../backend/tests/unit/test_telegram_adapter.py) cho tách phiên, duplicate và write chưa rõ kết quả; [API contract test](../backend/tests/integration/test_api_contracts.py) dùng SQLite cô lập, mock graph. Kết quả của nhóm này chỉ chứng minh phạm vi test, chưa chứng minh continuity qua model/DB thật hoặc quota đa kênh R04.
- Tài liệu kiến trúc, database và Telegram đang có diff, cùng bộ `docs/spec/`, tracker và snapshot chưa được Git theo dõi. Nội dung làm việc này chưa là bằng chứng đã merge hay được thành viên khác review. Owner/hạn giữ “Chưa giao/—” vì chưa có phân công được xác nhận.

### Lệnh kiểm tra và giới hạn ngày 2026-11-10

Chạy `python -m pytest -q backend/tests/unit/test_migration_runner.py backend/tests/unit/test_telegram_adapter.py backend/tests/integration/test_api_contracts.py` bằng Python hệ thống bị chặn khi import `conftest`, do thiếu `sqlalchemy`. Chạy lại cùng danh sách bằng `.\.venv\Scripts\python.exe` có tiến triển nhưng đã dừng thủ công khi chưa có summary, exit code 1. Chưa có kết quả hoàn tất để báo số test pass/fail hoặc nâng trạng thái nghiệm thu.

Không chạy live checkpoint/PostgreSQL, migration, frontend build/demo, ASR hay paired benchmark trong lần cập nhật tài liệu này. Các dòng ngoài phạm vi kiểm lại giữ đánh giá snapshot 2026-11-08 và cần bằng chứng mới trước khi đổi trạng thái.

Ba việc tiếp theo đề xuất: (1) chốt S02 và corpus/audio accepted có manifest, (2) continuity/MCP và paired eval có nhãn audit, (3) feedback loop vòng 0/1. Sau mỗi việc, cập nhật đúng Rxx và bổ sung bằng chứng; không chỉ đổi màu tổng quan.

## Rà soát tính nhất quán brief ngày 2026-11-13

Phạm vi là nguồn thiết kế `dataset-workspace/briefs`, nguồn sinh và validator của pipeline text hiện hành. Các số dưới đây đếm thiết kế, chưa phải corpus accepted hoặc metric nghiệm thu R01/R03/R04/R24. Owner và lịch nghiệm thu nhóm chưa được giao.

- Đã chỉnh 120/141 brief theo kế hoạch được người dùng duyệt. Đồng bộ callback giữa facts/oracle/câu chuyện; giữ thời điểm khách yêu cầu riêng với lịch mock đã điều chỉnh ngày nghỉ. Gỡ dữ kiện mua còn sót, diễn biến tồn kho tương lai và các câu lặp.
- Persona hỏi nhiều không mua kết thúc chưa mua. Bốn case SC-055/067/079/091 có câu hỏi y tế và handoff theo PB-06. Bốn case SC-059/071/083/095 có giao dịch trong scenario ngày 15/02/2026, cách các cuộc hiện tại hơn 240 ngày. SC-100 chỉ nhận quyền sở hữu CRM sau ngày đơn 17/02.
- Đã tách ý định nhớ nhầm ở SC-132, ghi đúng slot màu/size bị supersede và đồng bộ nhãn B04/H03/B06. Tất không dùng policy chất liệu giày SP-SN-02.
- Urban Classic còn xung đột giữa `catalog/products.json` (vải lưới, đế EVA) và `policy/spec-thoi-trang-me-be.md#SP-SN-02` (da tổng hợp, đế cao su). Tạm loại thuộc tính chất liệu khỏi context sinh khách và bỏ evidence SP-SN-02 cho SKU này. Nhóm cần xác nhận với BTC trước khi mở lại claim. Không sửa nguồn BTC.
- Baseline đối chiếu là catalog/mock BTC hiện có và policy phiên bản 2026-10. Giá lịch sử được mock tính theo ngày gọi; chưa có bằng chứng toàn bộ thuộc tính hoặc policy baseline này từng có hiệu lực tháng 2. Call lịch sử không đưa thông báo nghỉ Q4 vào ngữ cảnh khách.

Bằng chứng local được kiểm lại sau sửa cuối cùng

- 207 test liên quan pass bằng lệnh dưới. Test gồm callback ngày nghỉ, giá mua lịch sử, các profile sửa, policy/context, provenance, workflow và transcript. Một test giữ riêng tình huống mua mới sau khi hỏi đơn cũ bằng dữ liệu test trong bộ nhớ; SC-007 hiện kết thúc chưa mua.
- Lint và replay toàn bộ 141 brief/300 call không có lỗi hoặc discrepancy; dựng đủ 300 payload và kiểm tra schema assemble trong bộ nhớ. Các lượt giả tối thiểu chỉ dùng cho kiểm tra schema, không được ghi thành transcript hoặc tính metric.
- Áp dụng nguồn sinh hai lần trong workspace tạm cho nội dung giống nhau. Phân bố giữ M1 70 brief/145 call/30 khách đa phiên/17 khách đa kênh; hợp M1/M2 141 brief/300 call/60 khách đa phiên/37 khách đa kênh/110 SKU dự kiến. Quota và phân cấp giữ nguyên. Hash nguồn trong `data/` trước/sau giống nhau.

```powershell
python -m pytest data_gen/tests/test_brief_consistency.py data_gen/tests/test_validation.py data_gen/tests/test_generation.py data_gen/tests/test_facts.py data_gen/tests/test_m2_pipeline.py data_gen/tests/test_human_workflow.py data_gen/tests/test_transcripts.py data_gen/tests/test_policy_pipeline.py data_gen/tests/test_assembly.py data_gen/tests/test_case_catalog.py -q
```

Nguồn triển khai và hồi quy ở [design_corpus.py](../data_gen/design_corpus.py), [lint_briefs.py](../data_gen/validation/lint_briefs.py) và [test_brief_consistency.py](../data_gen/tests/test_brief_consistency.py). Phiếu check hiển thị cảnh báo nguồn/ngữ nghĩa để người review đọc tiếp. Chưa gọi API sinh dữ liệu, chưa tái sinh scenario/transcript, chưa ghi acceptance hoặc chạy benchmark. Artifact và approval cũ cần đối chiếu hash, review lại và tái sinh theo workflow sau thay đổi này.
