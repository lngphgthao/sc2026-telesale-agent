# Bảng nghiệm thu SC2026

Ngày lập: 28/11/2026. Mốc trước đợt hoàn thiện: `16f9d03` (working tree sạch). Phạm vi bắt buộc là M1 theo đề và các điều chỉnh BTC tháng 11/2026; không coi tính năng M2 đã có code là đã đạt M2.

## Nguồn yêu cầu và cách đọc

- [Đề gốc](../../SUDO%20CODE%202026%20-%20Đề%20Bài%20Dự%20Án%20Cuối%20Kì.md): C.1–C.6, D, F và phụ lục A.
- [Điều chỉnh BTC](../../reference/DIEU-CHINH-DE.md): cập nhật latency, ASR, schema, chấm chéo và các ca khó.
- [Giải đáp mentor](../../reference/GIAI-DAP-MENTOR.md), [cách đo latency](../../reference/eval/huong-dan-do-latency.md), [tool tham chiếu](../../reference/eval/mock_tools.py).

Trạng thái: **Đã kiểm tra** = có phép kiểm tra nêu rõ phạm vi; **Cần kiểm chứng** = có triển khai nhưng chưa đủ bằng chứng nghiệm thu; **Thiếu** = thiếu dữ liệu, chức năng hoặc artifact cần thiết. Chỉ đánh dấu đạt khi lưu được bằng chứng gắn với phiên bản nguồn. Không dùng unit test để thay thế thử nghiệm với DB, model và giao diện thật.

## M1 và điều chỉnh bắt buộc

