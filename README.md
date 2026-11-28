# SC2026: Agent hỗ trợ telesale thương mại điện tử

Dự án cuối kỳ SUDO CODE 2026: xây dựng harness agent cho call center bán hàng online, giữ ngữ cảnh khách qua nhiều phiên và nhiều kênh, và tự đo được chất lượng của mình.

**Người chấm:** xem [Hướng dẫn chạy cho BTC](#hướng-dẫn-chạy-cho-btc).

## Giới thiệu

### Bài toán

Khách mua hàng giá trị trung bình và cao thường cần nhiều lần liên hệ mới quyết định, qua hotline, Zalo hoặc Facebook. Hệ thống call center không lưu ngữ cảnh khiến nhân viên hỏi lại từ đầu và báo giá không nhất quán giữa các kênh.

### Hệ thống làm gì

- **Nhớ khách xuyên phiên và xuyên kênh:** nhận diện theo SĐT, Zalo ID, Facebook ID; ghi và cập nhật thông tin khi khách đổi ý.
- **Call Brief:** khi khách quay lại, tóm tắt lần trước để agent chào tiếp nối, không hỏi lại điều đã biết.
- **Trả lời có căn cứ:** giá, khuyến mãi, tồn kho và đơn hàng lấy từ tool; chính sách lấy từ tìm kiếm tài liệu (RAG).
- **Guardrail:** kiểm tra đầu vào, chặn hành động không được phép, rà câu trả lời trước khi gửi khách, che dữ liệu cá nhân.
- **Xử lý ghi âm tiếng Việt:** ASR chạy tại máy, tách người nói, chuẩn hóa số tiền và SĐT.
- **Tự đánh giá và cải tiến:** chạy bộ kịch bản ở hai cấu hình (có và không có bộ nhớ); Knowledge Gap Loop ghi lại câu chưa trả lời được để bổ sung tài liệu.

### Luồng xử lý một lượt

```text
Khách (web, hotline, chat)
  → Next.js (giao diện và proxy)
  → FastAPI
  → Agent LangGraph: nhận diện khách → Call Brief → lập kế hoạch → gọi tool → kiểm tra câu trả lời → ghi nhớ
  → PostgreSQL (khách, bộ nhớ, catalog, đơn) và Qdrant (chính sách, sản phẩm)
```

### Công nghệ và model

| Thành phần                            | Công nghệ                                     | Chạy ở đâu             |
| ------------------------------------- | --------------------------------------------- | ---------------------- |
| LLM (lập kế hoạch, kiểm tra, tóm tắt) | DeepSeek `deepseek-flash`                     | API, cần key           |
| Embedding                             | `BAAI/bge-m3`                                 | Tại máy (CPU hoặc GPU) |
| ASR                                   | `hynt/Zipformer-30M-RNNT-6000h` (sherpa-onnx) | Tại máy (CPU)          |
| Vector DB                             | Qdrant 1.19                                   | Docker                 |
| Cơ sở dữ liệu                         | PostgreSQL 17 + PostgREST                     | Docker                 |
| Backend, frontend                     | FastAPI, LangGraph, Next.js                   | Docker                 |

Không dùng TTS khi chạy hệ thống.

## Hướng dẫn chạy cho BTC

Mọi lệnh chạy từ thư mục gốc của repo, dùng được trên PowerShell, bash và zsh.

### Bước 0. Chuẩn bị máy

- Git và Docker (Docker Desktop, hoặc Docker Engine kèm Compose v2). **Không cần** cài Python, Node.js hay Supabase.
- Một `DEEPSEEK_API_KEY` còn số dư.
- Mạng Internet ở lần chạy đầu.
- Cổng 3000, 8000 và 6333 còn trống.

| Phần cứng          | Tối thiểu (CPU)               | Khuyến nghị (GPU)    |
| ------------------ | ----------------------------- | -------------------- |
| CPU                | 6 nhân / 12 luồng             | 6 nhân trở lên       |
| RAM cấp cho Docker | 3,5 GB (chạy được nhưng chậm) | 8 GB                 |
| GPU                | Không cần                     | NVIDIA, từ 4 GB VRAM |
| Đĩa trống          | 15 GB                         | 30 GB                |

**Khi chấm hãy cấp tối thiểu 8 GB RAM cho Docker hoặc dùng GPU.** Xem [RAM và độ trễ](#ram-cấp-cho-docker-ảnh-hưởng-đến-độ-trễ).

### Bước 1. Lấy mã nguồn và điền key

```sh
git clone https://github.com/sudocodewtmhcmc/sudocode-26-team-10.git
cd SC2026
cp .env.example .env
```

Mở `.env`, điền `DEEPSEEK_API_KEY=...`. Các dòng khác để nguyên.

`.env.example` ghi provider và model của từng thành phần. Muốn đổi endpoint hoặc model LLM thì đặt biến cùng tên (`DEEPSEEK_BASE_URL`, `DEEPSEEK_MODEL`) trong `.env`.

### Bước 2. Bật GPU (bỏ qua nếu máy không có GPU NVIDIA)

Cần Docker nhận được GPU: Docker Desktop dùng WSL2, hoặc NVIDIA Container Toolkit trên Linux. Thêm **một** trong hai dòng sau vào `.env`.

Windows:

```sh
COMPOSE_FILE=compose.yaml;compose.gpu.yaml
```

Linux:

```sh
COMPOSE_FILE=compose.yaml:compose.gpu.yaml
```

### Bước 3. Build

```sh
docker compose build
```

Image backend khoảng 3,6 GB (CPU) hoặc 13 GB (GPU). Nếu bật GPU, kiểm tra bằng lệnh sau, phải in `True`:

```sh
docker compose run --rm --no-deps --entrypoint python eval -c "import torch; print(torch.cuda.is_available())"
```

### Bước 4. Chạy bộ kịch bản

**Một lệnh** cài đặt, nạp catalog, chạy bộ kịch bản và xuất `trace.jsonl`:

```sh
docker compose run --rm eval --scenarios reference/test_set/public_sample --config full --out runs/trace.jsonl
```

Đây là bản Docker của `python run_eval.py --scenarios <dir> --config full|baseline_no_memory --out trace.jsonl`: phần sau chữ `eval` là tham số của `run_eval.py`. Không cần bật hệ thống trước. Lệnh tự làm theo thứ tự:

1. Build image nếu chưa có.
2. Tạo PostgreSQL, áp schema, **nạp catalog** và dữ liệu mẫu (`supabase/migrations`, `supabase/seed.sql`).
3. Bật Qdrant, **tải trọng số model**, dựng index RAG.
4. Mở backend, chạy kịch bản, ghi trace vào `runs/trace.jsonl`.

Lần đầu mất khá lâu vì phải tải model. Các lần sau, bước nào xong rồi thì bỏ qua.

### Bước 5. Chấm điểm hai cấu hình

```sh
docker compose run --rm eval --scenarios reference/test_set/public_sample --config full --out runs/eval/full.jsonl --run-id eval

docker compose run --rm eval --scenarios reference/test_set/public_sample --config baseline_no_memory --out runs/eval/baseline.jsonl --run-id eval

docker compose run --rm --no-deps --entrypoint python eval reference/eval/reference_eval.py --scenarios reference/test_set/public_sample --trace runs/eval/full.jsonl --baseline runs/eval/baseline.jsonl --out runs/eval/report.json
```

| Lệnh | Kết quả trong `runs/eval/`                                                  |
| ---- | --------------------------------------------------------------------------- |
| 1    | `full.jsonl`: trace có bộ nhớ                                               |
| 2    | `baseline.jsonl`: trace không nạp bộ nhớ phiên trước, cùng model và tham số |
| 3    | In bảng chỉ số và ghi `report.json`                                         |

Cạnh mỗi trace có `.run.json` (trạng thái), `.diagnostics.jsonl` và `.backend.log`.

**Chạy bộ kịch bản của BTC:** chép vào `datasets/btc_hidden/`, rồi thay `reference/test_set/public_sample` bằng `datasets/btc_hidden` trong **cả ba lệnh**. Muốn để bộ kịch bản ngoài repo thì gắn thư mục bằng `-v`, đặt **trước** chữ `eval`, và dùng cùng `-v` cho cả ba lệnh:

```sh
docker compose run --rm -v "/duong/dan/bo_an:/app/btc" eval --scenarios btc --config full --out runs/eval/full.jsonl --run-id eval
```

Trên Windows ghi dạng `-v "D:/btc/bo_an:/app/btc"`.

| Tùy chọn               | Tác dụng                                                                       |
| ---------------------- | ------------------------------------------------------------------------------ |
| `--scenario SAMPLE-01` | Chỉ chạy một kịch bản (khi chấm, các kịch bản không chạy bị tính là không đạt) |
| `--overwrite`          | Ghi đè file kết quả đã có                                                      |

Kết quả luôn nằm trong `runs/` trên máy host; `--out trace.jsonl` được ghi thành `runs/trace.jsonl`. Đường dẫn dùng dấu `/`, kể cả trên Windows.

Trace chứa SĐT và địa chỉ trong tham số tool và `memory_writes`, đúng quy tắc của BTC. Không chia sẻ ra ngoài mục đích chấm.

### Bước 6. Chạy ASR

Đặt các file WAV vào `reference/asr/audio/` (tự tạo thư mục), rồi chạy:

```sh
docker compose run --rm --no-deps --entrypoint python eval scripts/download_models.py

docker compose run --rm --no-deps --entrypoint python eval -m vectoriis.modules.speech.btc_run --audio-dir reference/asr/audio --output runs/asr --reference-date 2026-10-15
```

- `--reference-date` là ngày BTC công bố.
- `--output` phải là thư mục mới hoặc rỗng.
- Kết quả: `runs/asr/hypotheses.json` và `run_manifest.json`.
- Có đáp án thì thêm `--gt <file đáp án>` để chấm luôn, kết quả ở `metrics.json`. Tên file WAV phải trùng `id` trong đáp án (ví dụ `D01.wav`).
- Chấm ASR chung với kịch bản: chép đáp án vào `runs/asr/ground_truth.json`, rồi thêm `--asr runs/asr` vào lệnh 3 ở bước 5.

Chi tiết hành vi runner: [docs/ASR_RUN.md](docs/ASR_RUN.md).

## Dùng thử trên web (không bắt buộc)

1. Tạo tài khoản đăng nhập (mật khẩu từ 10 ký tự):
   ```sh
    docker compose run --rm staff admin
   ```
2. Lệnh in ra một dòng dạng `admin|admin||...`. Thêm vào `.env` thành `STAFF_ACCOUNTS=<dòng đó>`.
3. Bật hệ thống:
   ```sh
    docker compose up -d
   ```

| Địa chỉ                           | Nội dung            |
| --------------------------------- | ------------------- |
| `http://localhost:3000`           | Web                 |
| `http://localhost:8000/docs`      | Swagger của backend |
| `http://localhost:6333/dashboard` | Qdrant              |

Kịch bản thử:

1. Mở web, chọn kênh, nhập SĐT của khách mới. Agent tư vấn bằng giá và khuyến mãi lấy từ tool. Kết thúc phiên để lưu bộ nhớ.
2. Mở phiên mới cùng SĐT: Call Brief hiện ngay, agent không hỏi lại thông tin đã có.
3. Mở phiên thứ ba để đổi size hoặc hỏi đơn. Timeline bộ nhớ hiện ở cột hồ sơ khách.

Dữ liệu BTC lấy "hôm nay" là `2026-10-15`.

## Trọng số model tự host

Không cần tải tay: bước 4 tự tải. LLM dùng API DeepSeek nên không có trọng số.

| Model                                            | Dùng cho                  | Nguồn                                    | Dung lượng    | Lưu ở                      |
| ------------------------------------------------ | ------------------------- | ---------------------------------------- | ------------- | -------------------------- |
| `BAAI/bge-m3`                                    | Embedding RAG             | Hugging Face                             | khoảng 2,3 GB | volume `huggingface_cache` |
| `hynt/Zipformer-30M-RNNT-6000h` và bản streaming | ASR                       | Hugging Face                             | khoảng 80 MB  | `.models/`                 |
| Silero VAD, Reverb, ERes2Net                     | Tách đoạn, tách người nói | GitHub releases của `k2-fsa/sherpa-onnx` | khoảng 50 MB  | `.models/`                 |

Muốn tải trước (ví dụ trước khi ngắt mạng): `docker compose run --rm init`. Bị Hugging Face giới hạn tải thì thêm `HF_TOKEN` vào `.env`. Phiên bản và SHA256 của model ASR: [model_assets.json](apps/api/src/vectoriis/modules/speech/model_assets.json).

## RAM cấp cho Docker ảnh hưởng đến độ trễ

Embedding BGE-M3, Qdrant, PostgreSQL và backend cùng dùng chung phần RAM cấp cho Docker. Thiếu RAM thì các bước tìm kiếm và gọi tool có thể chậm đi nhiều, lượt hội thoại có thể chạm giới hạn thời gian (60 giây), hoặc container bị tắt giữa chừng (kể cả khi dùng GPU). Số đo độ trễ vì vậy phụ thuộc cấu hình máy:

- Cấp cho Docker từ 8 GB RAM trước khi đo. Docker Desktop dùng Hyper-V hoặc macOS: **Settings → Resources**. Windows dùng WSL2: đặt `memory=8GB` dưới mục `[wsl2]` trong `%UserProfile%\.wslconfig`, chạy `wsl --shutdown` rồi mở lại Docker Desktop.
- Kiểm tra mức đã cấp: `docker info --format "{{.MemTotal}}"` (đơn vị byte).
- Khi đo, tắt các chương trình nặng khác và không chạy hai bài đánh giá cùng lúc.
- `full` và `baseline_no_memory` phải đo trên cùng máy, cùng cấu hình.

## Lệnh thường dùng và sự cố

| Muốn                                              | Lệnh                                     |
| ------------------------------------------------- | ---------------------------------------- |
| Xem tiến độ tải model và dựng index               | `docker compose logs -f init`            |
| Xem log backend                                   | `docker compose logs --tail=100 backend` |
| Tắt, giữ dữ liệu                                  | `docker compose down`                    |
| Làm lại từ đầu (xóa database, index, cache model) | `docker compose down -v`                 |
| Cập nhật sau khi đổi code                         | `docker compose build`                   |

| Triệu chứng                                             | Cách xử lý                                                                       |
| ------------------------------------------------------- | -------------------------------------------------------------------------------- |
| `port is already allocated`                             | Tắt chương trình đang giữ cổng 3000, 8000 hoặc 6333                              |
| `env file .env not found`                               | Làm bước 1                                                                       |
| Agent chỉ trả câu chung chung, log báo lỗi 401 hoặc 402 | Key DeepSeek sai hoặc hết số dư                                                  |
| Rất chậm hoặc container bị tắt giữa chừng               | Tăng RAM cho Docker, hoặc dùng GPU                                               |
| Không đăng nhập được web                                | Chưa đặt `STAFF_ACCOUNTS`, hoặc chưa chạy lại `docker compose up -d` sau khi đặt |

Không chia sẻ output của `docker compose config`: lệnh này in cả key trong `.env`.

## Cấu trúc dự án

| Thư mục                                       | Nội dung                               |
| --------------------------------------------- | -------------------------------------- |
| `apps/api/`                                   | Backend: agent, bộ nhớ, tool, RAG, ASR |
| `apps/web/`                                   | Giao diện Next.js                      |
| `tools/evaluation/`                           | Chạy kịch bản và chấm điểm             |
| `tools/data-generation/`                      | Sinh dataset hội thoại                 |
| `reference/`                                  | Gói dữ liệu BTC                        |
| `datasets/`                                   | Dataset và bộ test của nhóm            |
| `supabase/`                                   | Schema, migration, dữ liệu mẫu         |
| `compose.yaml`, `compose.gpu.yaml`, `docker/` | Chạy bằng Docker                       |
| `config.env`                                  | Cấu hình không bí mật                  |

Compose gồm: `db` và `migrate` (database), `rest` và `supabase-api` (API kiểu Supabase, chỉ trong mạng nội bộ), `qdrant`, `init` (tải model, dựng index rồi thoát), `backend`, `frontend`; `eval` và `staff` chỉ chạy khi gọi.

## Tài liệu

- [Kiến trúc](docs/architecture/overview.md), [luồng harness/graph](docs/architecture/graph-flow.md)
- [Đánh giá và Knowledge Gap Loop](tools/evaluation/README.md), [sinh dataset](tools/data-generation/README.md)
- [Bảng nghiệm thu theo đề](docs/acceptance/checklist.md), [kiểm thử và CI](docs/development/testing.md)
- [Chạy khi phát triển, HTTP API, Telegram](docs/development/local-setup.md)
- [Bàn giao ASR](FINAL_SUMMARY.md), [báo cáo ASR](docs/ASR_REPORT.md)
