# SC2026

Harness agent hỗ trợ telesale tiếng Việt: backend FastAPI/LangGraph và frontend Next.js. Hệ thống nhớ khách qua nhiều phiên và nhiều kênh, dựng Call Brief khi khách quay lại, tự đánh giá và cải tiến qua Knowledge Gap Loop.

Tài liệu: [kiến trúc](docs/architecture/overview.md), [luồng harness/graph](docs/architecture/graph-flow.md), [đánh giá và Knowledge Gap Loop](tools/evaluation/README.md), [sinh dataset](tools/data-generation/README.md).

Bàn giao: [bảng nghiệm thu theo đề](docs/acceptance/checklist.md), [cách chạy kiểm thử và CI](docs/development/testing.md). Test qua chưa đồng nghĩa đã đạt nghiệm thu nghiệp vụ hoặc benchmark.

Restructure: [các đợt di chuyển và trạng thái](docs/development/restructure.md).

## Cấu trúc thư mục

```text
SC2026/
├── apps/
│   ├── api/                     # Backend FastAPI/LangGraph (package `vectoriis`)
│   │   ├── src/vectoriis/
│   │   │   ├── api/             # app.py, router, schema HTTP, gateway
│   │   │   ├── agent/           # graph, node, guardrails, prompts
│   │   │   ├── modules/         # commerce, customers, memory, knowledge, speech, conversations
│   │   │   ├── integrations/    # llm, embeddings, qdrant, mcp, langfuse, telegram
│   │   │   ├── eval/            # hook runtime cho chế độ đánh giá
│   │   │   └── common/, bootstrap.py, settings.py, paths.py
│   │   ├── tests/               # unit/ và integration/
│   │   ├── data/rag_index/      # Index BM25 + cache embedding đã dựng sẵn cho RAG
│   │   └── Dockerfile
│   └── web/                     # Next.js: chat, Call Brief, timeline bộ nhớ, trang đánh giá
├── tools/
│   ├── data-generation/         # Sinh dataset hội thoại + bộ test (vectoriis_datagen)
│   └── evaluation/              # Runner kịch bản, chấm điểm, latency, so sánh (vectoriis_eval)
├── reference/                   # Gói dữ liệu BTC: catalog, policy, schema, test mẫu, reference_eval
├── datasets/telesales-v1/       # Transcript, manifest, ASR ground truth, test_set/, reports/
├── supabase/                    # config.toml, migrations/, seed.sql, schema-target/, legacy-app-migrations/
├── contracts/openapi.json       # Hợp đồng HTTP, sinh bằng scripts/export_openapi.py
├── scripts/                     # setup.py (khởi tạo), database/, setup_asr.py, export_openapi.py
├── tests/                       # Test xuyên dịch vụ (e2e/) và test cấp repo
├── docs/                        # architecture/, acceptance/, development/
├── runs/                        # Kết quả chạy eval cục bộ (không commit)
├── run_eval.py                  # Điểm vào chấm một phát (ngày chấm BTC)
├── compose.yaml                 # Điều phối container API, web và Qdrant
├── config.env                   # Cấu hình không bí mật (model, cờ tính năng, RAG, timeout), được commit
├── .env.example                 # Mẫu .env: chỉ API key, token, chuỗi kết nối database
└── pyproject.toml               # Cấu hình pytest chung
```

## Model và nhà cung cấp

| Thành phần | Model | Chạy ở đâu |
| --- | --- | --- |
| LLM (planner, intake, review, tóm tắt phiên) | DeepSeek `deepseek-flash` | API, `LLM_PROVIDER_ORDER=deepseek` |
| Embedding RAG | `BAAI/bge-m3` | Local (CPU hoặc GPU) |
| Vector DB | Qdrant 1.19 | Local, Docker |
| Bộ nhớ khách, CRM, catalog, checkpoint | PostgreSQL | Supabase local, Docker |
| ASR | `hynt/Zipformer-30M-RNNT-6000h` (sherpa-onnx) | Local, CPU |
| Sinh dataset (không thuộc đường chat) | Gemini / OpenAI | API |

