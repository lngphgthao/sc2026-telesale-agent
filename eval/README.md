# Evaluation

Luồng chạy: kiểm tra scenario → gửi tuần tự lời khách qua `/api/chat` → thu trace từ chính lần chạy graph đó → validate → gọi evaluator BTC → ghi báo cáo.

Chat và eval dùng một backend cổng **8000**, cùng database Supabase. Dữ liệu eval dùng schema riêng trong database đó, cô lập theo run/config/scenario. Không reset bảng ứng dụng. Mỗi call có session mới; full giữ memory đúng khách, baseline chặn memory xuyên phiên nhưng giữ hội thoại trong phiên.

## File và dữ liệu gốc

| File/thư mục                      | Trách nhiệm                                                                      |
| --------------------------------- | -------------------------------------------------------------------------------- |
| `check_dataset.py`                | Parser dùng chung với runner, kiểm tra cấu trúc/ngày/ASR/ID và cảnh báo bất nhất |
| `run_scenarios.py`                | Gọi backend thật, lưu trace, tiến độ và diagnostics                              |
| `validate_trace.py`               | JSON Schema Draft 2020-12, PII, trùng lượt và coverage                           |
| `evaluate.py`                     | Gọi nguyên bản evaluator BTC; viết riêng `summary.md`                            |
| `setup_test_database.py`          | Chỉ khởi tạo schema eval khi môi trường chưa có                                  |
| `eval/runs/<run_id>/`             | Kết quả chạy, được gitignore                                                     |
| `../backend/src/eval/`            | Context ngày gọi, isolation, retry và exporter trong backend                     |
| `../data/eval_btc/`               | Bộ chấm BTC nguyên bản, không sao chép sang `eval/`                              |
| `../data/test_set/public_sample/` | Scenario BTC: 7 scenario, 39 lượt                                                |
| `../tests/test_set/`              | Bộ scenario bổ sung của dự án: 51 scenario, 380 lượt                             |

Tài liệu: [scenario format](../data/schemas/scenario_format.md), [trace schema](../data/schemas/trace_log.schema.json), [latency BTC](../data/eval_btc/huong-dan-do-latency.md), [evaluator BTC](../data/eval_btc/reference_eval.py), [mock tools tham chiếu](../data/eval_btc/mock_tools.py).

`mock_tools.py` chỉ phục vụ đối chiếu. Runner gọi LLM/tool/memory thật. Script [examples/make_example_trace.py](../data/eval_btc/examples/make_example_trace.py) là **synthetic**, không dùng trong benchmark.

## Backend

Từ `D:\SC2026`, chỉ chạy setup khi chưa có schema eval:

```powershell
python eval/setup_test_database.py
```

Backend đọc credentials ứng dụng từ `.env`, điều khiển eval từ `.env.eval`. Cài dependency vào đúng Python đang dùng nếu còn lỗi import:

```powershell
python -m pip install -r backend/requirements.txt
python -m uvicorn src.api.main:app --app-dir backend --host 0.0.0.0 --port 8000
```

Thứ tự planner: DeepSeek `deepseek-flash` → Gemini → Groq. Full/baseline dùng cùng model, tham số, streaming, code và reference snapshot; không sửa backend giữa hai run. Nếu backend không có `--reload`, khởi động lại sau khi cập nhật code. Runner phát hiện source tree khác bản backend đã nạp.

## Smoke một scenario, hai cuộc gọi

Chạy từ PowerShell trong `D:\SC2026\eval`. Với bộ riêng có thể đổi đường dẫn thành `..\tests\test_set` và chọn `SC-004`.

```powershell
cd D:\SC2026\eval
python -X utf8 check_dataset.py --scenarios ..\data\test_set\public_sample

$run = 'smoke-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
python -X utf8 run_scenarios.py --scenarios ..\data\test_set\public_sample --scenario SAMPLE-01 --config full --stream --pretty --run-id $run --run-dir "runs\$run" --timeout 180
python -X utf8 run_scenarios.py --scenarios ..\data\test_set\public_sample --scenario SAMPLE-01 --config baseline_no_memory --stream --pretty --run-id $run --run-dir "runs\$run" --compare-to "runs\$run\full.run.json" --timeout 180

python -X utf8 validate_trace.py "runs\$run\full.jsonl" --scenarios ..\data\test_set\public_sample --scenario SAMPLE-01 --config full
python -X utf8 validate_trace.py "runs\$run\baseline.jsonl" --scenarios ..\data\test_set\public_sample --scenario SAMPLE-01 --config baseline_no_memory
python -X utf8 evaluate.py --scenarios ..\data\test_set\public_sample --scenario SAMPLE-01 --trace "runs\$run\full.jsonl" --baseline "runs\$run\baseline.jsonl" --out "runs\$run\report.json"
```