| ID | Nguồn / điều kiện nghiệm thu | Nơi triển khai hoặc dữ liệu | Cách kiểm tra / bằng chứng cần lưu | Hiện trạng và việc còn lại |
|---|---|---|---|---|
| D01 | C.1: ≥120 transcript, ≥30 khách có ≥2 phiên | `datasets/telesales-v1/dataset/manifest.jsonl`, `transcripts/` | Đếm manifest; kiểm tra file tồn tại, checksum và đúng khách qua các phiên | Cần kiểm chứng chất lượng; lần rà trước đếm 301 transcript, 72 khách đa phiên |
| D02 | C.1: ≥10 khách có cả gọi và chat | Cùng manifest, trường `channel` | Đếm khách có hotline và ít nhất một kênh chat; kiểm tra continuity xuyên kênh | Đã kiểm tra số lượng trên manifest 28/11: 36 khách có hotline + kênh khác; continuity và chất lượng hội thoại vẫn cần kiểm chứng |
| D03 | C.1: ≥40 cuộc có audio, ≥1 giờ; ≥1 ngành, ≥2 miền | Manifest và artifact audio của nhóm | Đối chiếu WAV thực, thời lượng, vùng giọng và manifest; không đếm audio mới lên kế hoạch | Thiếu: manifest được rà có 0 audio khai báo; cần artifact có version/checksum |
| D04 | C.1: ≥3 persona bắt buộc; ≥30 SKU; dữ liệu khớp catalog/policy BTC | `tools/data-generation/`, `reference/catalog/`, `policy/` | Kiểm tra phân bố persona, SKU, giá và KM tại ngày hội thoại | Cần kiểm chứng toàn bộ, không chỉ số lượng file |
| D05 | C.1, D: nguồn sinh, phân bố, hạn chế, consent/ẩn danh | `tools/data-generation/README.md`, manifest `consent_or_synthetic` | Dataset card; rà PII và nguồn audio; mô tả dữ liệu tổng hợp | Cần kiểm chứng; tài liệu generator còn đường dẫn/lệnh cũ |
| A01 | C.1, D: ASR chạy local, file → text → cùng harness | `apps/api/src/vectoriis/modules/speech/`, `modules/speech/service.py`, `api/routers/transcriptions.py` | Upload audio trên bản triển khai mới; lưu transcript, model và cấu hình; kiểm tra không dùng ASR cloud | Dockerfile đã thêm FFmpeg vào image cuối và đóng gói dữ liệu runtime; vẫn cần upload audio xuyên service |
| A02 | Điều chỉnh §8: WER/CER/entities trên 12 audio BTC + ≥20 file nhóm | BTC `asr/ground_truth.json`, pipeline ASR | Hypotheses từ audio thực; normalization theo GT; báo số tiền/SĐT riêng; lưu lệnh, input/output hash | Thiếu audio/benchmark có thể tái lập; báo cáo hiện chưa có phép đo |
| A03 | C.1: teencode, không dấu, code-switching và trích xuất có cấu trúc | `agent/nodes/input_nodes.py`, `asr/entity_extraction.py`, `build_turns.py` | Unit test các biến thể và negative control; scenario ASR lỗi đi qua harness | Có test số tiền, size, ngữ cảnh; chưa nghiệm thu toàn bộ trường và đường text/ASR |
| P01 | C.1, D; điều chỉnh §11: che SĐT/CCCD/địa chỉ/STK khi log/gửi model ngoài | `agent/guardrails/privacy.py`, `memory/pii.py`, provider boundary, trace exporter | Canary PII qua chat, log, tracing và payload model bằng fake transport; rà trace theo quy tắc BTC | Cần kiểm chứng từng ranh giới; trace chấm có ngoại lệ tool/memory theo BTC, không chia sẻ công khai |
| M01 | C.1: working, episodic, profile; quy tắc ghi/không ghi và khách đổi ý | `modules/memory/`, `agent/context.py`, `nodes/persistence_nodes.py` | DB thật: ghi từng lượt, đóng phiên, đổi màu/địa chỉ; khởi động lại và đọc; giá trị cũ bị vô hiệu | Có triển khai; thiếu bằng chứng integration; commit nền chưa bảo đảm finalized sau khi lưu thành công |
| M02 | C.2/C.6: nhận diện qua SĐT, Call Brief đủ ngữ cảnh, chào tiếp nối, không hỏi lại | `api/routers/sessions.py`, `agent/nodes/input_nodes.py`, frontend chat | Demo 2 phiên cùng khách: tư vấn/giá/KM/rào cản → quay lại/chốt; lưu trace + UI | Có triển khai; cần demo và test xuyên luồng |
| M03 | Điều chỉnh §6: kiểm tra giá/KM/tồn kho/kênh khác tại nhận diện; tính vào latency | `build_call_brief_node`, `refresh_call_brief_node`, graph builder | Thay tồn kho/KM giữa 2 phiên; kiểm tra tool nhận đúng ngày và thời gian nằm trong brief latency | Cần sửa/kiểm chứng đường mở phiên; brief hiện có thể trả verification rỗng |
| H01 | C.2: harness rõ ràng, ngữ cảnh có giới hạn, tool cần thiết, lỗi có fallback | `agent/builder.py`, planner, gates, safety, provider calls | Test tool timeout, JSON sai, ASR rác, hết budget; lưu quyết định handoff/fallback và không báo ghi thành công giả | Cần bổ sung contract/integration ngoài test ASR/câu trả lời hiện có |
| H02 | C.2, điều chỉnh §3/§10: tool đúng tên/tham số, giá và KM theo tool/ngày | `modules/commerce/repository.py`, `tools/shared_rules.py`, `mcp_servers.py` | Đối chiếu tool schema và `mock_tools.py`: phụ thu biến thể, KM có điều kiện, hết hàng, ngày hiệu lực, tạo/sửa đơn, callback | Có triển khai; cần bộ contract test nghiệp vụ; không gọi tool ghi vào DB thật trong unit test |
| H03 | Điều chỉnh §4: ngoài phạm vi gọi `handoff.transfer` với brief hợp lệ | `nodes/safety_nodes.py`, MCP CRM | Validate handoff schema; scenario đúng chuyển máy và ca không được chuyển thừa | Cần kiểm chứng trace và tỷ lệ chuyển thừa |
| H04 | C.3: ≥2 MCP server, bắt buộc memory; giải thích lựa chọn | `mcp_servers.py`, `docs/architecture/overview.md` | Kiểm tra discover/call qua MCP client, đọc/ghi memory thật và quyền tool | Có 5 server; cần bằng chứng contract/transport; HTTP công khai chưa được bảo vệ nên giữ tắt |
| E01 | C.4: ≥20 scenario đa phiên + ≥5 ca khó, có assertion từng cuộc | `datasets/telesales-v1/test_set/scenarios/`, BTC public sample | Validate scenario, số phiên, loại khó, expected outcome và snapshot bộ test | Có bộ riêng và sample; cần manifest tập nghiệm thu cố định |
| E02 | C.4, điều chỉnh §2: runner một lệnh, trace đúng schema, evaluator BTC | `run_eval.py`, `eval/`, `apps/api/src/vectoriis/eval/` | Chạy public sample và bộ riêng từ môi trường mới; validate trace; in report, mã thoát khi thiếu lượt/lỗi | Có runner; cần chạy thật sau sửa bootstrap RAG; test helper không chứng minh runner hoạt động |
| E03 | C.4, A.6: full/baseline cùng code/model/tham số/test, chỉ khác memory xuyên phiên | `vectoriis_eval.run_scenarios`, backend eval scope | Cặp run dùng `--compare-to`, cùng snapshot/hash và không đọc memory phiên trước ở baseline | Báo cáo cũ thiếu xác minh ghép cặp tự động; cần chạy lại và giữ manifest |
| E04 | A.1–A.6: RQR, CCR, TSR, HR, WER/CER/entities; RQR giảm ≥40%, TSR ≥70%, HR giá ≤5% | BTC `reference_eval.py`, `tools/evaluation/`, trace extractors | Report gốc, tử/mẫu số; công bố cách trích questions/claims/facts; rà nhãn lỗi | Chưa đạt nghiệm thu: số agent cũ có giới hạn; thiếu số ASR |
| E05 | Điều chỉnh §1, mentor §7: brief ≤5s, TTFT p95 ≤3s, total p95 ≤8s; ≥100 lượt, bỏ 3 warm-up | `agent/timing.py`, `runtime.py`, `vectoriis_eval.latency_report` | Mốc apps/api/harness, cùng máy/model; báo acknowledgment và câu trả lời thực riêng, Call Brief gồm freshness | Cần chạy lại; số TTFT cũ có tính câu mở lời cố định |
| E06 | Điều chỉnh §9–§11: policy cũ/nội bộ, chung SĐT, privacy, SKU ngừng bán, KM/ngày nghỉ, TSR ca khó/violations | BTC `schemas/scenario_format.md`, policy, tool/guardrail | Scenario từng lớp ca khó với assertion độc lập; báo TSR khó và từng guardrail violation | Có xử lý trong runtime; chưa có bằng chứng đầy đủ cho bản chốt |
| L01 | C.5: ≥2 nguồn feedback, ≥1 cơ chế cải tiến, người duyệt trước áp dụng | `knowledge_gap/`, API review và UI | Thu outcome + evaluator; gap → review → apply → regression test; lưu nguồn/người/thời điểm | Có triển khai; actor review hiện chung `Workspace`, cần hoàn thiện truy vết khi bàn giao vận hành |
| L02 | C.5: vòng 0 → vòng 1 trên cùng test, chứng minh cải tiến bằng số | `knowledge_gap/evaluation.py`, runner, báo cáo | Đóng băng test, lưu thay đổi đã duyệt và report cả 2 vòng; kiểm tra không gây hại | Chưa đủ: báo cáo cũ ghi chưa có cải thiện đo được trên điểm tổng |
| U01 | C.6: hội thoại, Call Brief lúc quay lại, timeline memory; tiếng Việt tự nhiên | `apps/web/src/features/`, API proxy | Chạy browser với backend thật; mở/khôi phục/kết thúc phiên và hiển thị lỗi; demo 2 cuộc | Có UI; unit test frontend chưa thay thế browser/E2E |
| S01 | D: không fine-tune, ASR local, không giả người thật, dữ liệu hợp lệ | Config model, intake/safety, dataset | Ghi model/provider/version; hỏi trực tiếp AI hay người; kiểm tra consent/synthetic | Cần lưu bằng chứng trên release |
| F01 | F: README chạy được, seed, sơ đồ hệ thống/harness/memory/tool và lý do thiết kế | README, docs, `supabase/`, `scripts/` | Một người mới clone và chạy theo hướng dẫn; ghi OS/version/tài nguyên; đối chiếu docs với code | Cần sửa Docker/config/tài liệu; chưa chạy máy sạch |
| F02 | F: báo cáo A.6 + trước/sau cải tiến + ≥10 ca sai; dataset card | `docs/acceptance/eval-report.md`, artifact versioned | Report tái lập gắn commit/config/prompt/test; phân tích lỗi kèm turn/trace | Có báo cáo tham khảo; thiếu bộ artifact nghiệm thu đầy đủ |
| F03 | F: video 5–8 phút (demo 2 cuộc), website đủ tính năng, slide ≤15 | Artifact bàn giao | Link/file có version; demo live cả eval baseline; rà nội dung không vượt evidence | Chưa kiểm tra/cung cấp trong đợt này |

