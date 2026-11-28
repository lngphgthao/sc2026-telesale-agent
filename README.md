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

### Chạy cho BTC

Cần Python 3.10+ và `ffmpeg`/`ffprobe` trong PATH. Tạo môi trường từ gốc repo:

```sh
python -m venv .venv
```

Windows PowerShell: `.\.venv\Scripts\Activate.ps1`. Linux/macOS: `source .venv/bin/activate`.
Sau khi kích hoạt:

```sh
python -m pip install -r requirements.txt
python scripts/download_models.py
python -m src.asr.btc_run --audio-dir asr/audio --output out/ --reference-date 2026-10-15
```

`requirements.txt` ở gốc chỉ cài môi trường ASR và editable package, không thay cách
cài backend đầy đủ trong `backend/requirements.txt`. Không cần đặt `PYTHONPATH`.
Lệnh tải model dùng thư viện chuẩn Python, tải vào `.models/`: Hynt offline revision
`ad6f873b5f5b6ed083821253a88d81afed2505c4`, Silero, Reverb, ERes2Net; tổng
79.814.246 byte (76,12 MiB), 7 file. Nguồn và SHA256 trong
`backend/src/asr/model_assets.json`. File đúng hash được bỏ qua; tải sai hash bị từ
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
`BTC-cap-nhat-11-2026/catalog/products.json` (40 sản phẩm), ghi hash vào manifest,
không gọi Supabase. CLI tổng quát `python -m src.asr` vẫn giữ các tùy chọn cũ.
Không thay micro, model streaming hoặc đệm cuối.

`--gt asr/ground_truth.json` là tùy chọn để chấm sau inference. Cú pháp đầy đủ
(phần trong ngoặc vuông là tùy chọn, không gõ dấu ngoặc):

```text
python -m src.asr.btc_run --audio-dir asr/audio --output out/ --reference-date 2026-10-15 [--gt asr/ground_truth.json]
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
Runner eval, schema database và trace: [eval/README.md](eval/README.md).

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
