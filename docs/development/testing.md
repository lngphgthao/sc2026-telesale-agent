# Kiểm thử và CI

## Phạm vi

Bộ test mặc định kiểm tra logic bằng dữ liệu mẫu và transport/repository giả lập. Không cần Supabase, Qdrant, model local hay key LLM. Test xanh chỉ xác nhận phạm vi này; các mục nghiệm thu DB/model/browser/benchmark ở [acceptance.md](../acceptance/checklist.md) vẫn cần chạy riêng.

## Lệnh chuẩn

Từ gốc repo, sau khi cài package bằng `python -m pip install -e ./apps/api` trong Python 3.11 và `npm ci` trong `apps/web/`:

```powershell
python -m pytest -q
npm --prefix apps/web test
npm --prefix apps/web run typecheck
npm --prefix apps/web run build
```

Test frontend cần Node.js **22.16.0+**; CI dùng 22.16.0. Đây là môi trường kiểm thử thống nhất, không phải tuyên bố đã đổi runtime Docker frontend (hiện Node 20). `scripts/test.mjs` tự liệt kê toàn bộ file `.test.mjs`, dùng Node test runner và TypeScript stripping; không phụ thuộc glob của shell, không thêm test framework.

Chạy tập hẹp khi sửa lỗi:

```powershell
python -m pytest apps/api/tests/unit/test_asr_entity_contract.py -q
node --experimental-strip-types --test apps/web/tests/chat-summary.test.mjs
```

Nếu môi trường chưa activate, thay `python` bằng `.venv/Scripts/python.exe`. Không dùng `--skip`, `xfail` hay hạ assertion để đạt màu xanh.

## Ranh giới test

| Nhóm | Lệnh / vị trí | Dịch vụ thật |
|---|---|---|
| Python mặc định | `pyproject.toml`: `apps/api/tests`, `tools/data-generation/tests` và `tests` | Không; gồm ASR logic, quy tắc câu trả lời, importer và helper eval |
| Frontend mặc định | `npm --prefix apps/web test` | Không; gồm advice matching, channel/entry, phone lifecycle mock, ngày, biến thể và resampling |
| Kiểu và build | `npm --prefix apps/web run typecheck`, `run build` | Không chủ động chạy chat/eval; build không chứng minh luồng DB/LLM |
| Smoke xuyên service | `python tests/e2e/test_docker_stack.py` | Có: apps/web/apps/api/DB/model; cookie đã sửa và có regression test offline; chưa được coi là gate xanh nếu chưa chạy stack thật |
| Eval nghiệp vụ | `run_eval.py` và `tools/evaluation/README.md` | Có: DB/Qdrant/LLM, có thể phát sinh phí và artifact; không chạy trong unit CI |

Chưa có bộ integration DB riêng được nghiệm thu. Không tạo một thư mục integration rỗng hoặc đánh dấu skip để ngụ ý đã có kiểm thử. Khi bổ sung, dùng DB test cô lập và một job/lệnh riêng với migration/seed rõ ràng; không nới fixture offline cho test mặc định.

## Cách cô lập

`apps/api/tests/conftest.py` chặn `Engine.connect` và kết nối socket trong lúc chạy test, tắt Langfuse và Qwen auto. Việc thử kết nối bị ghi nhận và làm teardown fail ngay cả khi code ứng dụng bắt exception. Guard áp dụng giai đoạn thực thi fixture/test; import module vẫn phải tránh side effect. Các test ở `tests/` hiện kiểm tra helper/importer thuần, không nằm dưới fixture backend.

Test ASR cần catalog dùng fixture `asr_catalog` trong `apps/api/tests/unit/conftest.py` hoặc tự monkeypatch catalog phù hợp ca kiểm tra. Không thêm catalog fallback vào production chỉ để test chạy. Qwen failure test giả lập `URLError` ở transport; không dùng cổng local đóng để giả lập lỗi mạng.

## CI