## M2 — ghi riêng, không chặn chốt M1

| ID | Điều kiện | Nơi hiện có / việc cần chứng minh |
|---|---|---|
| X01 | ≥250 transcript, ≥100 audio/≥3h, ≥60 khách đa phiên, ≥30 gọi+chat; 3 ngành/3 miền; ≥20% nhiễu; ≥100 SKU | Kiểm lại quota thực; số lượng transcript không đủ để tuyên bố đạt toàn bộ M2 |
| X02 | Diarization, sửa tên sản phẩm, streaming/voice gần real-time, TTFA p95 ≤2,5s, ≥2 phiên | Có code ASR/streaming; cần audio segments, pipeline audio trả lời và đo TTFA/concurrency thực |
| X03 | Recall@3/@5 trên 60 câu BTC, full-recall multi-hop, abstain/false-abstain | Benchmark phải dùng cùng retrieval runtime; chạy lại và giữ artifact gốc |
| X04 | Simulator ≥40 scenario, 3 seed, độ lệch TSR ≤10 điểm; judge 12 tiêu chí, ≥20 mẫu người và Cohen's kappa | Có runner/simulator/judge; chưa có evidence đầy đủ cho bản chốt |
| X05 | TTL/provenance/chống poisoning, xóa khách; tool-call accuracy, calls-to-close, chi phí/cuộc | Một phần đã có code; cần contract/integration và báo cáo |
| X06 | ≥2 cơ chế cải tiến, ≥3 vòng, phân tích gây hại và rollback | Chưa nghiệm thu; ưu tiên hoàn thiện vòng M1 trước |