Bảng đầy đủ kèm tên biến nằm ở đầu [config.env](config.env).

## Cài đặt và chạy

Lệnh dưới đây dùng PowerShell, chạy từ gốc repo. Trên Linux/macOS dùng `source .venv/bin/activate` thay cho `Activate.ps1`.

### 1. Cần có sẵn

Python 3.11+, Node.js 20.9+ (kèm npm), Docker Desktop đang chạy, FFmpeg (chỉ khi xử lý ghi âm). Dành khoảng 20 GB đĩa trống cho image Docker và model.

### 2. Cài thư viện

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ./apps/api
npm --prefix apps/web ci
```

Chạy eval hoặc sinh dữ liệu thì cài thêm: `pip install -e ./tools/evaluation -e ./tools/data-generation`.

### 3. Điền key

```powershell
Copy-Item .env.example .env
```

Mở `.env` và điền `DEEPSEEK_API_KEY` (LLM chính). Các biến còn lại để mặc định: `.env` chỉ chứa bí mật, mọi cấu hình khác nằm trong `config.env` (đã commit). Muốn đổi một cấu hình trên máy mình, đặt biến cùng tên trong `.env`.

### 4. Khởi tạo dữ liệu

```powershell
python scripts/setup.py
```

Script này tự làm theo thứ tự: bật Supabase local (schema và dữ liệu mẫu), nạp catalog nếu trống, bật Qdrant, dựng index RAG, tải model ASR. Bước nào đã xong thì bỏ qua, không xóa dữ liệu. Lần đầu mất vài phút vì tải image Docker và model BGE-M3 (khoảng 2,3 GB).

| Lệnh | Tác dụng |
| --- | --- |
| `python scripts/setup.py --check` | Chỉ kiểm tra môi trường, không thay đổi gì |
| `python scripts/setup.py --skip-rag --skip-models` | Bỏ qua các bước nặng |

Muốn chạy từng bước tay, hoặc nạp lại từ đầu: xem [Nạp lại dữ liệu từ đầu](#nạp-lại-dữ-liệu-từ-đầu).

### 5. Chạy

Mở hai terminal (đã kích hoạt `.venv` ở terminal đầu):

```powershell
python -m uvicorn vectoriis.api.app:app --port 8000   # Backend: http://localhost:8000 (Swagger: /docs)
npm --prefix apps/web run dev                         # Frontend: http://localhost:3000
```

Kiểm tra backend: `Invoke-RestMethod http://localhost:8000/health`.

### Dùng thử

1. Mở web, chọn kênh, nhập SĐT của khách mới. Agent tư vấn bằng giá và khuyến mãi lấy từ tool. Bấm kết thúc phiên để lưu bộ nhớ.
2. Mở phiên mới với cùng SĐT: Call Brief hiện ngay, agent chào tiếp nối và không hỏi lại thông tin đã có.
3. Mở phiên thứ ba để đổi size hoặc hỏi đơn. Timeline bộ nhớ hiện ở cột hồ sơ khách.

Dữ liệu BTC lấy "hôm nay" là `2026-10-15`; catalog trên API mặc định theo ngày này.

### Tùy chọn

- **GPU:** `requirements.txt` cài `torch` bản mặc định. Máy có GPU NVIDIA muốn BGE-M3 chạy trên GPU thì cài lại torch CUDA theo pytorch.org.
- **Giảm RAM:** `python scripts/prepare_bge_fp16.py` lưu BGE-M3 bản FP16 (tiết kiệm khoảng 1,4 GB).
- **ASR nâng cao:** `python scripts/setup_asr.py --with-vad --with-diarization --with-qwen` (tách người nói, sửa tên sản phẩm trong transcript).
- **Key khác trong `.env`:** `HF_TOKEN` (khi Hugging Face giới hạn tải model), `GEMINI_API_KEY` (chỉ để sinh lại dataset), `OPENAI_API_KEY` (chỉ khi chủ động bật OpenAI).

