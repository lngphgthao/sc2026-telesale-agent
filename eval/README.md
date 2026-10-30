# Evaluation

Chat và eval dùng chung backend cổng **8000**, cùng database Supabase. Request eval có token dùng schema riêng trong database đó để cô lập memory giữa scenario, full và baseline.

## Các file cần giữ

| File | Vai trò |
|---|---|
| `run_scenarios.py` | Chạy scenario qua `/api/chat`, thu trace thật |
| `reference_eval.py` | Evaluator chính thức, giữ nguyên |
| `evaluate.py` | Dùng evaluator chính thức, bổ sung coverage, ngưỡng và latency theo protocol |
| `validate_trace.py` | Validate trace JSON hoặc JSONL |
| `setup_test_database.py` | Khởi tạo schema eval khi cài môi trường mới |
| `mock_tools.py` | Logic tham chiếu của BTC; data generator vẫn sử dụng, runner không gọi |
| `llm_judge_rubric.json` | Rubric chấm chính thức |
| `runs/` | Trace, evidence và báo cáo run |

SQL setup nằm tại `backend/src/eval/schema.sql`. Quy định latency nằm tại [docs/evaluation_latency.md](../docs/evaluation_latency.md).

## Backend

Từ `D:\SC2026`, chỉ chạy setup khi chưa có schema eval:

```powershell
python eval/setup_test_database.py
```

Khởi động backend như bình thường; không cần backend riêng cho eval:

```powershell
python -m uvicorn src.api.main:app --app-dir backend --host 0.0.0.0 --port 8000
```

Backend tự nạp token/cấu hình eval từ `.env.eval`, giữ credentials ứng dụng trong `.env`. Có thể dùng `--reload` khi phát triển; tránh sửa code hoặc cấu hình model giữa hai run full/baseline.

Thứ tự LLM: **DeepSeek `deepseek-flash` → Gemini → Groq**. Đặt `DEEPSEEK_API_KEY` trong `.env`, rồi khởi động lại backend. `USE_GROQ_PRIMARY` cũ không thay đổi thứ tự này. Giới hạn DeepSeek có thể cấu hình bằng `LLM_DEEPSEEK_RPM`/`LLM_DEEPSEEK_TPM`. Sau khi đổi provider, thu lại cả full và baseline để so sánh cùng cấu hình.

Mặc định không chặn prompt bằng ngưỡng nội bộ: `PLANNER_MAX_PROMPT_CHARS=0`, `LLM_MAX_INPUT_TOKENS=0`. Backend vẫn ghi số token ước tính và usage thực tế. Chỉ đặt giá trị dương nếu muốn bật lại cap nội bộ; quota/context limit của provider vẫn có hiệu lực.

## Chạy và thu trace

```powershell
cd D:\SC2026\eval

# Smoke một scenario
python run_scenarios.py --scenarios ..\data\test_set\public_sample --scenario SAMPLE-01 --config full --stream --out runs\smoke.json --timeout 180

# Toàn bộ public sample
python run_scenarios.py --scenarios ..\data\test_set\public_sample --config full --stream --out runs\full.json --timeout 180
python run_scenarios.py --scenarios ..\data\test_set\public_sample --config baseline_no_memory --stream --out runs\baseline.json --compare-to runs\full.run.json --timeout 180
```

Runner đọc đệ quy các thư mục scenario. Bộ mới tại `tests/test_set/scenarios_thao` có thể chạy từ thư mục cha:

```powershell
python run_scenarios.py --scenarios ..\tests\test_set --config full --stream --out runs\full.json --timeout 180
python run_scenarios.py --scenarios ..\tests\test_set --config baseline_no_memory --stream --out runs\baseline.json --compare-to runs\full.run.json --timeout 180
```

Thêm `--scenario SC-002` vào cả hai lệnh để smoke test cùng một scenario. Hai run phải dùng cùng bộ scenario, nội dung file, code và cấu hình model; `--compare-to` kiểm tra các điều kiện này.

Mỗi bộ kết quả có bốn file:

- `full.json`: trace dạng mảng JSON, thụt dòng; keys và kiểu dữ liệu theo trace schema, nội dung giữ lời thoại thật; cập nhật sau mỗi lượt hoàn tất.
- `full.jsonl`: cùng dữ liệu, một dòng/lượt, dành cho evaluator chính thức.
- `full.evidence.json`: session, tool/database verification, memory sources và thời gian từng node.
- `full.run.json`: cấu hình/model, trạng thái, số lượt và lỗi của từng scenario.

`--out ...jsonl` cũ vẫn được hỗ trợ và cũng tạo bản `.json`. File có sẵn được bảo vệ; chỉ thêm `--overwrite` khi muốn thay bộ kết quả. `--backend http://127.0.0.1:8000` ghi đè URL trong `.env.eval` khi cần.

Full nạp memory xuyên cuộc gọi; baseline không nạp memory xuyên cuộc gọi nhưng vẫn giữ hội thoại trong cùng session. Cả hai chạy cùng graph, LLM và tool thật. Expected outcomes/assertions không được gửi vào prompt. Scenario thiếu lời khách đầy đủ được báo lỗi, không tự sinh hội thoại từ đáp án.