## Chạy toàn bộ full và baseline

```powershell
$run = 'public-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
python -X utf8 run_scenarios.py --scenarios ..\data\test_set\public_sample --config full --stream --run-id $run --run-dir "runs\$run" --timeout 180
python -X utf8 run_scenarios.py --scenarios ..\data\test_set\public_sample --config baseline_no_memory --stream --run-id $run --run-dir "runs\$run" --compare-to "runs\$run\full.run.json" --timeout 180
python -X utf8 validate_trace.py "runs\$run\full.jsonl" --scenarios ..\data\test_set\public_sample --config full
python -X utf8 validate_trace.py "runs\$run\baseline.jsonl" --scenarios ..\data\test_set\public_sample --config baseline_no_memory
python -X utf8 evaluate.py --scenarios ..\data\test_set\public_sample --trace "runs\$run\full.jsonl" --baseline "runs\$run\baseline.jsonl" --out "runs\$run\report.json"
```

Để chạy bộ riêng, đổi `--scenarios` thành `..\tests\test_set` trong mọi lệnh của cặp run. Không trộn hai bộ dữ liệu trong báo cáo. `evaluate.py` chỉ đọc artifact, không gọi LLM. Có thể gọi trực tiếp BTC với thư mục scenario phẳng và trace JSONL:

```powershell
python -X utf8 ..\data\eval_btc\reference_eval.py --scenarios ..\data\test_set\public_sample --trace "runs\$run\full.jsonl" --baseline "runs\$run\baseline.jsonl" --out "runs\$run\report-btc.json"
```

```
$run = 'testset-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
python -X utf8 run_scenarios.py --scenarios ..\tests\test_set --config full --stream --pretty --run-id $run --run-dir "runs\$run" --timeout 180
python -X utf8 run_scenarios.py --scenarios ..\tests\test_set --config baseline_no_memory --stream --pretty --run-id $run --run-dir "runs\$run" --compare-to "runs\$run\full.run.json" --timeout 180
python -X utf8 validate_trace.py "runs\$run\full.jsonl" --scenarios ..\tests\test_set --config full
python -X utf8 validate_trace.py "runs\$run\baseline.jsonl" --scenarios ..\tests\test_set --config baseline_no_memory
python -X utf8 evaluate.py --scenarios ..\tests\test_set --trace "runs\$run\full.jsonl" --baseline "runs\$run\baseline.jsonl" --out "runs\$run\report.json"
```

## Output và trạng thái

```text
eval/runs/<run_id>/
  full.jsonl                 # Một dòng/lượt thực tế hoàn tất và export hợp lệ
  full.run.json              # Cấu hình, coverage, trạng thái và lý do qualification
  full.diagnostics.jsonl     # Evidence thật, lỗi, memory sources, timing
  baseline.jsonl
  baseline.run.json
  baseline.diagnostics.jsonl
  report.json                # Output nguyên bản BTC, không thêm/sửa metric
  summary.md                 # So sánh, coverage, ngưỡng, latency riêng và giới hạn
  full.json                  # Chỉ có nếu --pretty hoặc --out *.json
  baseline.json              # Tương tự
```

Không có `--out/--run-dir` thì runner tự chọn `eval/runs/<run_id>`. `--out runs\full.json` cũ vẫn hoạt động và tạo JSONL đi kèm. Không ghi đè nếu thiếu `--overwrite`. Dùng run ID mới cho lần chạy mới; **không** tự đổi run ID để chạy lại lượt đang chạy hoặc chưa rõ side effect. Transport retry giữ nguyên logical key; backend trả kết quả đã lưu, không chạy graph lần hai.

