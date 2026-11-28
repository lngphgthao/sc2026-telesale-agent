# SC2026

Agent hỗ trợ telesale tiếng Việt: backend FastAPI/LangGraph, frontend Next.js. Hệ thống nhớ khách qua nhiều phiên và nhiều kênh, dựng Call Brief khi khách quay lại, tự đánh giá và cải tiến qua Knowledge Gap Loop.

Toàn bộ chạy bằng Docker. **Người chấm làm theo mục 1 đến 3 là đủ.**

## Cần có

- Git và Docker (Docker Desktop, hoặc Docker Engine kèm Compose v2). Không cần cài Python, Node.js hay Supabase.
- Một `DEEPSEEK_API_KEY` còn số dư.
- Khoảng 20 GB đĩa trống, tối thiểu 8 GB RAM cho Docker.
- Mạng Internet ở lần chạy đầu (tải image, thư viện, model BGE-M3 khoảng 2,3 GB).

Mọi lệnh chạy từ thư mục gốc của repo, dùng được trên PowerShell, bash và zsh.

## 1. Chuẩn bị (một lần)

```sh
cp .env.example .env
```

Mở `.env`, điền `DEEPSEEK_API_KEY=...`. Các dòng khác để nguyên.

Máy có GPU NVIDIA thì xem [Chạy trên GPU](#chạy-trên-gpu-nvidia) **trước** khi build. Sau đó:

```sh
docker compose build
```

## 2. Chấm kịch bản

Không cần bật hệ thống trước: lệnh `eval` tự tạo database (schema và dữ liệu mẫu), bật Qdrant, tải model, dựng index RAG, mở backend, chạy kịch bản rồi ghi trace.

```sh
docker compose run --rm eval --scenarios reference/test_set/public_sample --config full --out runs/eval/full.jsonl --run-id eval

docker compose run --rm eval --scenarios reference/test_set/public_sample --config baseline_no_memory --out runs/eval/baseline.jsonl --run-id eval

docker compose run --rm --no-deps --entrypoint python eval reference/eval/reference_eval.py --scenarios reference/test_set/public_sample --trace runs/eval/full.jsonl --baseline runs/eval/baseline.jsonl --out runs/eval/report.json
```

| Lệnh | Kết quả trong `runs/eval/` |
| --- | --- |
| 1 | `full.jsonl`: trace đầy đủ bộ nhớ |
| 2 | `baseline.jsonl`: trace không nạp bộ nhớ phiên trước, cùng model và tham số |
| 3 | `report.json`: điểm |

Cạnh mỗi trace có `.run.json` (trạng thái), `.diagnostics.jsonl` và `.backend.log`.

- **Bộ kịch bản khác:** chép thư mục vào trong `reference/` hoặc `datasets/`, rồi đổi `--scenarios` (cả lệnh 3). Container không đọc được thư mục ngoài repo. Đường dẫn dùng dấu `/`, kể cả trên Windows.
- **Chạy một kịch bản:** thêm `--scenario SAMPLE-01`.
- **Chạy lại vào file đã có:** thêm `--overwrite`.

Trace chứa SĐT và địa chỉ trong tham số tool và `memory_writes`, đúng quy tắc của BTC. Không chia sẻ ra ngoài mục đích chấm.

## 3. Chấm ASR

Đặt các file WAV vào `reference/asr/audio/` (tự tạo thư mục), rồi chạy:

```sh
docker compose run --rm --no-deps --entrypoint python eval scripts/download_models.py

docker compose run --rm --no-deps --entrypoint python eval -m vectoriis.modules.speech.btc_run --audio-dir reference/asr/audio --output runs/asr --reference-date 2026-10-15
```

- `--reference-date` là ngày BTC công bố.
- `--output` phải là thư mục mới hoặc rỗng.
- Có đáp án thì thêm `--gt reference/asr/ground_truth.json` để chấm luôn.
- Kết quả: `runs/asr/hypotheses.json`, `run_manifest.json`, và `metrics.json` nếu có `--gt`.

Chi tiết hành vi runner: [docs/ASR_RUN.md](docs/ASR_RUN.md).

## Chạy trên GPU NVIDIA

Mặc định BGE-M3 chạy trên CPU, lượt đầu có tìm kiếm chậm hơn nhiều. Máy có GPU NVIDIA (từ 4 GB VRAM) và Docker nhận được GPU (Docker Desktop dùng WSL2, hoặc NVIDIA Container Toolkit trên Linux) thì thêm **một** dòng vào `.env`:

```sh
COMPOSE_FILE=compose.yaml;compose.gpu.yaml    # Windows
COMPOSE_FILE=compose.yaml:compose.gpu.yaml    # Linux
```

Chạy lại `docker compose build`. Image GPU lớn hơn vài GB. Kiểm tra, phải in `True`:

```sh
docker compose run --rm --no-deps --entrypoint python eval -c "import torch; print(torch.cuda.is_available())"
```

## Dùng thử trên web (không bắt buộc)

Tạo tài khoản đăng nhập (mật khẩu từ 10 ký tự):

```sh
docker compose run --rm staff admin
```

Lệnh in ra một dòng dạng `admin|admin||...`. Thêm vào `.env` thành `STAFF_ACCOUNTS=<dòng đó>`, rồi:

```sh
docker compose up -d
```

| Địa chỉ | Nội dung |
| --- | --- |
| `http://localhost:3000` | Web |
| `http://localhost:8000/docs` | Swagger của backend |
| `http://localhost:6333/dashboard` | Qdrant |

1. Mở web, chọn kênh, nhập SĐT của khách mới. Agent tư vấn bằng giá và khuyến mãi lấy từ tool. Kết thúc phiên để lưu bộ nhớ.
2. Mở phiên mới cùng SĐT: Call Brief hiện ngay, agent không hỏi lại thông tin đã có.
3. Mở phiên thứ ba để đổi size hoặc hỏi đơn. Timeline bộ nhớ hiện ở cột hồ sơ khách.

Dữ liệu BTC lấy "hôm nay" là `2026-10-15`.

## Lệnh thường dùng và sự cố

| Muốn | Lệnh |
| --- | --- |
| Xem tiến độ tải model và dựng index | `docker compose logs -f init` |
| Xem log backend | `docker compose logs --tail=100 backend` |
| Tắt, giữ dữ liệu | `docker compose down` |
| Làm lại từ đầu (xóa database, index, cache model) | `docker compose down -v` |
| Cập nhật sau khi đổi code | `docker compose build` |

| Triệu chứng | Cách xử lý |
| --- | --- |
| `port is already allocated` | Tắt chương trình đang giữ cổng 3000, 8000 hoặc 6333 |
| `env file .env not found` | Làm bước 1 |
| Agent chỉ trả câu chung chung, log báo lỗi 401 hoặc 402 | Key DeepSeek sai hoặc hết số dư |
| Rất chậm hoặc container bị tắt giữa chừng | Tăng RAM cho Docker, hoặc dùng GPU |
| Không đăng nhập được web | Chưa đặt `STAFF_ACCOUNTS`, hoặc chưa chạy lại `docker compose up -d` sau khi đặt |

Không chia sẻ output của `docker compose config`: lệnh này in cả key trong `.env`.

## Kiến trúc

| Thành phần | Công nghệ |
| --- | --- |
| LLM (planner, intake, review, tóm tắt) | DeepSeek `deepseek-flash` (API) |
| Embedding RAG | `BAAI/bge-m3`, chạy tại máy |
| Vector DB | Qdrant 1.19 |
| Bộ nhớ khách, CRM, catalog, checkpoint | PostgreSQL 17 + PostgREST |
| ASR | `hynt/Zipformer-30M-RNNT-6000h` (sherpa-onnx), CPU |

Compose gồm: `db` và `migrate` (database, áp `supabase/migrations` và `seed.sql`), `rest` và `supabase-api` (API kiểu Supabase, chỉ trong mạng nội bộ), `qdrant`, `init` (tải model, dựng index rồi thoát), `backend`, `frontend`; `eval` và `staff` chỉ chạy khi gọi. Cấu hình không bí mật nằm trong [config.env](config.env).

## Tài liệu

- [Kiến trúc](docs/architecture/overview.md), [luồng harness/graph](docs/architecture/graph-flow.md)
- [Đánh giá và Knowledge Gap Loop](tools/evaluation/README.md), [sinh dataset](tools/data-generation/README.md)
- [Bảng nghiệm thu theo đề](docs/acceptance/checklist.md), [kiểm thử và CI](docs/development/testing.md)
- [Chạy khi phát triển, cấu trúc thư mục, HTTP API, Telegram](docs/development/local-setup.md)
- [Bàn giao ASR](FINAL_SUMMARY.md), [báo cáo ASR](docs/ASR_REPORT.md)