## Chạy đánh giá

### Lệnh chấm một phát (ngày chấm BTC)

Cần Supabase và Qdrant đang chạy, và `.env` đã có key. Không cần tự mở backend.

```powershell
python run_eval.py --scenarios reference/test_set/public_sample --config full --out runs/eval/full.jsonl --run-id eval
python run_eval.py --scenarios reference/test_set/public_sample --config baseline_no_memory --out runs/eval/baseline.jsonl --run-id eval
python reference/eval/reference_eval.py --scenarios reference/test_set/public_sample --trace runs/eval/full.jsonl --baseline runs/eval/baseline.jsonl --out runs/eval/report.json
```

`run_eval.py` chạy lần lượt các bước sau:

1. Nạp catalog BTC nếu `public.products` còn trống. Bước này chỉ chạy với database local.
2. Tạo schema eval riêng (`sc2026_eval_data`) và token trong `.env.eval`. Hai thứ này tự sinh ở lần đầu.
3. Dựng index RAG nếu chưa có.
4. Mở backend ở một cổng trống và nạp `seed_history` của từng kịch bản.
5. Chạy hết các lượt rồi tắt backend.

Hai cấu hình `full` và `baseline_no_memory` dùng cùng model và cùng tham số. Khác biệt duy nhất là baseline không nạp bộ nhớ phiên trước. Cạnh mỗi trace có `.run.json` (trạng thái), `.diagnostics.jsonl` và `.backend.log`. Muốn chấm bộ khác, đổi `--scenarios`. Ví dụ bộ test tự sinh gồm 97 kịch bản: `datasets/telesales-v1/test_set/scenarios`.

File trace chứa SĐT và địa chỉ trong tham số tool và `memory_writes`, đúng quy tắc của BTC. Không chia sẻ trace ra ngoài mục đích chấm.

### Các phép đo khác

```powershell
python reference/eval/run_rag_eval.py                 # Recall@3/@5 RAG trên 60 câu gán nhãn, ghi vào runs/rag
python -m pytest -q                                              # Unit + integration (không gọi API thật)
```

Chạy từng kịch bản, kiểm tra trace, chấm latency, so sánh biến thể và chạy vòng cải tiến Knowledge Gap (vòng 0 → vòng 1): xem [tools/evaluation/README.md](tools/evaluation/README.md).

## Chạy ASR cho BTC

Cần Python 3.10+ và `ffmpeg`/`ffprobe` trong PATH. Tạo môi trường từ gốc repo:

```sh
python -m venv .venv
```

Windows PowerShell: `.\.venv\Scripts\Activate.ps1`. Linux/macOS: `source .venv/bin/activate`.
Sau khi kích hoạt:

```sh
python -m pip install -r requirements.txt
python scripts/download_models.py
python -m vectoriis.modules.speech.btc_run --audio-dir reference/asr/audio --output out/ --reference-date 2026-10-15
```

`requirements.txt` ở gốc chỉ cài môi trường ASR và editable package, không thay cách
cài backend đầy đủ trong `apps/api/requirements.txt`. Không cần đặt `PYTHONPATH`.
Lệnh tải model dùng thư viện chuẩn Python, tải vào `.models/`: Hynt offline revision
`ad6f873b5f5b6ed083821253a88d81afed2505c4`, Silero, Reverb, ERes2Net; tổng
79.814.246 byte (76,12 MiB), 7 file. Nguồn và SHA256 trong
`apps/api/src/vectoriis/modules/speech/model_assets.json`. File đúng hash được bỏ qua; tải sai hash bị từ
chối, không thay file cũ. ERes2Net upstream chỉ khác metadata producer_version:
script chỉ nhận export có hash đã đăng ký, chuẩn hóa metadata này rồi xác minh
hash bản triển khai; không thay graph/trọng số. Không cài driver/CUDA/toolkit.

