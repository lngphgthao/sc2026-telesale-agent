# Cài và dùng Langfuse

Langfuse ghi một trace cho mỗi lượt khách và giữ prompt nhãn `production`. Tắt thì chat vẫn chạy, prompt lấy từ code. SDK đã có trong `backend/requirements.txt` (`langfuse>=5.2`). Không cần cài thêm package.

Khóa API chỉ để trong `.env` ở máy mình. Không commit, không đưa vào frontend, không gửi lên chat.

## 1. Chạy Langfuse

Chọn một cách. Cả nhóm nên dùng chung một project để trace và prompt nằm cùng chỗ.

### Dùng server nhóm đã có

Người đang chạy Langfuse gửi URL và một cặp API key của project. Điền vào `.env` như mục 2. URL phải là địa chỉ máy mình mở được, không phải `localhost` của máy người khác.

### Tự chạy bằng Docker

Cần Docker Desktop. Clone repo Langfuse ra thư mục riêng, không clone vào SC2026:

```powershell
git clone https://github.com/langfuse/langfuse.git
cd langfuse
```

Trong `docker-compose.yml` của repo đó, đổi các dòng đánh dấu `CHANGEME` thành mật khẩu dài. Đổi cổng UI từ `3000:3000` thành `3100:3000` vì cổng 3000 là frontend SC2026. Đặt `NEXTAUTH_URL=http://localhost:3100`.

```powershell
docker compose up
```

Đợi container `langfuse-web` báo Ready, khoảng vài phút. Mở `http://localhost:3100`, chọn Sign up, tạo user đầu tiên, rồi tạo organization và project. Langfuse không có tài khoản admin mặc định.

Trong project: Settings → API Keys, tạo một cặp key.

Hướng dẫn gốc: [Docker Compose](https://langfuse.com/self-hosting/deployment/docker-compose). Muốn khỏi tự chạy hạ tầng thì dùng [Langfuse Cloud](https://cloud.langfuse.com) và đặt `LANGFUSE_BASE_URL` theo vùng cloud (`https://cloud.langfuse.com` hoặc `https://us.cloud.langfuse.com`).

## 2. Nối vào backend

Từ gốc repo SC2026, trong `.env`:

```dotenv
LANGFUSE_ENABLED=true
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=http://localhost:3100
```

`LANGFUSE_ENABLED` chỉ nhận đúng `true`. Thiếu key hoặc sai URL thì backend ghi warning và tiếp tục chat không có trace. Sửa `.env` xong thì tắt rồi chạy lại Uvicorn, vì process đang chạy không đọc lại file này.

```powershell
python -m uvicorn src.api.main:app --app-dir backend --host 0.0.0.0 --port 8000 --reload
```

Gửi một lượt trên UI. Trong Langfuse, mở project → Tracing. Mỗi lượt là một trace tên `answer-customer`. SĐT và địa chỉ được che trước khi gửi sang Langfuse.

Runner eval tự đặt `LANGFUSE_ENABLED=false` trong process chấm điểm, nên các run trong `eval/` không hiện trace.

## 3. Prompt

Lần đầu, đưa prompt đang nằm trong code lên nhãn `production`:

```powershell
.\.venv\Scripts\python scripts/development/publish_langfuse_prompts.py
```

Script in `published` hoặc `unchanged` cho từng tên. Sai key thì dừng với thông báo kiểm tra ba biến ở trên.

Sau đó sửa prompt trên UI Langfuse và giữ nhãn `production`. Backend lấy đúng nhãn đó, timeout 2 giây. Không thấy bản production thì dùng chuỗi trong code. Các tên đang dùng:

`shop/planner`, `shop/planner-completed-action`, `shop/planner-lookup-questions`, `shop/planner-lookup-repair`, `shop/planner-guardrail`, `shop/intake`, `shop/output-review`, `shop/output-review-retry`, `shop/handoff-decision`, `shop/advise-products`, `shop/session-summary`.

Đổi prompt trong code rồi muốn Langfuse khớp lại thì chạy lại script publish.
