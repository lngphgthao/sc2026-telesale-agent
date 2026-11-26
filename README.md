# SC2026

Harness agent hỗ trợ telesale tiếng Việt: backend FastAPI/LangGraph và frontend Next.js. Phạm vi từng phần: [kiến trúc](docs/architecture.md). Cách đọc các file Markdown: [docs/README.md](docs/README.md). Lệnh kiểm thử nằm ở [mục dưới](#kiểm-thử).

## Cấu trúc thư mục

```text
SC2026/
├── backend/
│   ├── src/                     # FastAPI, agent graph, tools, memory, services
│   ├── tests/
│   │   ├── unit/
│   │   └── integration/
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/                     # Next.js app, feature UI, hooks, types
│   └── Dockerfile
├── data/                        # Reference catalog/policy, schemas, evaluation, ASR
├── generated/
│   └── scenario-dataset/        # Scenarios, transcripts, and generation artifacts
├── data_gen/                    # Dataset, test-set, and audio generation pipeline
├── eval/                        # Scenario runner, trace validator, evaluator
├── scripts/
│   ├── database/
│   └── development/
├── supabase/                    # Local Supabase design schema and seed
├── tasks/                       # Dataset pipeline plan and checklist
├── tests/                       # Cross-service and Docker smoke tests
├── docs/                        # Architecture, spec, progress, and database notes
├── compose.yaml
├── .dockerignore
├── .gitignore
├── .env.example
├── AGENTS.md
└── pytest.ini
```

Quy ước tên: Python dùng `snake_case` (class dùng `PascalCase`); React component dùng `PascalCase.tsx`; hook dùng tiền tố `use-`; thư mục và tài liệu mới dùng `kebab-case`. Dữ liệu benchmark giữ nguyên tên và đường dẫn nguồn để các công cụ và kịch bản hiện có tiếp tục hoạt động.

## Yêu cầu môi trường

### Chạy local

- Python 3.11 hoặc tương thích.
- Node.js 20.9+ và npm.
- Tài khoản/API key cho các dịch vụ cần dùng.

### Chạy Docker

- Docker Desktop đang chạy Linux containers.
- Docker Compose plugin.

## Cấu hình biến môi trường

Tạo file local từ template:

```powershell
Copy-Item .env.example .env
```

Điền các giá trị thật trong `.env`:

| Biến                                  | Mục đích                                                                                               |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| `LLM_PROVIDER_ORDER`                  | Thứ tự chat: `openai,deepseek` hoặc `deepseek,openai`. Agent đang chạy chỉ dùng hai provider này       |
| `OPENAI_API_KEY` / `OPENAI_MODEL`     | Chat OpenAI. Mặc định model `gpt-4.1-mini`                                                             |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_MODEL` | Chat DeepSeek. Mặc định `deepseek-flash`, thinking tắt                                                 |
| `OPENAI_EMBEDDING_MODEL`              | Embedding RAG, mặc định `text-embedding-3-small`, 1536 chiều                                           |
| `RAG_EMBEDDER`                        | `openai` (mặc định) hoặc `bge` (BGE-M3 local). `RAG_BGE_FALLBACK=1` mới cho BGE trả lời khi OpenAI lỗi |
| `QDRANT_URL` / `QDRANT_API_KEY`       | Qdrant cho RAG. Compose local trỏ `http://qdrant:6333`                                                 |
| `SUPABASE_DATABASE_URL`               | PostgreSQL cho working memory, episode và profile                                                      |
| `SUPABASE_POOLER_URL`                 | Pooler session cho checkpointer. Không đổi sang transaction pooler 6543 nếu chưa kiểm                  |
| `SUPABASE_URL` / `SUPABASE_KEY`       | Đọc catalog, biến thể, khuyến mãi, tồn kho                                                             |
| `BACKEND_INTERNAL_TOKEN`              | Header `X-Internal-Token`. Bắt buộc khi `ENV=production`                                               |
| `FRONTEND_ORIGIN`                     | Origin trình duyệt được CORS cho phép. Không dùng `*`                                                  |
| `ENV`                                 | `development` hoặc `production`                                                                        |
| `GEMINI_API_KEY`                      | Sinh dataset trong `data_gen`. Graph chat không gọi Gemini                                             |
| `HOST` / `PORT`                       | Địa chỉ và port backend                                                                                |

## Bộ nhớ phiên

Graph ghi từng lượt, episode đã hoàn tất và profile facts vào PostgreSQL. Profile chỉ nằm ở Postgres; lớp profile không còn ghi vector sang Qdrant. Qdrant dùng cho RAG chính sách/sản phẩm. Cần `SUPABASE_DATABASE_URL` cho memory, và `QDRANT_URL` khi `RAG_RETRIEVER=combo`. Khi kết thúc phiên (`session_ended=true`), graph tổng hợp episode và ghi fact đã đi qua `memory.write`. Hội thoại thường, giá và tồn kho không tự thành profile. Dữ liệu SQLite cũ không được chuyển sang PostgreSQL.

## Chạy bộ kịch bản bằng một lệnh (ngày chấm)

Chuẩn bị một lần: Python 3.11, `pip install -r backend/requirements.txt`, Postgres/Supabase đã áp schema (local: `supabase start`), Qdrant (`docker compose up -d qdrant`), và `.env` tạo từ `.env.example` với API key.

```powershell
python run_eval.py --scenarios <thư_mục_kịch_bản> --config full --out trace.jsonl
python run_eval.py --scenarios <thư_mục_kịch_bản> --config baseline_no_memory --out baseline.jsonl
```

Lệnh nạp catalog BTC nếu bảng `public.products` còn trống (chỉ với database local), tạo schema eval nếu chưa có, dựng index RAG nếu `RAG_RETRIEVER=combo` mà chưa có index, tự khởi động backend ở một cổng trống, nạp `seed_history`, chạy kịch bản rồi tắt backend. Cạnh `trace.jsonl` có `.run.json` (trạng thái), `.diagnostics.jsonl` và `.backend.log`. Mặc định dùng SSE; `--no-stream` để tắt. Catalog và chính sách luôn lấy từ gói BTC trong repo, chỉ `--scenarios` đổi theo bộ test. File trace chứa SĐT và địa chỉ thật trong tham số tool và `memory_writes` (đúng quy tắc BTC), không chia sẻ ra ngoài mục đích chấm.

### Model tự host

Mặc định đường chat không cần model tự host (LLM và embedding gọi API). Model local chỉ cần cho ASR hoặc khi chọn BGE; tải về `.models/`, ngoài Git:

| Thành phần | Trọng số | Cách tải | Dung lượng đĩa |
| --- | --- | --- | --- |
| ASR (Zipformer offline + streaming) | `hynt/Zipformer-30M-RNNT-6000h` | `python scripts/setup_asr.py --with-vad` | khoảng 80 MB |
| Tách người nói (tùy chọn) | sherpa-onnx Reverb + ERes2Net | thêm `--with-diarization` | khoảng 55 MB |
| Sửa tên sản phẩm (tùy chọn) | `Qwen/Qwen3-0.6B-GGUF` Q8 | thêm `--with-qwen` | chưa đo |
| Embedding local (tùy chọn: `RAG_EMBEDDER=bge`, hoặc dự phòng khi OpenAI lỗi với `RAG_BGE_FALLBACK=1`) | `BAAI/bge-m3` | tải ở lần chạy đầu, cần `HF_TOKEN` nếu bị giới hạn | khoảng 3,3 GB |

ASR chạy trên CPU, không cần GPU. Cấu hình RAM/CPU tối thiểu **chưa được đo**; cần đo trên máy chấm dự kiến trước khi nộp.

## Chạy backend local

Trên Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
# Áp dụng migration phù hợp theo docs/database/local_and_remote.md trước khi chạy API.
python -m uvicorn src.api.main:app --app-dir backend --host 0.0.0.0 --port 8000 --reload
```

Backend chạy tại:

- Health: `http://localhost:8000/health`
- Swagger: `http://localhost:8000/docs`

Schema hiện tại dùng chuỗi `supabase/migrations/`, bao gồm migration text ID và checkpoint có RLS. Xem [hướng dẫn migration](docs/database/local_and_remote.md) để xác nhận database đích, kiểm tra lịch sử và sao lưu trước khi áp dụng. Runner `scripts/database/run_migration.py` chỉ dành cho schema app lịch sử và sẽ dừng khi phát hiện `turns`, `episodes` hoặc `profile_fact_versions`. Backend dùng package `src` trong `backend/src`; `--app-dir backend` thêm đường dẫn đó khi Uvicorn được chạy từ repo root.

### HTTP API

`/api/sessions`, `/api/customers`, `/api/products`, `/api/promotions`, `/api/policies`, `/api/transcriptions`, `/api/chat` và `/api/knowledge-gaps` cần header `X-Internal-Token` khi đã đặt `BACKEND_INTERNAL_TOKEN`. `ENV=production` mà token rỗng thì process không nhận request. `/api/eval/*` dùng token riêng `X-SC2026-Eval-Token` và tắt khi eval chưa bật. `/health` không cần token. JSON dùng snake_case. Lỗi có dạng `{"error": {"code", "message", "details"}}`. Danh sách phân trang bằng `limit` (1-100) và `cursor`, trả `{"data": [...], "next_cursor"}`. Query catalog `on` mặc định `2026-10-15` chỉ cho API đọc danh mục; lượt hội thoại dùng ngày của cuộc gọi.

| Route                                                            | Mục đích                                                            |
| ---------------------------------------------------------------- | ------------------------------------------------------------------- |
| `POST /api/sessions`                                             | Mở phiên và nhận diện khách (`channel`, `identity`), trả Call Brief |
| `GET /api/sessions`, `GET /api/sessions/stats`                   | Hộp thư phiên và bộ đếm cho workspace                               |
| `GET /api/sessions/{id}`, `GET /api/sessions/{id}/turns`         | Khôi phục phiên và transcript đã che PII                            |
| `POST /api/sessions/{id}/turns`                                  | Chạy một lượt; `Accept: text/event-stream` để nhận SSE              |
| `POST /api/sessions/{id}/end`                                    | Kết thúc phiên, ghi episodic/profile (idempotent)                   |
| `GET /api/customers`, `GET /api/customers/{id}`                  | Danh bạ và hồ sơ khách (SĐT đã che)                                 |
| `GET /api/customers/{id}/orders`, `/callbacks`, `/memory-events` | Đơn, lịch gọi lại, dòng thời gian bộ nhớ                            |
| `GET /api/products`, `GET /api/promotions`                       | Danh mục, tồn kho và KM theo ngày `on`                              |
| `GET /api/policies`, `GET /api/policies/{id}`                    | Chính sách hiện hành/hết hiệu lực (không trả tài liệu nội bộ)       |
| `POST /api/transcriptions`                                       | ASR local cho file ghi âm (multipart `file`)                        |

Ví dụ mở phiên rồi gửi một lượt:

```powershell
$session = Invoke-RestMethod `
  -Uri http://localhost:8000/api/sessions `
  -Method Post -ContentType "application/json" `
  -Body '{"channel":"hotline","identity":{"phone":"0912345678"}}'
Invoke-RestMethod `
  -Uri "http://localhost:8000/api/sessions/$($session.session_id)/turns" `
  -Method Post -ContentType "application/json" `
  -Body '{"turn_id":"demo-turn-1","message":"Mình muốn mua máy lọc không khí"}'
```

`turn_id` là idempotency key: gửi lại cùng `turn_id` và cùng nội dung sẽ phát lại lượt đã lưu. Với SSE, mỗi frame có `event: <type>` và `data: <json>` mang trường `type` (`session`, `call_brief`, `tool_call`, `token`, `memory_event`, `response`, `error`); frame cuối luôn là `{"type": "done"}`.

## Chạy frontend local

```powershell
cd frontend
npm install
npm run dev
```

Mở `http://localhost:3001`. Giao diện nằm trong `frontend/src`. Trang Đánh giá chỉ điền số đã đo từ phiên đã lưu; ô chưa có lần chạy eval giữ nhãn «Chưa đo».

Trình duyệt gọi Next.js. Route `frontend/src/app/api/[...path]/route.ts` thêm `X-Internal-Token` và chuyển tiếp SSE. Cùng một máy thì Next đọc `BACKEND_URL`, `BACKEND_INTERNAL_TOKEN` và `ASR_PUBLIC_WS_URL` từ `.env` ở root; mặc định backend là `http://127.0.0.1:8000`. Máy chỉ chạy frontend đặt hai biến đầu trong `frontend/.env.local`.

Trong Docker Compose, frontend gọi `http://backend:8000`.

Build production:

```powershell
npm run build
npm run start
```

## Chạy bằng Docker Compose

Đảm bảo đã tạo `.env` và Docker Desktop đang chạy:

```powershell
docker compose build
docker compose up -d
docker compose ps
```

Các service:

| Service  | URL                     |
| -------- | ----------------------- |
| Backend  | `http://localhost:8000` |
| Frontend | `http://localhost:3000` |

Xem log:

```powershell
docker compose logs --tail=100 backend
docker compose logs --tail=100 frontend
```

Dừng stack:

```powershell
docker compose down
```

Kiểm tra cấu hình Compose mà không resolve giá trị biến môi trường:

```powershell
docker compose config --no-interpolate
```

Không dùng `docker compose config` bình thường khi output có thể được chia sẻ, vì Compose có thể render secret từ `.env`.

## Kiểm thử

Chạy toàn bộ Python tests:

```powershell
python -m pytest -q
```

Chạy frontend build:

```powershell
npm --prefix frontend run build
```

Sau khi Compose đang chạy, chạy smoke test:

```powershell
python tests/test_docker_stack.py
```

Smoke test kiểm tra:

1. Backend `/health`.
2. Frontend page.
3. Frontend proxy mở phiên, gửi một lượt và kết thúc phiên qua `/api/sessions`.

Script chẩn đoán gọi API thật, cần credential trong `.env` và không thuộc pytest. Không chạy trong CI khi chưa có secret. `scripts/development/check_groq_models.py` chỉ kiểm tra một key Groq còn trong mẫu env; agent chat không gọi Groq.

## Dữ liệu và file local

`data/` giữ dữ liệu tham chiếu, chính sách, schema, ASR và evaluation ở các đường dẫn được code sử dụng. `generated/scenario-dataset/` giữ các scenario, transcript và artifacts đã sinh. Không đưa secret, cơ sở dữ liệu local, cache Qdrant/BM25 hoặc output chạy thử vào Git. Xem `.gitignore` để biết các mẫu bị bỏ qua.

Runner eval, schema riêng trên database Supabase đang dùng, và lệnh trace: [eval/README.md](eval/README.md).

## Telegram

Worker chạy riêng, gọi `/api/sessions` và gửi `X-Internal-Token` khi token đã đặt. Giữ `TELEGRAM_PUBLIC=false` trừ khi cố ý mở bot cho mọi tài khoản. Chi tiết: [docs/telegram.md](docs/telegram.md).

```powershell
$env:PYTHONPATH="backend"
python -m src.services.telegram_adapter --check
python -m src.services.telegram_adapter
```

## Trước khi mở ra ngoài máy local

- Đặt `ENV=production` và `BACKEND_INTERNAL_TOKEN` dài, ngẫu nhiên. Cùng giá trị trên frontend, worker Telegram và runner eval.
- `FRONTEND_ORIGIN` liệt kê origin thật. CORS không nhận `*`.
- Giữ `MCP_HTTP_ENABLED=false`. Năm route `/mcp/*` tạo đơn và ghi memory mà không kiểm token ứng dụng. Graph vẫn gọi tool trong process.
- Không publish cổng 8000. Frontend là cửa ra; backend chỉ nhận kết nối từ proxy hoặc mạng riêng. Hướng dẫn nhóm: [docs/shared-backend.md](docs/shared-backend.md).
- `TELEGRAM_PUBLIC=false` và allowlist khi dùng bot.
- Cách đọc tài liệu: [docs/README.md](docs/README.md).
