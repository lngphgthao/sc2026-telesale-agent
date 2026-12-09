> Vietnamese operator runbook from the competition (setup, evaluation, ASR, web UI). The project overview is in the [main README](../../README.md).

# SC2026: Agent hỗ trợ telesale thương mại điện tử

Hệ thống trợ lý tư vấn bán hàng qua điện thoại bằng tiếng Việt, sử dụng FastAPI/LangGraph cho backend và Next.js cho frontend. Hệ thống duy trì bộ nhớ khách hàng qua nhiều phiên tương tác và nhiều kênh, tạo bản tóm tắt cuộc gọi (Call Brief) khi khách hàng quay lại, đồng thời hỗ trợ đánh giá và cải tiến thông qua Knowledge Gap Loop.

Hệ thống được triển khai bằng Docker. **Quy trình thiết lập và đánh giá được trình bày tại mục 1–3.**

## Dữ liệu và báo cáo

Tải bộ dữ liệu audio, testset và báo cáo tại [Google Drive — Dữ liệu và báo cáo SC2026](https://drive.google.com/drive/folders/1GW-IH6duAshUC2v_Pqka_umyLHGllWZz).

## Yêu cầu môi trường

- Git và Docker (Docker Desktop hoặc Docker Engine kèm Compose v2). Không yêu cầu cài đặt riêng Python, Node.js hoặc Supabase.
- Khóa API `DEEPSEEK_API_KEY` hợp lệ với số dư khả dụng.
- Khoảng 20 GB dung lượng đĩa trống và tối thiểu 8 GB RAM được cấp cho Docker.
- Kết nối Internet trong lần chạy đầu để tải image, thư viện và mô hình BGE-M3 (khoảng 2,3 GB).

Tất cả lệnh được thực thi từ thư mục gốc của kho mã nguồn và tương thích với PowerShell, bash và zsh.

## 1. Thiết lập ban đầu

### Bước 1.1. Tạo tệp cấu hình

```sh
git clone https://github.com/sudocodewtmhcmc/sudocode-26-team-10.git
cd SC2026
cp .env.example .env
```

### Bước 1.2. Cấu hình khóa API

Cập nhật `DEEPSEEK_API_KEY=...` trong tệp `.env` và giữ nguyên các giá trị cấu hình còn lại.

### Bước 1.3. Lựa chọn CPU hoặc GPU

Theo mặc định, hệ thống sử dụng CPU. Nếu sử dụng GPU NVIDIA, hoàn tất cấu hình tại mục [Chạy trên GPU NVIDIA](#chạy-trên-gpu-nvidia) trước khi tiếp tục.

### Bước 1.4. Xây dựng image

```sh
docker compose build
```

## 2. Đánh giá theo kịch bản

Lệnh `eval` tự động khởi tạo cơ sở dữ liệu (schema và dữ liệu mẫu), khởi động Qdrant, tải mô hình, xây dựng chỉ mục RAG, khởi động backend, thực thi kịch bản và ghi lại vết thực thi (trace). Không yêu cầu khởi động hệ thống trước khi thực hiện đánh giá.

### Bước 2.1. Chạy cấu hình đầy đủ bộ nhớ

```sh
docker compose run --rm eval --scenarios reference/test_set/public_sample --config full --out runs/eval/full.jsonl --run-id eval
```

Kết quả: `runs/eval/full.jsonl`.

### Bước 2.2. Chạy cấu hình đối chứng không nạp bộ nhớ phiên trước

Cấu hình đối chứng sử dụng cùng mô hình và tham số với cấu hình đầy đủ.

```sh
docker compose run --rm eval --scenarios reference/test_set/public_sample --config baseline_no_memory --out runs/eval/baseline.jsonl --run-id eval
```

Kết quả: `runs/eval/baseline.jsonl`.

### Bước 2.3. Chấm điểm và tạo báo cáo

```sh
docker compose run --rm --no-deps --entrypoint python eval reference/eval/reference_eval.py --scenarios reference/test_set/public_sample --trace runs/eval/full.jsonl --baseline runs/eval/baseline.jsonl --out runs/eval/report.json
```

Kết quả: `runs/eval/report.json`.

Mỗi trace đi kèm các tệp `.run.json` (trạng thái thực thi), `.diagnostics.jsonl` và `.backend.log`.

### Tùy chọn thực thi

- **Sử dụng bộ kịch bản khác:** sao chép thư mục kịch bản vào `reference/` hoặc `datasets/`, sau đó cập nhật tham số `--scenarios` trong cả ba lệnh. Container không truy cập được các thư mục bên ngoài kho mã nguồn. Sử dụng dấu `/` trong đường dẫn, kể cả trên Windows.
- **Thực thi một kịch bản cụ thể:** bổ sung `--scenario SAMPLE-01`.
- **Ghi đè kết quả đã tồn tại:** bổ sung `--overwrite`.

Theo quy định của Ban Tổ chức (BTC), trace chứa số điện thoại và địa chỉ trong tham số công cụ và `memory_writes`. Các dữ liệu này chỉ được sử dụng trong phạm vi đánh giá.

## 3. Đánh giá ASR

### Bước 3.1. Chuẩn bị dữ liệu âm thanh

Tạo thư mục `reference/asr/audio/` nếu chưa tồn tại, sau đó sao chép các tệp WAV cần đánh giá vào thư mục này.

### Bước 3.2. Tải mô hình ASR

```sh
docker compose run --rm --no-deps --entrypoint python eval scripts/download_models.py
```

### Bước 3.3. Thực thi nhận dạng và đánh giá

```sh
docker compose run --rm --no-deps --entrypoint python eval -m vectoriis.modules.speech.btc_run --audio-dir reference/asr/audio --output runs/asr --reference-date 2026-10-15
```

- `--reference-date`: ngày tham chiếu do BTC công bố.
- `--output`: thư mục đầu ra, phải là thư mục mới hoặc thư mục rỗng.
- `--gt reference/asr/ground_truth.json`: tham số tùy chọn để đánh giá trực tiếp khi có dữ liệu đáp án.

### Bước 3.4. Kiểm tra kết quả

Kết quả được lưu trong thư mục `runs/asr/`:

- `hypotheses.json`: kết quả nhận dạng.
- `run_manifest.json`: thông tin lượt chạy.
- `metrics.json`: kết quả đánh giá khi sử dụng `--gt`.

Chi tiết về quy trình thực thi được trình bày trong [hướng dẫn ASR](asr-run.md).

## Chạy trên GPU NVIDIA

Theo mặc định, BGE-M3 sử dụng CPU; độ trễ tìm kiếm trong lượt đầu có thể cao hơn đáng kể. Thực hiện các bước sau nếu sử dụng GPU NVIDIA.

### Bước 1. Kiểm tra môi trường GPU

Môi trường cần tối thiểu 4 GB VRAM và Docker phải được cấu hình truy cập GPU thông qua WSL2 trên Docker Desktop hoặc NVIDIA Container Toolkit trên Linux.

### Bước 2. Cập nhật cấu hình Compose

Bổ sung **một** dòng tương ứng với hệ điều hành vào `.env`:

```sh
COMPOSE_FILE=compose.yaml;compose.gpu.yaml    # Windows
COMPOSE_FILE=compose.yaml:compose.gpu.yaml    # Linux
```

### Bước 3. Xây dựng image và kiểm tra GPU

Thực thi `docker compose build` theo bước 1.4. Image hỗ trợ GPU có dung lượng lớn hơn vài GB.

Kiểm tra khả năng truy cập GPU bằng lệnh sau; kết quả mong đợi là `True`:

```sh
docker compose run --rm --no-deps --entrypoint python eval -c "import torch; print(torch.cuda.is_available())"
```

## Trải nghiệm giao diện web (tùy chọn)

### Bước 1. Tạo tài khoản đăng nhập

Tạo tài khoản đăng nhập với mật khẩu có tối thiểu 10 ký tự:

| Địa chỉ                           | Nội dung            |
| --------------------------------- | ------------------- |
| `http://localhost:3000`           | Web                 |
| `http://localhost:8000/docs`      | Swagger của backend |
| `http://localhost:6333/dashboard` | Qdrant              |

### Bước 2. Cấu hình tài khoản

Lệnh ở bước 1 trả về một chuỗi có định dạng `admin|admin||...`. Gán chuỗi này cho biến `STAFF_ACCOUNTS` trong `.env`.

Nếu chạy frontend trực tiếp bằng npm, có thể tạo và lưu tài khoản vào `.env` ở gốc repo bằng một lệnh (nhập mật khẩu khi được hỏi):

```sh
npm --prefix apps/web run staff:setup -- admin
```

Thêm `--generate` để tạo mật khẩu ngẫu nhiên và hiển thị một lần trong terminal. Lệnh chỉ lưu hash có salt, giữ nguyên cấu hình khác và không ghi đè tài khoản đã tồn tại. Frontend đọc `STAFF_ACCOUNTS` ở phía server; khởi động lại `npm --prefix apps/web run dev` sau khi setup.

### Bước 3. Khởi động hệ thống

```sh
docker compose up -d
```

### Bước 4. Truy cập giao diện

| Địa chỉ                           | Nội dung                              |
| --------------------------------- | ------------------------------------- |
| `http://localhost:3000`           | Giao diện web                         |
| `http://localhost:8000/docs`      | Tài liệu API của backend (Swagger UI) |
| `http://localhost:6333/dashboard` | Giao diện quản trị Qdrant             |

### Bước 5. Kiểm tra bộ nhớ qua nhiều phiên

1. Truy cập giao diện web, chọn kênh tương tác và nhập số điện thoại của khách hàng mới. Trợ lý tư vấn dựa trên giá bán và chương trình khuyến mãi do công cụ cung cấp. Kết thúc phiên để lưu bộ nhớ.
2. Khởi tạo phiên mới với cùng số điện thoại. Hệ thống hiển thị Call Brief và sử dụng thông tin đã lưu để hạn chế yêu cầu khách hàng cung cấp lại dữ liệu.
3. Khởi tạo phiên thứ ba để yêu cầu đổi kích cỡ hoặc tra cứu đơn hàng. Lịch sử bộ nhớ được hiển thị tại khu vực hồ sơ khách hàng.

Bộ dữ liệu của BTC sử dụng ngày tham chiếu `2026-10-15` làm thời điểm hiện tại.

## Vận hành và xử lý sự cố

| Tác vụ                                                                     | Lệnh                                     |
| -------------------------------------------------------------------------- | ---------------------------------------- |
| Theo dõi tiến độ tải mô hình và xây dựng chỉ mục                           | `docker compose logs -f init`            |
| Xem nhật ký backend                                                        | `docker compose logs --tail=100 backend` |
| Dừng hệ thống và giữ nguyên dữ liệu                                        | `docker compose down`                    |
| Khởi tạo lại môi trường (xóa cơ sở dữ liệu, chỉ mục và bộ nhớ đệm mô hình) | `docker compose down -v`                 |
| Xây dựng lại image sau khi cập nhật mã nguồn                               | `docker compose build`                   |

| Hiện tượng                                                               | Hướng xử lý                                                                            |
| ------------------------------------------------------------------------ | -------------------------------------------------------------------------------------- |
| `port is already allocated`                                              | Dừng ứng dụng đang sử dụng cổng 3000, 8000 hoặc 6333                                   |
| `env file .env not found`                                                | Thực hiện thiết lập tại mục 1                                                          |
| Trợ lý trả lời thiếu thông tin cụ thể; nhật ký ghi nhận lỗi 401 hoặc 402 | Kiểm tra tính hợp lệ và số dư của khóa API DeepSeek                                    |
| Độ trễ cao hoặc container dừng trong quá trình thực thi                  | Tăng RAM được cấp cho Docker hoặc sử dụng GPU                                          |
| Không đăng nhập được giao diện web                                       | Kiểm tra biến `STAFF_ACCOUNTS` và thực thi lại `docker compose up -d` sau khi cập nhật |

Không chia sẻ kết quả của `docker compose config`, vì nội dung có thể bao gồm khóa API trong `.env`.

## Cấu trúc dự án

| Thành phần                                            | Công nghệ                                          |
| ----------------------------------------------------- | -------------------------------------------------- |
| LLM (planner, intake, review, tóm tắt)                | DeepSeek `deepseek-flash` (API)                    |
| Embedding RAG                                         | `BAAI/bge-m3`, thực thi cục bộ                     |
| Vector DB                                             | Qdrant 1.19                                        |
| Bộ nhớ khách hàng, CRM, danh mục sản phẩm, checkpoint | PostgreSQL 17 + PostgREST                          |
| ASR                                                   | `hynt/Zipformer-30M-RNNT-6000h` (sherpa-onnx), CPU |

Cấu hình Compose bao gồm các dịch vụ `db` và `migrate` (cơ sở dữ liệu, thực thi `supabase/migrations` và `seed.sql`), `rest` và `supabase-api` (API tương thích Supabase, chỉ truy cập trong mạng nội bộ), `qdrant`, `init` (tải mô hình, xây dựng chỉ mục và kết thúc), `backend` và `frontend`. Hai dịch vụ `eval` và `staff` chỉ được thực thi khi có lệnh gọi tương ứng. Các thiết lập không chứa thông tin bí mật được quản lý trong [config.env](../../config.env).

## Tài liệu

- [Kiến trúc hệ thống](../architecture/overview.md), [luồng thực thi harness/graph](../architecture/graph-flow.md)
- [Đánh giá và Knowledge Gap Loop](../../tools/evaluation/README.md), [sinh dữ liệu](../../tools/data-generation/README.md)
- [Kiểm thử và CI](testing.md), [báo cáo đánh giá](../reports/eval-report.md)
- [Môi trường phát triển, cấu trúc thư mục, HTTP API và Telegram](local-setup.md)
- Tài liệu bàn giao ASR, [báo cáo ASR](../reports/asr-report.md)