Mã thoát runner: `0` hoàn tất và đủ điều kiện; `3` đã chạy hết nhưng trace/nhãn còn cần kiểm tra; `2` thiếu dữ liệu hoặc run chưa đầy đủ; `130` bị ngắt. `evaluate.py` trả `3` khi báo cáo chỉ provisional. Đây không phải tiêu chí agent hoàn thành nhiệm vụ; xem TSR và tool execution trong báo cáo.

Lỗi agent và lỗi tool nghiệp vụ vẫn được ghi/chấm. Lỗi hạ tầng hoặc state chưa rõ dừng phần phụ thuộc của scenario; các scenario độc lập tiếp tục. Lỗi extractor/exporter giữ dữ liệu thực thi trong diagnostics, không phát lại thao tác. Tổng `unexecuted_turns` bao gồm cả scenario chưa bắt đầu.

Grading fields (`success_if`, `must_not_ask`, `must_carry_over`, ground truth, `memory_expectation`, `expected_outcome`) không được đưa vào prompt. `facts_established` không được nạp trước. `seed_history` có nội dung sẽ được báo **unsupported** vì tài liệu BTC trong repo chưa quy định cấu trúc item; lịch sử CRM clone chỉ là reference snapshot, không thay thế seed scenario.

Timing protocol v2: TTFT/Total đo từ middleware nhận request đến nội dung đầu/cuối được phép phát. Planner chỉ trả ứng viên, output guardrail duyệt trước SSE; JSON buffered có TTFT=Total tại lúc phản hồi cuối sẵn sàng. Hai API chat/session dùng cùng kết quả đo. Call Brief tính từ nhận diện SĐT trong request hiện tại đến khi freshness, validate và lưu bắt buộc hoàn tất; timestamp monotonic không lấy từ snapshot hay phiên cũ.

Diagnostics v2 bổ sung `timing_protocol_version`, `correlation_id`, `spans` (parent, thời điểm tương đối, inclusive/exclusive, trạng thái), `marks_ms` và `request_database_metrics`. Các span bao phủ claim/verify eval, session/turn/history, graph/node, lưu latency, capture trace và finish request. Exclusive trừ hợp khoảng con chạy song song, không cộng trùng `planner_ms`/SQL vào node cha. Metrics DB theo graph hiện có được giữ riêng. Log `request_timing` cùng correlation ghi ASGI gửi xong/client disconnect; runner giữ `http_seconds` để đo hoàn tất ở client. Chỉ thu nhãn kỹ thuật và số đo, không ghi nội dung/SQL parameters. Background episode commit được tách khỏi collector request.

### Đo lại sau P1

Khởi động backend mới sau khi sửa code, dùng Supabase local đã khởi tạo schema eval. Giữ model/provider/tham số, dữ liệu, streaming và mức đồng thời như baseline local. Ví dụ bên dưới dùng cổng 8003 để tách tiến trình cũ. Chạy hai bộ tuần tự từ repo root trong PowerShell.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m uvicorn src.api.main:app --app-dir backend --host 127.0.0.1 --port 8003
```

Trong terminal khác chạy hai bộ và validate trace.

```powershell
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$publicRun = "p1-local-public-$stamp"
$privateRun = "p1-local-private-$stamp"

.\.venv\Scripts\python.exe -X utf8 eval/run_scenarios.py --scenarios data/test_set/public_sample --scenario SAMPLE-01 --config full --stream --pretty --run-id $publicRun --run-dir "runs/$publicRun" --backend http://127.0.0.1:8003 --timeout 180 --transport-retries 0
.\.venv\Scripts\python.exe -X utf8 eval/run_scenarios.py --scenarios tests/test_set --scenario SC-028 --scenario SC-050 --scenario SC-052 --config full --stream --pretty --run-id $privateRun --run-dir "runs/$privateRun" --backend http://127.0.0.1:8003 --timeout 180 --transport-retries 0