`--audio-dir` và `--output` bắt buộc. Chạy các WAV trực tiếp trong thư mục theo tên,
ID là tên bỏ đuôi (`D05.wav` → `D05`); ID theo hợp đồng pipeline hiện tại: chữ/số
ASCII, `_`, `-`, dài 1–128. Thư mục output phải mới hoặc rỗng. Model được nạp một
lần cho cả batch; mỗi đoạn nhận dạng vẫn có stream độc lập. File lỗi có mục BTC
rỗng hợp lệ, ghi lỗi và tiếp tục; mã thoát cuối khác 0.

Runner BTC cố định cấu hình bàn giao: U1+U3, Silero, beam 4, padding 0,16 giây,
CPU 4 luồng, Qwen tắt, ghép sau ASR 0,6 giây. Dùng snapshot catalog công khai
`reference/catalog/products.json` (40 sản phẩm), ghi hash vào manifest,
không gọi Supabase. CLI tổng quát `python -m vectoriis.modules.speech` vẫn giữ các tùy chọn cũ.
Không thay micro, model streaming hoặc đệm cuối.

`--gt reference/asr/ground_truth.json` là tùy chọn để chấm sau inference. Cú pháp đầy đủ
(phần trong ngoặc vuông là tùy chọn, không gõ dấu ngoặc):

```text
python -m vectoriis.modules.speech.btc_run --audio-dir reference/asr/audio --output out/ --reference-date 2026-10-15 [--gt reference/asr/ground_truth.json]
```

Ngày tham chiếu do BTC định nghĩa; khi chấm không có GT thì truyền bằng
`--reference-date`. Ngày CLI được ưu tiên; nếu không truyền thì đọc riêng
`reference_date` ở root của `--gt` trước inference. Thiếu cả hai nguồn ngày,
runner dừng ngay trước nhận dạng với exit2 và thông báo:
“Thiếu reference_date: truyền --reference-date YYYY-MM-DD theo ngày BTC công bố.”
Không lấy ngày hiện tại và không có `--allow-today`. Log/manifest ghi ngày và nguồn.
Phần transcript/entity GT chỉ đọc sau khi nhận dạng xong toàn bộ file, để chấm.

Output gồm `hypotheses.json` (T3b raw + sửa cách viết size/COD an toàn), `raw/`
(output đầy đủ), `run_manifest.json` (commit, hash source/model/catalog, cấu hình,
thời gian nạp và từng file), và `metrics.json`/`scoring/` nếu có `--gt`.
Scorer BTC nguyên bản được đóng gói với SHA256
`a99265d5a62d4da879b70cc899aac993f221042d4b3992b3394c708983247def`.
Kiểm tra coverage và exit code khi có file lỗi: scorer gốc bỏ qua entity theo lượt
của mục không có turns, nên không coi điểm đó là đủ để kết luận batch thành công.

Xem [bàn giao ASR hiện tại](FINAL_SUMMARY.md) và
[báo cáo hệ thống ASR](docs/ASR_REPORT.md).

## Xử lý sự cố thường gặp

| Triệu chứng | Nguyên nhân và cách xử lý |
| --- | --- |
| `ModuleNotFoundError: vectoriis` (hoặc `vectoriis_eval`) | Chưa cài package vào virtualenv đang dùng: `pip install -e ./apps/api` (và `-e ./tools/evaluation -e ./tools/data-generation`) |
| `npx supabase start` lỗi hoặc treo | Docker Desktop chưa chạy, hoặc cổng 54321–54324 đang bị chiếm. Kiểm tra bằng `npx supabase status` |
| `/health/ready` trả 503, agent không tra được chính sách | Index RAG chưa dựng hoặc lệch model: `python -m vectoriis.modules.knowledge.rag.ingest --target all` |
| Catalog và danh sách sản phẩm trống | Bảng `products` chưa có dữ liệu: `python scripts/database/import_reference_data.py` |
| Agent không trả lời, log báo thiếu key | `DEEPSEEK_API_KEY` trống trong `.env` |
| Upload ghi âm lỗi | Thiếu FFmpeg trong `PATH` hoặc chưa chạy `python scripts/setup_asr.py --with-vad` |
| Không rõ môi trường thiếu gì | `python scripts/setup.py --check` |