Retry cùng logical turn chỉ đọc lại kết quả đã hoàn tất. Lượt đang chạy hoặc indeterminate không được thực thi lại. Giữ `run_id` để tra cứu và kiểm tra lỗi trước khi chạy lại.

## Validate và chấm

```powershell
python validate_trace.py runs\full.json
python validate_trace.py runs\baseline.json

python reference_eval.py --scenarios ..\data\test_set\public_sample --trace runs\full.jsonl --baseline runs\baseline.jsonl --out runs\report.json
```

Với bộ mới, xuất báo cáo có kiểm tra độ đầy đủ và điều kiện chấm:

```powershell
python evaluate.py --scenarios ..\tests\test_set --trace runs\full.jsonl --baseline runs\baseline.jsonl --out runs\report.json
```

`evaluate.py` chỉ đọc scenario và trace đã thu; không gọi backend. Có thể đưa bản `.json` hoặc `.jsonl` vào wrapper này. File báo cáo có sẵn được bảo vệ; thêm `--overwrite` khi cần thay. Exit code `0`: đủ điều kiện chấm (xem từng metric đạt/rớt); `3`: báo cáo tạm thời, còn thiếu điều kiện; `2`: đầu vào/lệnh lỗi.

Năm metric M1 giữ nguyên công thức trong `reference_eval.py`: RQR, CCR, TSR, HR giá/KM và số lượt trung bình. Báo cáo thêm TSR theo nhóm ca khó, guardrail violations, calls-to-close, coverage và các ngưỡng RQR giảm tương đối ≥40%, TSR ≥70%, HR ≤5%. Khi baseline RQR bằng 0, mức giảm tương đối là `not_evaluable`.

`system`/`baseline` giữ kết quả chính thức, gồm latency thô. `latency_protocol` tính riêng sau khi bỏ ba lượt warm-up đầu run; ngưỡng latency chỉ đủ mẫu khi có tối thiểu 100 lượt của chế độ tương ứng. Báo cáo p50/p95 và ngưỡng M1 TTFT p95 ≤3.000 ms, Total p95 ≤8.000 ms, Call Brief tối đa ≤5.000 ms; M2 Call Brief tối đa ≤3.000 ms và TTFA p95 ≤2.500 ms khi có phép đo voice thật. Lượt/scenario thiếu không bị âm thầm loại khỏi báo cáo. Ngưỡng quan sát được vẫn mang nhãn `provisional` nếu run thiếu lượt, thiếu bằng chứng cấu hình hoặc extractor chưa được audit.

Tool-Call Accuracy cần annotation tool theo lượt; chi phí cần usage/giá có căn cứ; ASR và RAG cần dữ liệu chấm riêng. Báo cáo nêu rõ dữ liệu thiếu, không tự sinh điểm hay chi phí.

Guardrail violations là số đếm chính thức trên dữ liệu quan sát được. Vì trace đã mask PII, số đếm bằng 0 không chứng minh câu trả lời trước khi mask không lộ PII; phần này cần audit bằng chứng guardrail riêng.

Nếu cần chỉ báo cáo gốc của BTC cho bộ mới, trỏ evaluator chính thức vào thư mục chứa trực tiếp scenario (script này không đọc đệ quy):

```powershell
python reference_eval.py --scenarios ..\tests\test_set\scenarios_thao --trace runs\full.jsonl --baseline runs\baseline.jsonl --out runs\report-official.json
```

Không truyền bản JSON dạng mảng vào evaluator chính thức. Trace lỗi/thiếu lượt không phải kết quả benchmark hoàn chỉnh. Extractor hiện vẫn cần audit thủ công; `qualified_for_metrics=false` được giữ đến khi đủ điều kiện. Exit code: `0` hoàn tất và đủ điều kiện, `2` lỗi/chưa hoàn tất, `3` thu đủ nhưng chưa đủ điều kiện chấm, `130` bị ngắt.

Khi gặp lỗi, xem `*.run.json`, sau đó `*.evidence.json`. Traceback gốc nằm ở cửa sổ backend. Streaming đo TTFT tại block trả lời đã xác thực đầu tiên; buffered dùng TTFT=Total. Planner/tool tokens không tính là câu trả lời hiển thị. Call Brief latency bao gồm bước kiểm tra độ mới.

Evidence có `provider_events` (provider/model, mã lỗi, HTTP status, request ID nếu SDK cung cấp, retry-after, token usage, wait/fallback), `database_metrics`, `reused_tool_evidence` và `completion_status`. Lượt `incomplete` không được coi là benchmark thành công. Lỗi SSE trước khi có response được giữ trong `error_details` của scenario, kèm session/turn để tra cứu. Các trường chẩn đoán không được thêm vào trace schema chính thức.

Backend kiểm tra toàn bộ answer manifest trước khi stream; thiếu quote/stock phải quay về planner. Evidence giá/kho chỉ được dùng lại trong cùng session, cùng ngày và còn hiệu lực. Đặt `LLM_GEMINI_RPM`, `LLM_GEMINI_TPM`, `LLM_GROQ_RPM`, `LLM_GROQ_TPM` trong `.env` theo hạn mức thực tế của tài khoản; mặc định chưa áp một con số quota suy đoán. Gate vẫn giới hạn một lời gọi đồng thời/provider/model và tôn trọng retry-after. Nâng billing Google do chủ tài khoản thực hiện; backend không tự thay model hoặc tài khoản.