.\.venv\Scripts\python.exe -X utf8 eval/validate_trace.py "runs/$publicRun/full.jsonl" --scenarios data/test_set/public_sample --scenario SAMPLE-01 --config full
.\.venv\Scripts\python.exe -X utf8 eval/validate_trace.py "runs/$privateRun/full.jsonl" --scenarios tests/test_set --scenario SC-028 --scenario SC-050 --scenario SC-052 --config full
```

`latency_report.py` so sánh hai manifest theo logical turn chung và xuất JSON, không tạo Markdown. Đây là so sánh trước/sau code, khác với `--compare-to` của runner dành cho full/baseline. Ví dụ dùng baseline P0-local đã chạy trong workspace này.

```powershell
.\.venv\Scripts\python.exe -X utf8 eval/latency_report.py runs/p0-local-public-20261111-004149/full.run.json "runs/$publicRun/full.run.json" --out "runs/$publicRun/latency-vs-p0.json"
.\.venv\Scripts\python.exe -X utf8 eval/latency_report.py runs/p0-local-private-20261111-004638/full.run.json "runs/$privateRun/full.run.json" --out "runs/$privateRun/latency-vs-p0.json"
```

Báo cáo giữ execution incomplete và mẫu chậm trong nhóm ghép cặp, đồng thời ghi lượt chưa chạy, thiếu cặp và lỗi export của từng run. TTFT, Total và Brief chỉ đối chiếu khi timing protocol đồng nhất. Đọc các cờ `comparability` trước khi diễn giải chênh lệch. Hai bộ dữ liệu được báo riêng. Cỡ mẫu 7/28 lượt chỉ dùng chẩn đoán, extractor vẫn cần audit trước nghiệm thu.

Span P1 có `tool.<tên chuẩn>`, `tool.cache_hit`, `tool.replay`, `mcp.call`, `retrieval.*`, `embedding.dense`, `embedding.sparse`, `embedding.http`, `embedding.backoff`, `qdrant.*`, `supabase.read`, `supabase.http` và `supabase.backoff`. Retry hiện thành nhiều span attempt cùng tên, backoff được đo riêng. Lỗi nghiệp vụ của tool cũng đánh dấu span lỗi. Tên/đối số query, nội dung khách và secret không được thêm vào span.

Sau khi gỡ fast path, `output_review_method=llm` ghi reviewer của phản hồi planner. Reporter tiếp tục đọc `fast_path_decisions` và `deterministic_price_stock` trong artifact lịch sử để đối chiếu các run P1 cũ. Run hiện tại đã bỏ phép thử nhánh giá/tồn và các bộ đếm tương ứng.

Catalog search không còn bước rerank: kết quả giữ thứ tự RRF của hybrid search (dense Gemini + sparse BM25S) rồi lọc bằng dữ liệu Supabase. Artifact lịch sử có `reranker_metrics` hoặc span `rerank*` không so trực tiếp được với run hiện tại ở phần retrieval.

Run v1 chỉ đối chiếu các stage có mốc tương đương; không gộp mẫu v1/v2 để kết luận cải thiện KPI. Schema trace BTC giữ nguyên. HTTP end-to-end, hậu xử lý extractor và phần graph chạy sau token cuối ghi riêng. `null` Call Brief giữ nguyên, có lý do trong diagnostics. Giữ mọi lượt hội thoại để chấm BTC; chỉ thống kê latency riêng trong summary bỏ ba lượt warm-up. Dưới 100 lượt phải coi kết luận latency là provisional. Public sample chỉ có 39 lượt/config.

Extractor hiện dùng quy tắc bảo thủ, cần audit các nhãn `questions`, `claims`, `facts_used`. Collector không tự công nhận nhãn chính xác: `qualified_for_metrics=false` kèm lý do. Mask PII trong trace/diagnostics; masking không phải bằng chứng rằng câu trả lời trước khi mask không lộ PII. `report.json` giữ kết quả nguyên bản BTC, có thể chứa kỳ vọng từ dataset; giữ artifact trong thư mục riêng được gitignore.

## M2 simulator và bằng chứng bổ sung

Benchmark lấy 40 scenario từ manifest đã freeze. Người duyệt hoàn tất acceptance trước khi đóng băng. Giữ grading fields trong bộ điều khiển local. HTTP gửi agent chỉ có identity/kênh/ngày và lời khách thực tế. Pipeline `data_gen` hiện tại không còn lệnh `manifest --freeze`; file freeze cũ vẫn được `run_m2.py` đối chiếu hash nếu không gắn `source_digest`/`code_digest`.

```powershell
python eval/run_m2.py --frozen <đường-dẫn-frozen-manifest.json>
```

`run_m2.py` tạo run dưới `eval/runs/`, stage đúng byte scenario đã freeze và chạy seed `7,17,27`, temperature `0.3`, tối đa 12 lượt khách/call. Full/baseline dùng cùng persona, model, seed và controller, có dữ liệu cô lập theo run/config/scenario. Simulator chọn câu có nguồn theo persona BTC. Bộ điều khiển thực hiện giảm kiên nhẫn, miễn lần xác nhận đầu, phản ứng giá, trả lời thông tin mới, giữ outcome hẹn, xử lý lạc đề, chặn facts ngoài dàn ý và timeout. Nhãn câu hỏi/khớp đề xuất do model trích kèm quote, giữ provisional tới khi người audit.

Run cần backend eval cô lập hiện có. Transport retry giữ logical key. Nếu lỗi hạ tầng hoặc chưa rõ side effect, kiểm tra report/diagnostics của logical turn cũ trước khi chạy lại. Mã thoát `3` với execution completed vẫn cho phép bước benchmark tiếp tục, giữ nguyên trạng thái provisional.

Báo cáo từng seed có metric BTC và latency hiện có. `m2-summary.json` tổng hợp TSR trung bình và độ lệch chuẩn của ba seed. Log simulator có scenario/call/persona/seed, patience trace, outcome, số lượt và bên kết thúc. Simulator model dùng `HARNESS_GEN_MODEL`, provider/model thực dùng được ghi vào report. Backend model/fallback vẫn theo cấu hình backend và được đối chiếu giữa full/baseline.

### Tool-call và usage

```powershell
python eval/m2_metrics.py --trace eval/runs/<run>/seed-7/full.jsonl --out eval/runs/<run>/seed-7/m2-extra.json
```

Có thể bổ sung `--labels labels.json`, `--prices prices.json`, `--rag-results rag_results.json`. Labels là mảng bản ghi có `run_id`, `config`, `scenario_id`, `call`, `turn`, `trace_sha256`, `reviewer`, `complete=true` và `expected_tools`. Mỗi expected tool có `name` và `args_match`. Ghi danh sách rỗng cho lượt cần xác nhận là không có tool. SC-006 giữ ba kỳ vọng catalog/inventory/callback trong sidecar để reviewer gắn vào đúng lượt của trace thật. Oracle chính của scenario vẫn là callback.

Tool precision/recall/F1 ghép từng lần gọi, kể cả gọi lặp. Parameter exact match dùng helper BTC. Lượt thiếu nhãn giữ provisional. Calls-to-Close tính từ `order.create` thành công, có số scenario chưa chốt để đối chiếu mẫu số.

Prices là mảng có `provider`, `model`, `effective_from`, `effective_until`, `currency`, `source_url`, `input_per_million`, `output_per_million` và `cached_input_per_million` khi có cache-read. Chỉ tính từ token provider đã báo trong diagnostics, không dùng token ước lượng. Thiếu usage/ngày/bảng giá hoặc có nhiều tiền tệ thì tổng chi phí để null. Phạm vi chi phí này là LLM của agent, phần simulator/judge và các dịch vụ khác cần billing riêng.

RAG dùng nhãn `data/rag/qa_labeled.json` và hàm chấm BTC để báo Recall@3/@5. Chạy retrieval thật qua công cụ BTC `data/eval_btc/run_rag_eval.py` theo hướng dẫn trong file, giữ output nguyên bản và provenance bên cạnh run. Tập kết quả thiếu câu hỏi tiếp tục provisional.

### Judge và đối chiếu người

```powershell
python eval/judge.py generate --trace eval/runs/<run>/seed-7/full.jsonl --scenarios eval/runs/<run>/scenarios --out eval/runs/<run>/judge.json
python eval/judge.py agreement --judge eval/runs/<run>/judge.json --human eval/runs/<run>/judge-human.json --out eval/runs/<run>/judge-agreement.json
```

Lệnh generate gọi model có phí, áp rubric BTC nguyên văn, trả PASS/FAIL với quote trong lời agent. Template người được chọn ngẫu nhiên theo seed 7, tối đa 20 cặp call/criterion và để trống verdict/reviewer. Người đọc transcript rồi điền độc lập. Chỉ báo đủ đối chiếu khi có ≥20 nhãn người phân biệt, cùng hash trace/rubric. Báo agreement và Cohen’s kappa, kappa <0.6 cần phân tích lỗi. Các metric và nhãn còn thiếu bằng chứng/extractor audit tiếp tục provisional.
