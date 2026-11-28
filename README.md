# SC2026

Harness agent hỗ trợ telesale tiếng Việt: backend FastAPI/LangGraph và frontend Next.js. Hệ thống nhớ khách qua nhiều phiên và nhiều kênh, dựng Call Brief khi khách quay lại, tự đánh giá và cải tiến qua Knowledge Gap Loop.

Tài liệu: [kiến trúc](docs/architecture.md), [luồng harness/graph](docs/graph-flow.md), [đánh giá và Knowledge Gap Loop](tools/evaluation/README.md), [sinh dataset](tools/data-generation/README.md).

Bàn giao: [bảng nghiệm thu theo đề](docs/acceptance.md), [cách chạy kiểm thử và CI](docs/testing.md). Test qua chưa đồng nghĩa đã đạt nghiệm thu nghiệp vụ hoặc benchmark.

Restructure: [các đợt di chuyển và trạng thái](docs/restructure.md).

## Cấu trúc thư mục

```text
SC2026/
├── apps/
│   ├── api/
│   │   ├── src/vectoriis/       # Package API, agent, tools, memory và tích hợp
│   │   ├── tests/               # unit/ và integration/
│   │   ├── data/rag_index/      # Index BM25 + cache embedding đã dựng sẵn cho RAG
│   │   ├── requirements.txt
│   │   ├── pyproject.toml       # Metadata và cấu hình cài package
│   │   └── Dockerfile
│   └── web/                     # Next.js: chat, Call Brief, timeline bộ nhớ, trang đánh giá
├── reference/                   # Gói dữ liệu BTC: catalog, policy, schema, test mẫu, reference_eval
├── tools/
│   ├── data-generation/         # Pipeline sinh dataset hội thoại + bộ test (vectoriis_datagen)
│   └── evaluation/              # Runner kịch bản, chấm điểm, latency, so sánh biến thể (vectoriis_eval)
├── datasets/telesales-v1/       # dataset/ (transcript, manifest, ASR ground truth), test_set/, reports/
├── scripts/
│   ├── database/                # Nạp dữ liệu tham chiếu, sinh seed.sql, migration lịch sử
│   ├── setup_asr.py             # Tải model ASR local
│   └── prepare_bge_fp16.py      # Lưu BGE-M3 bản FP16 (tiết kiệm RAM)
├── supabase/                    # config.toml, migrations/, seed.sql cho Supabase local
├── tests/                       # Smoke test xuyên service và Docker
├── docs/                        # architecture.md, graph-flow.md
├── runs/                        # Kết quả chạy eval cục bộ (không commit)
├── run_eval.py                  # Điểm vào chấm một phát (ngày chấm BTC), gọi vectoriis_eval.run_eval
├── compose.yaml                 # Điều phối container API, web và Qdrant
├── config.env                   # Cấu hình hệ thống (model, cờ tính năng, RAG, timeout), được commit
├── .env.example                 # Mẫu .env: chỉ API key, token, chuỗi kết nối database
└── pytest.ini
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

## Cài đặt từ đầu

Các lệnh dưới đây dùng Windows PowerShell và chạy từ gốc repo. Trên Linux/macOS, thay `.\.venv\Scripts\Activate.ps1` bằng `source .venv/bin/activate` và `$env:X="y"` bằng `export X=y`.

### 0. Phần mềm cần có

- Python 3.11.
- Node.js 20.9+ và npm. Supabase CLI được gọi qua `npx`, không cần cài riêng.
- Docker Desktop đang chạy. Supabase local và Qdrant đều chạy trong Docker.
- FFmpeg trong `PATH`. Chỉ cần khi xử lý file ghi âm.
- Khi build Docker lần đầu nên dành ít nhất 20 GB đĩa trống cho image và build cache: bộ Torch mặc định trên Linux kéo thêm CUDA dù Compose hiện chạy CPU. BGE-M3 khoảng 2,3 GB và model ASR khoảng 135 MB chiếm thêm dung lượng. Đây là dự trù, không phải image đã được tối ưu dung lượng.

### 1. Python và frontend

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ./apps/api
npm --prefix apps/web ci
```

`requirements.txt` cài `torch` bản mặc định của pip. Máy có GPU NVIDIA muốn BGE-M3 chạy trên GPU thì cài lại torch bản CUDA theo hướng dẫn ở pytorch.org, Mặc định `BGE_M3_DEVICE` để trống nên tự dùng GPU khi có CUDA, không thì dùng CPU.

### 2. Cấu hình và key

Thiết lập được chia làm hai file ở gốc repo:

| File | Nội dung | Commit |
| --- | --- | --- |
| `config.env` | Toàn bộ cấu hình không bí mật: model, thứ tự provider, cờ P3/P7, RAG, timeout, đường dẫn model, URL dịch vụ. Đây là cấu hình dùng để nộp và chấm | Có |
| `.env` | Chỉ bí mật: API key, token, chuỗi kết nối database | Không |

Thứ tự ưu tiên: biến môi trường của hệ thống, rồi `.env`, rồi `config.env`. Muốn đổi một cấu hình trên máy mình thì đặt biến cùng tên trong `.env`, không cần sửa `config.env`.

```powershell
Copy-Item .env.example .env
```

Chỉ cần điền những key sau vào `.env`:

| Biến | Lấy ở đâu |
| --- | --- |
| `DEEPSEEK_API_KEY` | Key DeepSeek. LLM chính |
| `OPENAI_API_KEY` | Để trống khi dùng DeepSeek + BGE mặc định. Chỉ điền nếu chủ động bật OpenAI |
| `HF_TOKEN` | Tùy chọn. Chỉ cần khi Hugging Face giới hạn tải BGE-M3 |
| `GEMINI_API_KEY` | Tùy chọn. Chỉ để sinh lại dataset |

