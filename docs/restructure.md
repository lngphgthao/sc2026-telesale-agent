# Lộ trình restructure để bàn giao

Thực hiện từng đợt, giữ nguyên hành vi nghiệp vụ và kiểm tra trước khi chuyển đợt. Các đợt cấu trúc có thể chạy offline; kiểm thử tích hợp với LLM cần key và dịch vụ tương ứng.

## Đợt 1: thư mục tham chiếu

- Đổi `BTC-cap-nhat-11-2026/` thành `reference/` trực tiếp, không có tầng `sc2026/`.
- Cập nhật đường dẫn trong runtime, evaluator, importer, test, Dockerfile, cấu hình và tài liệu.
- Giữ nguyên dữ liệu, schema và nội dung policy. Hai script trong gói tham chiếu chỉ đổi đường dẫn.
- Giữ đường dẫn máy cũ trong `experiments/asr_K_20261127/SPEC.json` để bảo toàn thông tin của lần thử nghiệm lịch sử; script trong bundle đã dùng đường dẫn mới.
- Không cần nạp lại database hay dựng lại embedding chỉ vì đổi tên thư mục. Container backend cần build lại để nhận đường dẫn và mã nguồn mới.

Kiểm chứng đợt 1 ngày 2026-11-28:

- `python -m pytest -q --tb=short`: **240 passed**; một cảnh báo về payload index của Qdrant in-memory trong test.
- `npm test` tại `apps/web/`: **29 passed**.
- `python -X utf8 scripts/database/import_reference_data.py --dry-run`: đọc được catalog/policy, không lỗi ràng buộc, không ghi database.
- `docker compose config --quiet`: hợp lệ; tất cả nguồn `COPY` trong Dockerfile backend tồn tại.
- `git diff --check`: qua. Đối chiếu hash 48 file tham chiếu xác nhận chỉ hai script đổi nội dung đường dẫn.

Chưa build lại image hoặc chạy smoke hội thoại trong đợt này. Frontend chỉ thay đường dẫn test và nội dung chú thích; chưa chạy lại production build.

## Đợt 2: ứng dụng trong apps

- Chuyển backend sang `apps/api/`, frontend sang `apps/web/`, gồm cả env local và dữ liệu RAG hiện có.
- Cập nhật Compose, CI, pytest, script, evaluator và tài liệu sử dụng các ứng dụng.
- Sửa các phép tìm gốc repo để model, reference, config và env vẫn nằm ở root. Next.js đọc env root cách thư mục ứng dụng hai cấp; env riêng của web ở `apps/web/.env.local`.
- Giữ tên service Docker `backend`, `frontend`, `qdrant`, cổng, volume có tên và URL nội bộ. Mỗi ứng dụng có Dockerfile riêng; `compose.yaml` ở root điều phối chung.
- Bind mount RAG chuyển sang `apps/api/data:/app/data`; không nạp lại database hay dựng lại embedding.
- Các experiment đã đóng băng giữ nguyên script/spec và đường dẫn lịch sử. Không dùng các replay script đó làm lệnh chạy cho cấu trúc mới; hash và đường dẫn của chúng thuộc lần thử nghiệm cũ.
- Fingerprint source của ứng dụng thay đổi theo đường dẫn mới. Khi chạy benchmark tiếp, tạo lại cả full và baseline trên cùng phiên bản; không ghép trace trước và sau restructure thành một cặp so sánh.

Lệnh từ root sau khi chuyển:

```powershell
python -m pytest -q
python -m uvicorn vectoriis.api.app:app --port 8000
npm --prefix apps/web test
npm --prefix apps/web run dev
docker compose up -d --build
```

Container đang chạy bằng image cũ phải build/recreate để nhận cấu trúc mới. Không cần `docker compose down -v`; lệnh đó xóa volume dữ liệu.

Kiểm chứng đợt 2 ngày 2026-11-28:

- Bộ test mặc định: **240 passed**. Bộ test riêng `data_gen/tests`: **12 passed**.
- Web: **29 passed**, typecheck và production build thành công ở vị trí mới.
- Importer dry-run đọc được catalog/policy; không lỗi ràng buộc, không ghi database.
- Compose config hợp lệ. Image backend build thành công; container tạm `--network none` xác nhận import được API source, gốc repo là `/app`, có catalog/policy/schema/golden RAG và FFmpeg/ffprobe.
- Image web build thành công từ context `apps/web/`, dùng lại cache `npm ci`. Container tạm tắt mạng, không mở cổng host, chạy bằng user không phải root và phục vụ được HTML từ standalone server; có `public/` và `.next/static/`.
- Đã kiểm tra env local, dependency và output của Next vẫn được gitignore; các phép tìm gốc repo và nguồn `COPY` backend đều hợp lệ.
- Đối chiếu danh sách Git: đủ **390 file ứng dụng được theo dõi** có mặt ở vị trí mới. `git diff --check` qua.

Production build trên host vẫn báo catalog fetch thất bại vì env local trỏ tới hostname mẫu `100.x.y.z`, rồi hoàn tất bằng fallback. Chưa recreate service đang chạy hoặc chạy smoke hội thoại thật; kiểm chứng image không thay thế nghiệm thu DB/LLM.

Docker web build cũng dùng fallback catalog vì không có API ở `127.0.0.1:8000` trong môi trường build. Khi chạy qua Compose, web nhận URL runtime `http://backend:8000`.

## Đợt 3: package Python có thể cài đặt

- Source Python ở `apps/api/src/vectoriis/`; `apps/api/pyproject.toml` đóng gói bằng setuptools và đọc dependency từ `requirements.txt` để tránh khai báo hai nơi.
- Cài cho phát triển: `python -m pip install -e ./apps/api`. CI cài package trước khi chạy pytest. Không cần đặt `PYTHONPATH` hoặc dùng `--app-dir`.
- Lệnh API: `python -m uvicorn vectoriis.api.app:app --port 8000`. ASR, ingest và Knowledge Gap dùng `python -m vectoriis...`; các hướng dẫn đang dùng đã được cập nhật. Tên package cũ `src` không còn là entry point.
- Các file SQL của eval và migration được đóng gói cùng package; script đọc từ package đã cài.
- `vectoriis.paths` quản lý đường dẫn resource. Editable install tìm checkout dù CWD ở nơi khác. Bản wheel chạy ngoài checkout cần biến môi trường process `VECTORIIS_ROOT` trỏ tới thư mục resource tuyệt đối; Docker đặt `/app`.
- Docker cài package vào `/opt/venv`; runner không phụ thuộc cây source dưới `/app/apps/api/src`. Reference, model và index vẫn là resource bên ngoài như trước.
- Fingerprint source tính từ nội dung và đường dẫn tương đối trong package, nhất quán giữa editable và wheel. Benchmark cũ vẫn được giữ; chạy lại cả full/baseline trên phiên bản mới.
- Giữ các experiment lịch sử ngoài đợt di chuyển này; chúng vẫn mô tả môi trường và import của lần chạy trước.

Kiểm chứng trên host trong đợt 3:

- Cài editable thành công vào `.venv` hiện có, không cài lại dependency (`--no-deps --no-build-isolation` khi kiểm tra môi trường có sẵn).
- Gỡ `PYTHONPATH` trong process kiểm tra: **245 test Python passed**, gồm 5 test resource lookup. Test resource lookup cũng qua khi mô phỏng vị trí wheel.
- **12 test sinh dữ liệu passed**; importer dry-run và `run_eval.py --help` hoạt động.
- **29 test frontend passed**, typecheck qua. Không thay hợp đồng HTTP hoặc logic giao diện.
- Chạy từ thư mục temp ngoài checkout vẫn import được editable package và tìm đúng dữ liệu reference.

Docker tách stage dependency, tạo wheel, chuẩn bị runtime và runner cài wheel. Source thay đổi không làm cài lại dependency hoặc copy lại virtualenv lớn chỉ vì package ứng dụng đổi. Trong đợt kiểm tra này, dependency/runtime stage được thay bằng image backend có sẵn để giữ đúng các thư viện đã chạy ở đợt trước:

```powershell
docker buildx build --build-context dependencies=docker-image://sc2026-backend:latest --build-context runtime=docker-image://sc2026-backend:latest --load -t sc2026-backend:latest -f apps/api/Dockerfile .
```

Build thông thường vẫn dùng `docker compose build backend`. Cold build đầy đủ còn cần kiểm chứng riêng; danh sách dependency hiện chưa được lock đầy đủ, nên một cold build có thể chọn phiên bản mới. Build kiểm tra bằng runtime cache có thể giữ lại file của image cũ; các phép kiểm chứng phải xóa `PYTHONPATH` trong process và xác nhận `vectoriis` được import từ `site-packages`. Không dùng việc đổi package để kết luận đã đạt nghiệm thu hội thoại hoặc benchmark.

Kết quả kiểm chứng Linux của đợt 3: **245 passed** trên Python 3.11, trong virtualenv riêng dưới `/tmp` của container backend hiện có, dùng lại các dependency đã cài mà không thay cài đặt service. Wheel được cài bình thường vào `site-packages`, không dùng `PYTHONPATH`; hash 134 file Python khớp source checkout, đủ 9 file SQL, `/health` qua TestClient trả 200. Process QA chặn kết nối socket và xác nhận không có lần thử kết nối ngoài. Việc này không chạy lifespan kết nối DB hay hội thoại LLM thật.

Docker build tạo wheel thành công nhưng bước xuất/nạp image mất quá lâu; các client kiểm chứng đang chờ được dừng. Chưa xác nhận cold build hoặc stack đang chạy healthy. Container cũ còn dùng bind mount `backend/data` nên phải recreate với Compose mới trước bàn giao; không dùng trạng thái container đó để kết luận về package mới.

## Đợt 4: công cụ ngoài runtime

- `eval/` và `run_eval.py` chuyển sang `tools/evaluation/src/vectoriis_eval/`; `data_gen/` sang `tools/data-generation/src/vectoriis_datagen/`. Mỗi công cụ có `pyproject.toml` riêng; cài bằng `pip install -e ./tools/data-generation -e ./tools/evaluation`.
- Dataset sinh ra (`data_gen/output/`) chuyển sang `datasets/telesales-v1/`. Giá trị mặc định của `vectoriis_datagen` là `--data-dir reference --out datasets/telesales-v1`.
- `scripts/recover_eval_runs.py`, `export_eval_summary.py`, `tool_labels.py` chuyển vào `vectoriis_eval`. Chạy bằng `python -m vectoriis_eval.<tên>`.
- Bỏ các `sys.path.insert` và import anh em; thay bằng import `vectoriis_eval.*`, `vectoriis_datagen.*` và `vectoriis.paths.REPO_ROOT`.
- Giữ `run_eval.py` ở root dưới dạng wrapper mỏng, vì `reference/README.md` yêu cầu lệnh `python run_eval.py ...` khi nộp bài.
- Module `vectoriis.eval` trong `apps/api` ở lại: nó là hook của runtime (scope, isolation, trace export), không phải evaluator. Test `tests/test_tool_boundaries.py` bảo đảm runtime không import `vectoriis_eval` hay `vectoriis_datagen`.
- Sửa các đường dẫn đã hỏng từ trước: `data/rag/qa_labeled.json` → `reference/rag/`, `data/eval_btc` → `reference/eval`, `eval/runs` → `runs`.

Kiểm chứng: **258 test Python passed** (245 cũ, 12 datagen, 1 ranh giới); `--help` của 11 module eval/datagen chạy được; `check_dataset` đọc đủ 97 scenario ở vị trí mới; 29 test web qua. Chưa chạy lại eval với LLM/DB thật.

## Đợt 5–7: bố cục module của backend (chỉ di chuyển file)

Đã chuyển 115 file trong `apps/api/src/vectoriis/` sang bố cục đích, giữ nguyên mã nguồn; chỉ đổi đường dẫn import, tên module trong Dockerfile/tài liệu/script và `package-data` của wheel.

