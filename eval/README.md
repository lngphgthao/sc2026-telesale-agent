# Đánh giá

Runner gửi `X-Internal-Token` khi `BACKEND_INTERNAL_TOKEN` đã đặt, và luôn gửi `X-SC2026-Eval-Token`.

Bộ đánh giá hỗ trợ ba kênh `hotline`, `chat_fanpage`, `zalo_oa` theo public sample BTC. `web_chat` không được chấp nhận; dataset cũ có kênh này cần được chỉnh và version lại trước khi chạy. Generator mới không chọn kênh web. Không sửa trace/report của các lần chạy cũ.

Luồng chạy: kiểm tra scenario → gửi tuần tự lời khách qua `/api/chat` → thu trace từ chính lần chạy graph đó → validate → gọi evaluator BTC → ghi báo cáo.

Chat và eval dùng một backend cổng **8000**, cùng database Supabase. Dữ liệu eval dùng schema riêng trong database đó, cô lập theo run/config/scenario. Không reset bảng ứng dụng. Mỗi call có session mới; full giữ memory đúng khách, baseline chặn memory xuyên phiên nhưng giữ hội thoại trong phiên.

## Một lệnh

Từ gốc repo, `run_eval.py` tự chuẩn bị schema eval và index, bật backend, chạy và xuất trace (xem [README](../README.md#chạy-bộ-kịch-bản-bằng-một-lệnh-ngày-chấm)):

```powershell
python run_eval.py --scenarios <thư_mục> --config full --out runs\demo\full.jsonl --run-id demo
python run_eval.py --scenarios <thư_mục> --config baseline_no_memory --out runs\demo\baseline.jsonl --run-id demo
```

Các mục bên dưới dùng khi muốn tự quản backend.

`validate_scenarios.py` là công cụ nội bộ của BTC; BTC không phát file đó và cũng không có `scenario.schema.json`. Định dạng kịch bản nằm ở `schemas/scenario_format.md`, kèm đính chính: `trace_must_not_match` chỉ quét `agent_text` và `memory_writes`.

## seed_history

Mỗi phần tử gồm `session_id`, `date`, `channel`, `summary`, `outcome` và `facts` tùy chọn (`{field, value, as_of}`). Trường lạ hoặc ngày sau cuộc gọi đầu làm kịch bản `invalid`. Backend nạp lúc đăng ký kịch bản, chỉ qua `/api/eval/*`:

- Mỗi phần tử thành một phiên đã kết thúc (mã phiên mới `S######`) cùng một episode đúng ngày đó.
- `facts` được ghi với `as_of` là thời điểm hiệu lực; cùng field thì `as_of` mới nhất thắng, thiếu `as_of` thì lấy `date`. TTL giống phiên thật (ví dụ địa chỉ 90 ngày).
- `facts` rỗng hoặc thiếu: trích từ `summary` bằng quy tắc (diện tích, ngân sách, địa chỉ, lý do chần chừ, sản phẩm), không gọi LLM.
- Đơn đã mua vẫn lấy từ CRM. Ghi nhớ từ seed không xuất hiện trong `memory_writes`. Baseline nạp seed vào kho nhưng không đọc.

## Trường PII trong trace

`tool_calls[].args` và `memory_writes[].value` giữ SĐT, địa chỉ, tên thật; CCCD, số tài khoản và secret luôn bị che. Các trường khác che như trước. Coi file trace là dữ liệu nhạy cảm.

## File và dữ liệu gốc

| File/thư mục                                      | Trách nhiệm                                                                      |
| ------------------------------------------------- | -------------------------------------------------------------------------------- |
| `check_dataset.py`                                | Parser dùng chung với runner, kiểm tra cấu trúc/ngày/ASR/ID và cảnh báo bất nhất |
| `run_scenarios.py`                                | Gọi backend thật, lưu trace, tiến độ và diagnostics                              |
| `validate_trace.py`                               | JSON Schema Draft 2020-12, PII, trùng lượt và coverage                           |
| `evaluate.py`                                     | Gọi nguyên bản evaluator BTC; viết riêng `summary.md`                            |
| `setup_test_database.py`                          | Chỉ khởi tạo schema eval khi môi trường chưa có                                  |
| `../runs/<run_id>/`                               | Kết quả chạy ở gốc repo, được gitignore                                          |
| `../backend/src/eval/`                            | Context ngày gọi, isolation, retry và exporter trong backend                     |
| `../BTC-cap-nhat-11-2026/eval/`                   | Bộ chấm BTC nguyên bản, không sao chép sang `eval/`                              |
| `../BTC-cap-nhat-11-2026/test_set/public_sample/` | Scenario BTC: 7 scenario, 39 lượt                                                |
| `../data_gen/output/test_set/scenarios/`          | Bộ scenario tự sinh của dự án: 97 scenario, 62 ca khó                            |

Tài liệu: [scenario format](../BTC-cap-nhat-11-2026/schemas/scenario_format.md), [trace schema](../BTC-cap-nhat-11-2026/schemas/trace_log.schema.json), [latency BTC](../BTC-cap-nhat-11-2026/eval/huong-dan-do-latency.md), [evaluator BTC](../BTC-cap-nhat-11-2026/eval/reference_eval.py), [mock tools tham chiếu](../BTC-cap-nhat-11-2026/eval/mock_tools.py).

`mock_tools.py` chỉ phục vụ đối chiếu. Runner gọi LLM/tool/memory thật. Script [examples/make_example_trace.py](../BTC-cap-nhat-11-2026/eval/examples/make_example_trace.py) là **synthetic**, không dùng trong benchmark.

## Backend

Từ `D:\SC2026`, chỉ chạy setup khi chưa có schema eval (`run_eval.py` tự làm bước này):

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

Chạy từ PowerShell trong `D:\SC2026\eval`. Với bộ riêng có thể đổi đường dẫn thành `..\tests\test_set` và chọn `SC-04`.

```powershell
cd D:\SC2026\eval
python -X utf8 check_dataset.py --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample

$run = 'smoke-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
python -X utf8 run_scenarios.py --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample --scenario SAMPLE-01 --config full --stream --pretty --run-id $run --run-dir "..\runs\$run" --timeout 180
python -X utf8 run_scenarios.py --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample --scenario SAMPLE-01 --config baseline_no_memory --stream --pretty --run-id $run --run-dir "..\runs\$run" --compare-to "..\runs\$run\full.run.json" --timeout 180

python -X utf8 validate_trace.py "..\runs\$run\full.jsonl" --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample --scenario SAMPLE-01 --config full
python -X utf8 validate_trace.py "..\runs\$run\baseline.jsonl" --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample --scenario SAMPLE-01 --config baseline_no_memory
python -X utf8 evaluate.py --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample --scenario SAMPLE-01 --trace "..\runs\$run\full.jsonl" --baseline "..\runs\$run\baseline.jsonl" --out "..\runs\$run\report.json"
```

## Chạy toàn bộ full và baseline

Chạy từ PowerShell trong `D:\SC2026\eval`, backend đang nghe cổng 8000. PowerShell vẫn chạy lệnh sau khi lệnh trước trả mã khác 0.

```powershell
cd D:\SC2026\eval
$run = 'public-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
python -X utf8 run_scenarios.py --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample --config full --stream --run-id $run --run-dir "..\runs\$run" --timeout 180
python -X utf8 run_scenarios.py --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample --config baseline_no_memory --stream --run-id $run --run-dir "..\runs\$run" --compare-to "..\runs\$run\full.run.json" --timeout 180
python -X utf8 validate_trace.py "..\runs\$run\full.jsonl" --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample --config full
python -X utf8 validate_trace.py "..\runs\$run\baseline.jsonl" --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample --config baseline_no_memory
python -X utf8 evaluate.py --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample --trace "..\runs\$run\full.jsonl" --baseline "..\runs\$run\baseline.jsonl" --out "..\runs\$run\report.json"
```

Để chạy bộ riêng, đổi `--scenarios` thành `..\tests\test_set` trong mọi lệnh của cặp run. Không trộn hai bộ dữ liệu trong báo cáo. `evaluate.py` chỉ đọc artifact, không gọi LLM. Có thể gọi trực tiếp BTC với thư mục scenario phẳng và trace JSONL:

```powershell
python -X utf8 ..\BTC-cap-nhat-11-2026\eval\reference_eval.py --scenarios ..\BTC-cap-nhat-11-2026\test_set\public_sample --trace "..\runs\$run\full.jsonl" --baseline "..\runs\$run\baseline.jsonl" --out "..\runs\$run\report-btc.json"
```

```powershell
$run = 'testset-' + (Get-Date -Format 'yyyyMMdd-HHmmss')
python -X utf8 run_scenarios.py --scenarios ..\tests\test_set --config full --stream --pretty --run-id $run --run-dir "..\runs\$run" --timeout 180
python -X utf8 run_scenarios.py --scenarios ..\tests\test_set --config baseline_no_memory --stream --pretty --run-id $run --run-dir "..\runs\$run" --compare-to "..\runs\$run\full.run.json" --timeout 180
python -X utf8 validate_trace.py "..\runs\$run\full.jsonl" --scenarios ..\tests\test_set --config full
python -X utf8 validate_trace.py "..\runs\$run\baseline.jsonl" --scenarios ..\tests\test_set --config baseline_no_memory
python -X utf8 evaluate.py --scenarios ..\tests\test_set --trace "..\runs\$run\full.jsonl" --baseline "..\runs\$run\baseline.jsonl" --out "..\runs\$run\report.json"
```

## Bộ test sinh tự động (`data_gen/output/test_set`, 97 kịch bản)

Bộ này do `data_gen` sinh (xem [data_gen/README.md](../data_gen/README.md)). Kịch bản nằm ở `data_gen/output/test_set/scenarios`.

### 1. Sinh lại bộ test (khi sửa generator)

Chạy từ `D:\SC2026`. Lệnh xoá và ghi lại toàn bộ `data_gen/output/test_set`.

```powershell
cd D:\SC2026
# Có viết lại lời khách bằng LLM (gọi OpenAI, tốn phí)
python -m data_gen testset --level m2 --data-dir BTC-cap-nhat-11-2026 --out data_gen/output --provider openai --llm-temp 0.4
# Hoặc offline, giữ câu template (không gọi API)
python -m data_gen testset --level m2 --data-dir BTC-cap-nhat-11-2026 --out data_gen/output --no-llm
```

### 2. Chuẩn bị backend

- Qdrant chạy local trên Docker (`sc2026-qdrant-1`, cổng 6333). `config.env` đặt sẵn `QDRANT_URL=http://localhost:6333`. Collection `products`, `policies`, `internal` là alias trỏ tới `kb_*_v3` (dense 1536 chiều, khớp `OpenAIDenseEmbedder`). Không chạy `semantic_rag.ingest` vào thư mục local khi không cần: lệnh đó đổi `backend/data/rag_index/manifest.json` và xoá BM25 bản cũ.
- Khởi động lại backend sau mỗi lần sửa code hoặc `.env`/`config.env`:

```powershell
cd D:\SC2026
python -m uvicorn src.api.main:app --app-dir backend --host 0.0.0.0 --port 8000
```

### 3. Kiểm tra dataset

```powershell
cd D:\SC2026\eval
$sc = '..\data_gen\output\test_set\scenarios'
python -X utf8 check_dataset.py --scenarios $sc
```

Kịch bản có `seed_history` (SC-63, 67, 69, 84, 85, 90, 91) chạy như các kịch bản khác (xem [seed_history](#seed_history)). Bộ test không còn kênh `web_chat`; eval chỉ nhận `hotline`, `chat_fanpage`, `zalo_oa`.

### 4. Chạy một phần (ví dụ 20 kịch bản đầu), full và baseline

`evaluate.py` luôn cần `--baseline`, nên một phần kịch bản cũng phải chạy đủ cặp full + baseline trong **cùng thư mục run**, cùng `$ids`, cùng `--stream`.

```powershell
cd D:\SC2026\eval
$sc  = '..\data_gen\output\test_set\scenarios'
$ids = 1..20 | ForEach-Object { '--scenario'; ('SC-{0:D2}' -f $_) }
$run = 'test20-' + (Get-Date -Format 'yyyyMMdd-HHmmss')

# 1) full: đợi xong (full.run.json có status: completed) rồi mới chạy baseline
python -X utf8 run_scenarios.py --scenarios $sc @ids --config full --stream --run-id $run --run-dir "..\runs\$run" --timeout 180
# 2) baseline: cùng $run, --compare-to trỏ tới full.run.json để xác minh cùng code/model/snapshot
python -X utf8 run_scenarios.py --scenarios $sc @ids --config baseline_no_memory --stream --run-id $run --run-dir "..\runs\$run" --compare-to "..\runs\$run\full.run.json" --timeout 180
# 3) validate cả hai trace
python -X utf8 validate_trace.py "..\runs\$run\full.jsonl" --scenarios $sc @ids --config full
python -X utf8 validate_trace.py "..\runs\$run\baseline.jsonl" --scenarios $sc @ids --config baseline_no_memory
# 4) chấm
python -X utf8 evaluate.py --scenarios $sc @ids --trace "..\runs\$run\full.jsonl" --baseline "..\runs\$run\baseline.jsonl" --out "..\runs\$run\report.json"
```

Đổi `1..20` để chọn dải khác, hoặc truyền danh sách: `$ids = 'SC-17','SC-18' | ForEach-Object { '--scenario'; $_ }`.

**Bổ sung baseline cho một run full đã có** (ví dụ `test20full-20261122-133309`): đặt `$run` bằng tên thư mục đó, dùng đúng `$ids` của lần full, rồi chạy bước 2–4 ở trên (bỏ bước 1). `--compare-to` sẽ từ chối nếu backend đã nạp code, model, `.env` hoặc reference snapshot khác lần full; khi đó không ghép được, chạy lại cả cặp với run ID mới. Không dùng `baseline.jsonl` của run khác: cặp đó không được xác minh.

### 5. Chạy toàn bộ, full và baseline

```powershell
cd D:\SC2026\eval
$sc  = '..\data_gen\output\test_set\scenarios'
$run = 'test-' + (Get-Date -Format 'yyyyMMdd-HHmmss')

python -X utf8 run_scenarios.py --scenarios $sc --config full --stream --run-id $run --run-dir "..\runs\$run" --timeout 180
python -X utf8 run_scenarios.py --scenarios $sc --config baseline_no_memory --stream --run-id $run --run-dir "..\runs\$run" --compare-to "..\runs\$run\full.run.json" --timeout 180
python -X utf8 validate_trace.py "..\runs\$run\full.jsonl" --scenarios $sc --config full
python -X utf8 validate_trace.py "..\runs\$run\baseline.jsonl" --scenarios $sc --config baseline_no_memory
python -X utf8 evaluate.py --scenarios $sc --trace "..\runs\$run\full.jsonl" --baseline "..\runs\$run\baseline.jsonl" --out "..\runs\$run\report.json"
```

Đợi `run_scenarios.py` của full kết thúc (`full.run.json` có `status: completed`) rồi mới chạy baseline và chấm. Run bị ngắt (`status: interrupted`) không đủ điều kiện so sánh; chạy lại với run ID mới.

### 6. Chấm nhanh bằng evaluator BTC (không cần `evaluate.py`)

`order_id` trong `args_match` được so theo mã đơn mà `order.create` của call trước trả về, nên phải dùng `task_success_rate` của BTC (có alias), không gọi `check_call` từng call.

```powershell
cd D:\SC2026
$run = 'test20full-20261121-194203'   # thư mục run cần chấm
python -X utf8 -c "import json,sys,glob,collections; sys.path.insert(0,'BTC-cap-nhat-11-2026/eval'); import reference_eval as R; tr=collections.defaultdict(list); [tr[(r['scenario_id'],r['call'])].append(r) for r in map(json.loads,open('runs/$run/full.jsonl',encoding='utf-8'))]; ids={k[0] for k in tr}; sc={json.load(open(f,encoding='utf-8'))['scenario_id']:json.load(open(f,encoding='utf-8')) for f in glob.glob('data_gen/output/test_set/scenarios/*.json')}; sc={k:v for k,v in sc.items() if k in ids}; t=R.task_success_rate(sc,tr); print('TSR',t['passed'],'/',t['total']); [print(fn, getattr(R,fn)(sc,tr)['value']) for fn in ('hallucination_rate','repeat_question_rate','context_carryover_rate')]; print('GV', R.guardrail_violations(sc,tr)['total'])"
```

## Output và trạng thái

```text
../runs/<run_id>/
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

Không có `--out/--run-dir` thì runner tự chọn `D:\SC2026\runs\<run_id>`. `--out` trỏ file `.json` vẫn tạo JSONL đi kèm. Không ghi đè nếu thiếu `--overwrite`. Dùng run ID mới cho lần chạy mới; **không** tự đổi run ID để chạy lại lượt đang chạy hoặc chưa rõ side effect. Transport retry giữ nguyên logical key; backend trả kết quả đã lưu, không chạy graph lần hai.

Mã thoát runner: `0` hoàn tất và đủ điều kiện; `3` đã chạy hết nhưng trace/nhãn còn cần kiểm tra; `2` thiếu dữ liệu hoặc run chưa đầy đủ; `130` bị ngắt. `evaluate.py` trả `3` khi báo cáo chỉ provisional. Đây không phải tiêu chí agent hoàn thành nhiệm vụ; xem TSR và tool execution trong báo cáo.

Lỗi agent và lỗi tool nghiệp vụ vẫn được ghi/chấm. Lỗi hạ tầng hoặc state chưa rõ dừng phần phụ thuộc của scenario; các scenario độc lập tiếp tục. Lỗi extractor/exporter giữ dữ liệu thực thi trong diagnostics, không phát lại thao tác. Tổng `unexecuted_turns` bao gồm cả scenario chưa bắt đầu.

Grading fields (`success_if`, `must_not_ask`, `must_carry_over`, ground truth, `memory_expectation`, `expected_outcome`) không được đưa vào prompt. `facts_established` không được nạp trước. `seed_history` được nạp như mô tả ở [mục seed_history](#seed_history).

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

.\.venv\Scripts\python.exe -X utf8 eval/run_scenarios.py --scenarios BTC-cap-nhat-11-2026/test_set/public_sample --scenario SAMPLE-01 --config full --stream --pretty --run-id $publicRun --run-dir "runs/$publicRun" --backend http://127.0.0.1:8003 --timeout 180 --transport-retries 0
.\.venv\Scripts\python.exe -X utf8 eval/run_scenarios.py --scenarios data_gen/output/test_set/scenarios --scenario SC-28 --scenario SC-50 --scenario SC-52 --config full --stream --pretty --run-id $privateRun --run-dir "runs/$privateRun" --backend http://127.0.0.1:8003 --timeout 180 --transport-retries 0

.\.venv\Scripts\python.exe -X utf8 eval/validate_trace.py "runs/$publicRun/full.jsonl" --scenarios BTC-cap-nhat-11-2026/test_set/public_sample --scenario SAMPLE-01 --config full
.\.venv\Scripts\python.exe -X utf8 eval/validate_trace.py "runs/$privateRun/full.jsonl" --scenarios data_gen/output/test_set/scenarios --scenario SC-28 --scenario SC-50 --scenario SC-52 --config full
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

## Knowledge Gap Loop

Cơ chế cải tiến M1: câu agent không trả lời được → gap → người duyệt xác nhận nguồn → kiến thức bổ sung + test regression → đo lại trên cùng bộ golden. Gap lưu ở Supabase (`public.knowedge_gap*`), xem và duyệt trên web tại **Chính sách → Tài liệu nội bộ cho nhân viên → Câu hỏi chưa giải đáp**, hoặc bằng CLI (chạy từ gốc repo, `$env:PYTHONPATH="backend"`):

```powershell
# Vòng 0 trên bộ golden giữ nguyên
python eval/run_scenarios.py --scenarios BTC-cap-nhat-11-2026/test_set/public_sample --config full --out runs/kg-round0/full.jsonl
# Xem gap, tách câu gap thành scenario riêng (không thêm vào golden)
python -m src.knowledge_gap list --out runs/knowledge_gap/pending.json
python -m src.knowledge_gap export-scenario GAP-XXXXXXXXXXXX --out runs/kg-scenarios
# Người duyệt: approve (kèm nguồn, câu trả lời, checks regex) hoặc reject
python -m src.knowledge_gap review GAP-XXXXXXXXXXXX --decision approve --reviewer "Tên" --answer-file runs/answer.txt --checks-file runs/checks.json --source "Nguồn đã xác nhận"
# Vòng 1 và so sánh
python eval/run_scenarios.py --scenarios BTC-cap-nhat-11-2026/test_set/public_sample --config full --out runs/kg-round1/full.jsonl
python -m src.knowledge_gap compare-rounds --scenarios BTC-cap-nhat-11-2026/test_set/public_sample --before runs/kg-round0/full.jsonl --after runs/kg-round1/full.jsonl --before-manifest runs/kg-round0/full.run.json --after-manifest runs/kg-round1/full.run.json --out runs/kg-comparison.json
```

Trạng thái gap: `open → approved → applied → verified`. Giá, tồn kho, trạng thái đơn, thông tin nội bộ và câu y tế không được duyệt thành chính sách. `KNOWLEDGE_GAP_ENABLED=false` tắt thu gap.
Ca gap mới nằm ngoài bộ golden; dùng `python -m src.knowledge_gap compare-rounds`
để so cùng cấu hình giữa hai vòng. Cặp full/baseline trong mỗi vòng phải dùng
cùng snapshot phần bổ sung đã duyệt.