`SUPABASE_DATABASE_URL` và `SUPABASE_KEY` trong `.env.example` đã điền sẵn giá trị mặc định của Supabase local. Các giá trị này giống nhau trên mọi máy chạy `npx supabase start`. `config.env` trỏ sẵn `SUPABASE_URL` tới `http://127.0.0.1:54321` và `QDRANT_URL` tới `http://localhost:6333`. Next.js đọc `BACKEND_URL` và `BACKEND_INTERNAL_TOKEN` từ hai file này.

### 3. Supabase local: schema và dữ liệu

```powershell
npx supabase start
```

`supabase start` kéo image Postgres, áp toàn bộ `supabase/migrations/`, rồi chạy `supabase/seed.sql`. Seed nạp dữ liệu từ gói BTC:

- 50 khách CRM có SĐT, Zalo ID, FB ID. Một vài khách có sẵn phiên, episode và đơn hàng từ trước.
- 40 sản phẩm, 96 biến thể, tồn kho theo ngày và 13 chương trình khuyến mãi.
- 14 tài liệu chính sách (metadata và phiên bản).

Lần đầu chạy mất vài phút để tải image. Studio xem dữ liệu ở `http://127.0.0.1:54323`. Kiểm tra trạng thái bằng `npx supabase status`.

### 4. Qdrant local và index RAG

```powershell
docker compose up -d qdrant
python -m vectoriis.modules.knowledge.rag.ingest --target all
```

Lệnh `ingest` dựng 3 collection: `policies`, `products` và `internal`. Mỗi collection gồm vector `dense_bge` 1024 chiều và BM25 sparse. Sau đó lệnh kiểm tra Recall@5 trên bộ câu hỏi gán nhãn của BTC rồi trỏ alias vào bản mới. Lần đầu chạy sẽ tải BGE-M3 về cache của Hugging Face; không gọi OpenAI khi `RAG_EMBEDDER=bge`.

Ingest chỉ tái sử dụng index nếu corpus, model/cấu hình embedding, BM25, alias, số chiều và số điểm thực tế khớp. Manifest dùng đường dẫn BM25 tương đối nên đọc được sau khi đổi máy hoặc chạy container; manifest cũ được chuyển đường dẫn khi đọc và yêu cầu dựng lại một lần để ghi danh tính model. Các collection cũ được giữ để rollback, không tự động xóa khi ingest. Chỉ chạy một tiến trình ingest tại một thời điểm.

### 5. Model local

```powershell
python scripts/setup_asr.py --with-vad   # ASR Zipformer + VAD vào .models/ (khoảng 80 MB)
python scripts/prepare_bge_fp16.py       # Tùy chọn: BGE-M3 FP16 vào .models/bge-m3-fp16, giảm khoảng 1,4 GB RAM
```

Có thể thêm `--with-diarization` (tách người nói, khoảng 55 MB) và `--with-qwen` (sửa tên sản phẩm trong transcript ASR) vào lệnh `setup_asr.py`.

### 6. Kiểm tra cài đặt

```powershell
python -m uvicorn vectoriis.api.app:app --port 8000
# Mở terminal khác:
Invoke-RestMethod http://localhost:8000/health
```

## Chạy hệ thống

Mỗi service chạy trong một terminal riêng. Supabase và Qdrant phải đang chạy (`npx supabase status`, `docker compose ps`).

```powershell
# Backend: http://localhost:8000, Swagger ở /docs
.\.venv\Scripts\Activate.ps1
python -m uvicorn vectoriis.api.app:app --host 0.0.0.0 --port 8000 --reload

# Frontend: http://localhost:3001
npm --prefix apps/web run dev
```

Kịch bản demo theo mục C.6 của đề:

1. Mở web, chọn kênh và nhập SĐT của một khách mới. Agent tư vấn, báo giá và khuyến mãi lấy từ tool. Khách hẹn "để hỏi người nhà". Bấm kết thúc phiên để ghi episodic và profile.
2. Mở phiên mới với cùng SĐT. Call Brief hiện ngay, agent mở đầu bằng câu xác nhận tiếp nối, không hỏi lại thông tin đã có, rồi chốt đơn.
3. Mở phiên thứ ba để đổi size hoặc hỏi vận đơn. Agent biết đúng đơn nào. Timeline bộ nhớ hiện ở cột hồ sơ khách.

Dữ liệu BTC lấy mốc "hôm nay" là `2026-10-15`. Catalog trên API mặc định đọc theo ngày này.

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

Compose chạy Qdrant, backend và frontend. Supabase vẫn chạy bằng `npx supabase start` như ở bước 3. Container mặc định gọi Supabase local qua `host.docker.internal`, không phải đổi các biến `SUPABASE_*` dùng khi chạy trên host. Nếu dùng database khác, đặt `DOCKER_DATABASE_URL`, `DOCKER_SUPABASE_URL` và tùy chọn `DOCKER_POOLER_URL` trong `.env`. Compose nạp `config.env` trước, rồi `.env`, sau đó áp các URL dành riêng cho container.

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

Container backend gắn `apps/api/data` (index RAG) và `.models` (ASR, bản BGE FP16 tùy chọn) từ máy host. BGE chuẩn dùng volume `huggingface_cache`; lần đầu container có thể cần tải model, cache host không tự xuất hiện trong container. Image có FFmpeg/ffprobe và catalog/policy/schema BTC cần cho runtime. Chạy bước 4 và 5 trước khi build.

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