## Nạp lại dữ liệu từ đầu

| Muốn | Lệnh |
| --- | --- |
| Xóa sạch Postgres local, áp lại migration và seed | `npx supabase db reset` |
| Sinh lại `seed.sql` sau khi đổi dữ liệu trong `reference/` | `python scripts/database/import_reference_data.py --write-seed`, rồi `npx supabase db reset` |
| Nạp catalog vào DB đang chạy mà không xóa bộ nhớ khách | `python scripts/database/import_reference_data.py` |
| Dựng lại index RAG dù corpus không đổi | `python -m vectoriis.modules.knowledge.rag.ingest --target all --force` |
| Xóa toàn bộ dữ liệu Qdrant | `docker compose down -v`, rồi `docker compose up -d qdrant` và chạy lại `ingest` |
| Dừng Supabase local | `npx supabase stop` (dữ liệu giữ lại) hoặc `npx supabase stop --no-backup` (xóa) |

`import_reference_data.py` chỉ ghi vào host `127.0.0.1` hoặc `localhost`. Muốn ghi vào database khác phải thêm `--allow-remote`.

## Chạy bằng Docker Compose

Compose chạy Qdrant, backend và frontend. Supabase vẫn chạy bằng `npx supabase start` (bước 4 ở trên). Container mặc định gọi Supabase local qua `host.docker.internal`, không phải đổi các biến `SUPABASE_*` dùng khi chạy trên host. Nếu dùng database khác, đặt `DOCKER_DATABASE_URL`, `DOCKER_SUPABASE_URL` và tùy chọn `DOCKER_POOLER_URL` trong `.env`. Compose nạp `config.env` trước, rồi `.env`, sau đó áp các URL dành riêng cho container.

```powershell
docker compose build
docker compose up -d
docker compose ps
docker compose logs --tail=100 backend
docker compose down
```

| Service | URL |
| --- | --- |
| Backend | `http://localhost:8000` |
| Frontend | `http://localhost:3000` |
| Qdrant | `http://localhost:6333/dashboard` |

Container backend gắn `apps/api/data` (index RAG) và `.models` (ASR, bản BGE FP16 tùy chọn) từ máy host. BGE chuẩn dùng volume `huggingface_cache`; lần đầu container có thể cần tải model, cache host không tự xuất hiện trong container. Image có FFmpeg/ffprobe và catalog/policy/schema BTC cần cho runtime. Chạy `python scripts/setup.py` trước khi build.

Health check Compose dùng `/health/ready` để kiểm tra RAG theo model đang cấu hình, không bắt OpenAI key khi dùng BGE. `/health` chỉ kiểm tra process. Readiness chưa thay thế phép thử ASR/LLM/DB hoặc đo chất lượng RAG. Smoke test sau khi stack đã lên: `python tests/test_docker_stack.py`; script giữ cookie phiên khách giữa các request.

Không dùng `docker compose config` khi output có thể bị chia sẻ, vì lệnh này render cả secret từ `.env`. Dùng `docker compose config --no-interpolate`.

## HTTP API