| Cũ | Mới |
|---|---|
| `config.py`, `env_files.py` | `bootstrap.py` (client dùng chung), `settings.py` (nạp env) |
| `memory/ids.py`, `memory/pii.py` | `common/identifiers.py`, `common/privacy.py` |
| `api/main.py` | `api/app.py` (lệnh chạy: `vectoriis.api.app:app`) |
| `graph/` | `agent/`; `claim_check`, `tool_gates`, `lookup_gate`, `privacy` vào `agent/guardrails/`; `langfuse_prompts` vào `agent/prompts/` |
| `graph/langfuse_*`, `graph/provider_calls`, `services/api_chat` | `integrations/langfuse/`, `integrations/llm/` |
| `services/*embedder*`, `embedding_guard`, `vector_store`, `telegram_adapter`, `mcp_servers.py` | `integrations/embeddings/`, `qdrant/`, `telegram/`, `mcp/` |
| `tools/tool_repository`, `shared_rules`, `services/read_repository` | `modules/commerce/` |
| `memory/working`, `mem0_outbox`, `*_metrics`, `memory/migrations` | `modules/memory/` |
| `memory/profile*` | `modules/customers/` |
| `memory/semantic_rag`, `knowledge_gap` | `modules/knowledge/rag/`, `modules/knowledge/gaps/` |
| `asr/`, `services/asr_service` | `modules/speech/` |
| `services/session_idle` | `modules/conversations/` |

Lệnh đổi tên: `python -m vectoriis.modules.speech`, `python -m vectoriis.modules.knowledge.gaps`. `vectoriis.eval` ở lại vì là hook runtime của chế độ đánh giá.

Kiểm chứng: 258 test Python passed; import được toàn bộ module của package; `app` dựng được; wheel chứa `modules/memory/migrations/*.sql`; `docker compose config` hợp lệ; importer dry-run và `run_eval.py --help` chạy. Chưa build lại image Docker, chưa chạy hội thoại thật.

**Chưa làm trong các đợt này (cần quyết định thiết kế, không phải di chuyển):**

- Phụ thuộc vòng vẫn còn: `agent` ↔ `modules`, `modules.memory` → `integrations`/`agent`, `api` ← `integrations`. Chưa thể bật import-linter. Cần tách theo từng cặp.
- `bootstrap.py` là container client LLM/embedder/Qdrant có side effect khi import, chưa phải `settings` có kiểu và validation; biến môi trường vẫn đọc rải rác bằng `os.getenv`.
- File lớn chưa tách theo miền: `modules/commerce/repository.py` (~3900 dòng, gồm cả khách hàng, đơn, bộ nhớ), `modules/memory/working/postgres_store.py` (~2400), `agent/nodes/input_nodes.py` (~2200), `modules/commerce/read_repository.py` (gồm customers/sessions/policies).
- `api/schemas.py` chưa tách thành `api/schemas/`; `api/gateway/` và `api/routers/graph_runner.py` giữ nguyên.
- `common/errors.py`, `common/time.py`, `integrations/postgres/` chưa tạo vì chưa có mã để đưa vào.
- `agent/` và `modules/` chưa có `__init__.py` (namespace package); chạy được nhưng nên thêm nếu muốn công cụ khác nhận diện.

## Các đợt tiếp theo

8. Migrations (`supabase/`), contract OpenAPI, `artifacts/`, `tests/e2e`, chia `docs/`, root `pyproject.toml`/`uv.lock`.
9. Frontend theo `features/` đích.
10. Cắt phụ thuộc vòng và tách các file lớn theo miền (khi đó mới thêm import-linter).

## Giới hạn kiểm chứng

Test offline và cấu hình Compose không chứng minh được hội thoại thật, latency, chất lượng ASR hay tiêu chí nghiệm thu. Các kiểm tra đó vẫn phải chạy sau khi có key; theo dõi trong [bảng nghiệm thu](acceptance.md) và [hướng dẫn test](testing.md).