## Điều kiện bàn giao vận hành bổ sung

Đây là yêu cầu chất lượng bàn giao, không tự gán thành yêu cầu M1 của BTC.

| ID | Điều kiện | Hiện trạng / bằng chứng cần có |
|---|---|---|
| O01 | Lệnh test thống nhất, CI chạy toàn bộ test hiện có, typecheck và build | Đã kiểm tra Python 237 test trên Windows/3.13 và container Linux/3.11; frontend 29 test, typecheck/build qua ở đợt trước. Xem môi trường và giới hạn ở [testing.md](../development/testing.md). Workflow đã cập nhật; chưa chạy GitHub CI hoặc xác minh branch protection |
| O02 | Clone sạch dựng được DB/RAG/model và app; không phụ thuộc đường dẫn máy cũ | Đã sửa manifest tương đối, ingest reuse theo model/trạng thái thật, readiness và cookie smoke. Đã migrate Qdrant local sang BGE (policy/internal v5, products v6 từ Supabase), readiness qua; xem testing.md. Clean install/container end-to-end vẫn cần kiểm chứng |
| O03 | Schema có nguồn chính thức; backup/restore/nâng cấp/rollback rõ | Đang có nhiều đường migration; cần kiểm chứng trước hợp nhất, không xóa lịch sử tùy tiện |
| O04 | Không lộ memory do tự khai SĐT nếu mở cho khách thật | Hiện chỉ phù hợp demo truy cập hạn chế; production cần xác minh danh tính/quyền/audit |
| O05 | Persist thành công mới finalized; retry không tạo trùng side effect | Cần test restart, commit lỗi, retry; giới hạn một worker phải ghi rõ |
| O06 | Release khóa source, dependency, prompt, model/config, corpus/dataset; artifact có checksum | Python chưa có lock; prompt Langfuse `production` có thể thay đổi; chưa chốt release |
| O07 | Quyền chuyển giao code/data/model/font/ảnh và quy trình secret | Cần rà license/nguồn asset, lịch sử secret và tách credentials của đối tác |

## Thứ tự xử lý tiếp

1. Hoàn thiện nền test/CI (O01), lưu kết quả theo [testing.md](../development/testing.md).
2. Cài/chạy máy sạch và persistence/freshness (O02, O05, M03, A01), giữ contract BTC.
3. Bổ sung contract/integration cho nhận diện, tool ghi, memory, privacy và failure path.
4. Hoàn thiện audio/dataset evidence (D01–D05, A02), rồi chạy cặp full/baseline và vòng cải tiến trên bản đóng băng.
5. Refactor theo trách nhiệm với test bảo vệ, đồng bộ tài liệu và kiểm lại clean install trước tag bàn giao.

## Quy tắc chốt bằng chứng

Mỗi lần nghiệm thu lưu commit (hoặc bản diff nếu chưa commit), thời điểm, OS/Python/Node, lệnh và mã thoát, model/provider/tham số, prompt version/hash, corpus/scenario checksum và report/trace tương ứng. Full/baseline và các vòng cải tiến phải có phạm vi so sánh rõ ràng; không sửa trace cũ để làm đẹp số.

Không commit secret hoặc trace PII thô. Artifact chấm cần giữ trong nơi truy cập hạn chế, cung cấp manifest/checksum và cách lấy cho đối tác. Khi artifact thiếu thì trạng thái vẫn là cần kiểm chứng, kể cả có số liệu cũ trong Markdown.