`/api/sessions`, `/api/customers`, `/api/products`, `/api/promotions`, `/api/policies`, `/api/transcriptions`, `/api/chat` và `/api/knowledge-gaps` cần header `X-Internal-Token` khi đã đặt `BACKEND_INTERNAL_TOKEN`. Với `ENV=production`, process không nhận request nếu token rỗng. `/api/eval/*` dùng token riêng `X-SC2026-Eval-Token` và tắt khi eval chưa bật. `/health` không cần token.

JSON dùng snake_case. Lỗi có dạng `{"error": {"code", "message", "details"}}`. Danh sách phân trang bằng `limit` (1-100) và `cursor`, trả về `{"data": [...], "next_cursor"}`.

| Route | Mục đích |
| --- | --- |
| `POST /api/sessions` | Mở phiên và nhận diện khách (`channel`, `identity`), trả Call Brief |
| `GET /api/sessions`, `GET /api/sessions/stats` | Hộp thư phiên và bộ đếm cho workspace |
| `GET /api/sessions/{id}`, `GET /api/sessions/{id}/turns` | Khôi phục phiên và transcript đã che PII |
| `POST /api/sessions/{id}/turns` | Chạy một lượt; `Accept: text/event-stream` để nhận SSE |
| `POST /api/sessions/{id}/end` | Kết thúc phiên, ghi episodic/profile (idempotent) |
| `GET /api/customers`, `GET /api/customers/{id}` | Danh bạ và hồ sơ khách (SĐT đã che) |
| `GET /api/customers/{id}/orders`, `/callbacks`, `/memory-events` | Đơn, lịch gọi lại, dòng thời gian bộ nhớ |
| `GET /api/products`, `GET /api/promotions` | Danh mục, tồn kho và KM theo ngày `on` |
| `GET /api/policies`, `GET /api/policies/{id}` | Chính sách hiện hành/hết hiệu lực (không trả tài liệu nội bộ) |
| `POST /api/transcriptions` | ASR local cho file ghi âm (multipart `file`) |

Ví dụ mở phiên rồi gửi một lượt:

```powershell
$session = Invoke-RestMethod -Uri http://localhost:8000/api/sessions -Method Post -ContentType "application/json" `
  -Body '{"channel":"hotline","identity":{"phone":"0912345678"}}'
Invoke-RestMethod -Uri "http://localhost:8000/api/sessions/$($session.session_id)/turns" -Method Post -ContentType "application/json" `
  -Body '{"turn_id":"demo-turn-1","message":"Mình muốn mua máy lọc không khí"}'
```

`turn_id` là idempotency key: gửi lại cùng `turn_id` và cùng nội dung thì backend phát lại lượt đã lưu. Với SSE, mỗi frame có `event: <type>` và `data: <json>`, trong đó `type` là một trong `session`, `call_brief`, `tool_call`, `token`, `memory_event`, `response`, `error`. Frame cuối luôn là `{"type": "done"}`.

## Telegram (tùy chọn)

Worker chạy riêng, gọi `/api/sessions` và gửi `X-Internal-Token` khi token đã đặt. Giữ `TELEGRAM_PUBLIC=false` trừ khi cố ý mở bot cho mọi tài khoản.

```powershell
python -m vectoriis.integrations.telegram.adapter --check
python -m vectoriis.integrations.telegram.adapter
```

## Trước khi mở ra ngoài máy local

- Đặt `ENV=production` và một `BACKEND_INTERNAL_TOKEN` dài, ngẫu nhiên. Frontend, worker Telegram và runner eval dùng chung giá trị này.
- `FRONTEND_ORIGIN` liệt kê origin thật. CORS không nhận `*`.
- Giữ `MCP_HTTP_ENABLED=false`. Năm route `/mcp/*` tạo đơn và ghi memory mà không kiểm token ứng dụng. Graph vẫn gọi tool trong process.
- Không publish cổng 8000. Frontend là cửa ra; backend chỉ nhận kết nối từ proxy hoặc mạng riêng.
- Không đưa secret, database local, cache Qdrant/BM25 hay output chạy thử vào Git. Xem `.gitignore`.