`.github/workflows/ci.yml` chạy cho pull request và push lên `main`, `master`, `develop`:

- Python 3.11: cài dependency, FFmpeg, chạy `python -m pytest -q` để không bỏ các test ngoài `unit/`.
- Node 22.16.0: `npm ci` → `npm test` → typecheck → production build.

Không dùng production secret cho test. Chưa xác minh branch protection hoặc kết quả GitHub Actions từ máy này; pipeline chỉ trở thành gate merge khi repository settings yêu cầu các job tương ứng. Chưa có lint config nên không thêm một lệnh lint giả hoặc thay đổi formatting toàn repo trong đợt này.

## Thay đổi so với mốc 16f9d03

Tái hiện trước sửa: Python 205 passed / 9 failed; frontend 28 passed / 1 failed. Hai lỗi mock frontend từ đợt audit trước đã được mốc này sửa sẵn.

- Hai test CLI mock `load_dotenv` cũ được chuyển sang ranh giới `vectoriis.settings.load_env_files` đang dùng.
- Sáu ca ASR đi qua `build_dialogue_turns` nhận catalog mẫu rõ ràng; giữ nguyên assertion số tiền, turn index và model name.
- Test helper `recording_metadata` thuộc benchmark đã xóa được thay bằng hai ca pipeline thật: không tự suy năm khi thiếu timestamp; timestamp truyền rõ thì giữ ngày và phân giải hạn KM đúng năm. Việc dựng benchmark từ dataset vẫn chưa được nghiệm thu (A02), không phục hồi một script không có caller để làm test qua.
- Bỏ test `recentAdvisedSkus` vì helper không tồn tại và không có caller runtime; giữ test `formatBriefDate`. Quy tắc advice thực tế `advisedByReply` vẫn được kiểm tra riêng ở `advised.test.mjs`. Không thêm helper chết hoặc đổi hành vi UI để thỏa assertion của tính năng chưa được dùng.

## Kết quả local ngày 28/11/2026

Môi trường thực tế: Windows, Python **3.13.0** từ `.venv`, Node **22.16.0**, dependency đã cài trên máy. Nguồn là mốc `16f9d03` cộng diff đợt bước 2–3. CI vẫn dùng Python **3.11** theo môi trường hỗ trợ của README; chưa chạy lại dependency install/test trên Python 3.11 hoặc GitHub Linux trong đợt này.

| Kiểm tra | Kết quả |
|---|---|
| Tập hẹp Python sau sửa CLI/catalog/date | 91 passed |
| Toàn bộ `pytest.ini`, sau bổ sung guard DB/socket và mock Qwen transport | **215 passed**, 0 failed, 0 skipped; 15,13 giây theo pytest |
| `npm --prefix apps/web test` | **29 passed**, 0 failed, 0 skipped |
| `npm --prefix apps/web run typecheck` | Exit 0 |
| `npm --prefix apps/web run build` | Exit 0, Next.js 16.4.6 Turbopack |
| `git diff --check` và liên kết local trong acceptance | Qua |

Build có cảnh báo fetch catalog thất bại vì `.env.local` trên máy trỏ tới hostname mẫu `100.x.y.z`. Build vẫn hoàn tất với fallback hiện có; đây không phải bằng chứng catalog/backend thật đã chạy. Không sửa file env của người dùng trong đợt này. Node còn cảnh báo experimental type stripping/module type; không tắt warning hoặc đổi module system toàn app để che cảnh báo.

Kết quả trên không thay thế clean install, smoke Docker, CI Python 3.11/Linux, benchmark LLM/ASR hoặc nghiệm thu nghiệp vụ. Các phần đó giữ trạng thái cần kiểm chứng trong bảng nghiệm thu.

## Tiếp nối: bootstrap RAG và vô hiệu hóa OpenAI

Theo yêu cầu người dùng, `.env` local đã xóa giá trị `OPENAI_API_KEY`; cấu hình mặc định dùng `LLM_PROVIDER_ORDER=deepseek`, `RAG_EMBEDDER=bge`, `RAG_BGE_FALLBACK=0`. Đây là vô hiệu hóa trong app local, không thu hồi key trên tài khoản OpenAI. Parser provider đã hỗ trợ một provider hoặc cả hai, vẫn từ chối tên không hợp lệ/trùng lặp.

Trước chuyển đổi, Qdrant local có ba alias tới `kb_*_v4`, chỉ có `dense` 1536 chiều. Đã chạy ingest với BGE-M3 local; sản phẩm được đối chiếu và đồng bộ lại từ Supabase local (`--target products --product-source supabase`) sau lượt dựng JSON BTC ban đầu. Supabase có 40 sản phẩm/40 chunk nhưng corpus khác JSON; bản cuối dùng nguồn runtime Supabase. Các collection v4 và bản JSON v5 được giữ nguyên:

| Alias | Collection mới | Điểm | Vector |
|---|---|---|---|
| policies | kb_policies_v5 | 79 | dense_bge, 1024 chiều |
| products | kb_products_v6 | 40 | dense_bge, 1024 chiều |
| internal | kb_internal_v5 | 27 | dense_bge, 1024 chiều |

Gate chính sách: Recall@5 **100% trên 46 câu đủ điều kiện customer**, 0 degraded, threshold 95%. Đây là tập gate khi ingest, không phải toàn bộ benchmark 60 câu BTC. Products/internal chỉ kiểm tra lưu đủ số điểm, không có golden score. Readiness trên Qdrant thật: cả ba collection và embedding configuration đều true. Kiểm tra startup: OpenAI key không có giá trị, `openai_llm` tắt, provider order chỉ có DeepSeek. Chưa gọi LLM để nghiệm thu chat trong phép kiểm tra này.

Test hồi quy dùng Qdrant in-memory + BM25 thật, embedding giả: sửa mất collection/alias, thiếu điểm, BM25 hỏng, đổi model/cache, mất manifest, validation fail, lỗi ghi manifest và BGE không gọi OpenAI. Fake HTTP transport kiểm tra cookie smoke qua mở phiên/gửi lượt/kết thúc. Qdrant local cảnh báo payload index không có hiệu lực trong in-memory; không suy ra đã kiểm tra payload index server từ bộ test này.

Sau đợt bootstrap: **237 Python test passed**, 0 failed/skip trên Windows/Python 3.13 (23,37 giây theo pytest). Frontend không đổi logic trong đợt này; kết quả 29 test/typecheck/build ở đợt trước vẫn giữ nguyên phạm vi đã nêu.

Dockerfile đã đưa FFmpeg/ffprobe vào stage cuối, copy catalog/policy/schema/golden RAG, và Compose dùng readiness. Compose có URL Supabase riêng qua host.docker.internal và volume Hugging Face; không thay DSN chạy trên host. `docker compose config --quiet` đã qua, không in secret.

`docker compose build backend` đã thành công, sau đó rebuild bằng cache để đồng bộ source mới nhất. Container tạm với `--network none` xác nhận có FFmpeg, ffprobe, catalog, policy, schema Call Brief và golden RAG. Chạy toàn bộ test trên **Python 3.11/Linux trong image** bằng bind mount repo chỉ đọc, tắt mạng và đặt pytest temp trong `/tmp`: **237 passed**, 0 failed/skip, 12,07 giây theo pytest. Không khởi động một backend/frontend phục vụ hội thoại hoặc chạy smoke xuyên service trong phép kiểm tra này.

Build lạnh mất nhiều phút ở bước cài Torch/CUDA và xuất image; requirements hiện vẫn kéo bộ CUDA mặc dù Compose chưa cấu hình GPU. README đã tăng dự trù đĩa trống cho build, chưa tối ưu dependency hoặc bổ sung lockfile trong đợt này. Không xóa build cache, volume hay collection cũ của người dùng.
