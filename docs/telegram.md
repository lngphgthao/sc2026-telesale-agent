# Kết nối Telegram với SC2026

Adapter chạy riêng, không thay planner/tool/memory:

```text
Telegram private chat → getUpdates long polling → Telegram worker
  → POST /api/sessions → POST /api/sessions/{id}/turns
  → LangGraph/tools/memory → sendMessage → Telegram
```

## Cấu hình

Chạy từ thư mục gốc repo, dùng môi trường Python đã cài `backend/requirements.txt`.
Không cần dependency mới. Giữ token trong `.env`, không đưa vào frontend hoặc URL
trên trình duyệt vì lịch sử truy cập có thể lưu token.

```dotenv
TELEGRAM_BOT_TOKEN=<token từ BotFather>
TELEGRAM_PUBLIC=false
TELEGRAM_ALLOWED_USER_IDS=<numeric user ID của tài khoản demo>
TELEGRAM_BACKEND_URL=http://127.0.0.1:8000
```

Mặc định `TELEGRAM_PUBLIC=false`: allowlist có thể chứa nhiều ID, cách nhau bằng
dấu phẩy. Thiếu allowlist thì worker từ chối nhận tin; ID ngoài allowlist bị bỏ qua.
Đặt `TELEGRAM_PUBLIC=true` để mọi tài khoản được chat riêng với bot mà không cần
thêm ID. Khi đó allowlist không giới hạn truy cập. Khởi động lại worker sau khi đổi
cấu hình; chỉ chạy một worker. Giá trị khác `true`/`false` bị từ chối khi khởi động.

Ở cả hai chế độ, chỉ chat riêng được xử lý; group, tin từ bot, edited message và
tin có sender không khớp private chat bị bỏ qua. Telegram ID không phải SĐT và không
được gán làm `customer_id` hay tự động ghép vào khách có sẵn trong CRM.

Để lấy ID mà không đưa token vào URL trình duyệt: gửi `/start` tới bot của mình,
sau đó chạy đoạn Python sau từ repo. Lệnh này chỉ in ID của private `/start`, không
in token, tên hoặc nội dung chat; không chạy đồng thời với poller.

```powershell
@'
import httpx
from dotenv import dotenv_values
token = dotenv_values('.env').get('TELEGRAM_BOT_TOKEN')
try:
    response = httpx.post(
        'https://api.telegram.org/bot' + token + '/getUpdates',
        json={'timeout': 0, 'allowed_updates': ['message']}, timeout=20,
    ).json()
    for update in response.get('result', []):
        message = update.get('message', {})
        if message.get('chat', {}).get('type') == 'private' and message.get('text') == '/start':
            print(message['from']['id'])
except (httpx.HTTPError, TypeError, ValueError):
    print('Không đọc được ID; kiểm tra mạng/token, không chia sẻ traceback chứa URL.')
'@ | .\.venv\Scripts\python.exe -
```

Nếu có nhiều ID, chọn đúng tài khoản demo của mình rồi đặt allowlist; không tự thêm
tất cả. Bot phải được người dùng nhấn Start trước khi nhận được tin nhắn.

## Chạy local

Terminal 1 — backend, bind loopback khi demo local:

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.api.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Terminal 2 — kiểm tra token, webhook và HTTP health, rồi chạy worker:

```powershell
$env:PYTHONPATH="backend"
.\.venv\Scripts\python.exe -m src.services.telegram_adapter --check
.\.venv\Scripts\python.exe -m src.services.telegram_adapter
```

`--check` không nhận/gửi chat và không chứng minh DB/LLM hoạt động. Backend vẫn cần
đúng cấu hình Postgres/Supabase, model và các dịch vụ theo README. Worker chuyển
`BACKEND_INTERNAL_TOKEN` thành header `X-Internal-Token` khi biến này được cấu hình.

Không public backend local để phục vụ long polling: worker chỉ cần HTTPS outbound
tới `api.telegram.org` và kết nối backend. Nếu bot đã có webhook, worker báo lỗi;
kiểm tra nơi đang sử dụng webhook trước khi chuyển chế độ. Không tự xóa webhook
hoặc bỏ pending updates. Chỉ chạy một worker cho mỗi bot; Telegram 409 thường là
một poller khác đang chạy. Lỗi 401 cần kiểm tra token; 429 cần chờ theo Telegram.

## Kiểm chứng thủ công

1. Gửi `/start`: bot tự giới thiệu là AI, chưa tạo phiên CRM.
2. Gửi câu tư vấn bằng văn bản: phiên `telegram` được tạo và đi qua agent thật.
3. Cung cấp tên/SĐT demo nếu luồng nhận diện yêu cầu. Không dùng PII người khác.
4. Nhắn thêm: giữ cùng phiên. Trên dashboard lọc Telegram để thấy các lượt.
5. Gửi `/end`: backend kết thúc phiên và chạy persistence episodic/profile.
6. Nhắn lại để tạo phiên mới; kiểm tra continuity với cùng khách demo.
7. Restart worker: ánh xạ phiên và offset vẫn còn; không xóa file state để retry.

`/help` hướng dẫn; `/new` kết thúc phiên hiện tại, tin tiếp theo mở phiên mới.
Text tối đa 4000 ký tự; voice/photo/file/contact chưa được adapter xử lý. Audio
Telegram cần bước tải file có giới hạn và gọi ASR local, nằm ngoài bản này.

## Thời gian thực và giới hạn

- `getUpdates(timeout=25)` là long polling: server trả ngay khi có update; không
  phải mỗi 25 giây mới kiểm tra. Bản này xử lý tuần tự, phù hợp demo một phiên
  đồng thời; LLM/tools quyết định phần lớn thời gian trả lời.
- Bot gửi phản hồi hoàn chỉnh sau lượt agent; chưa stream token hay typing status.
- Dashboard hiện polling hội thoại mỗi 3 giây, inbox mỗi 10 giây. Chưa có server
  push WebSocket/SSE cho tin đến từ worker; độ trễ này cộng với thời gian agent.
- `call_date` lấy từ timestamp tin Telegram, chuyển UTC+7, truyền cả khi mở phiên
  và chạy lượt. Không áp ngày fixture mặc định cho chat thật.
- State mặc định `runs/telegram/state.db` (Git ignore): hash bot/chat → session,
  update ID/status, offset. Không lưu token hoặc raw chat trong DB này. Có thể đổi
  bằng `TELEGRAM_STATE_PATH`; giữ file và bảo vệ như dữ liệu vận hành nội bộ.
- Update được claim trước write. Nếu crash/timeout lúc tạo phiên/chạy graph/gửi
  tin, trạng thái có thể `started`/`uncertain`; worker không tự chạy lại. Có thể
  bỏ lỡ phản hồi, đổi lại không retry mù thao tác có thể đã tạo đơn. Kiểm tra phiên,
  turn và đơn trong backend trước khi khôi phục thủ công; không đổi key để gọi lại.
- Telegram không cung cấp exactly-once cho `sendMessage`; chưa có durable outbox
  với quy trình reconciliation. Không công bố adapter là production ready.
- Chế độ công khai chỉ mở quyền gửi tin, chưa thêm xác minh danh tính. Luồng CRM
  hiện nhận diện bằng tên/SĐT tự khai; chỉ dùng dữ liệu demo cho đến khi có cơ chế
  xác minh và liên kết tài khoản (OTP/consent) trước khi đọc memory khách thật.
  Không tự giả định Telegram đã cung cấp hoặc xác minh SĐT khách. Các chat có
  phiên riêng, nhưng hai người tự khai cùng SĐT vẫn có thể được ghép cùng khách CRM.
- Handoff vẫn ghi theo backend; bản này chưa có operator trả lời ngược về Telegram
  hoặc khóa bot khi nhân viên nhận case. Chưa có timeout tự kết thúc phiên;
  dùng `/end` để bảo đảm chạy bước ghi nhớ cuối phiên.

## Test

```powershell
$env:PYTHONPATH="backend"
.\.venv\Scripts\python.exe -m pytest backend/tests/unit/test_telegram_adapter.py -q
```

Test dùng HTTP mock, không gọi Telegram/LLM/DB ứng dụng. Kết quả test không thay
bằng chứng E2E hoặc KPI M1. Tài liệu API Telegram: [Bot API](https://core.telegram.org/bots/api),
[getUpdates](https://core.telegram.org/bots/api#getupdates),
[sendMessage](https://core.telegram.org/bots/api#sendmessage).

## Kiểm tra thực tế ngày 2026-11-08

- Telegram xác nhận token của `@SC2026_call_center_agent_bot`; chưa có webhook.
- Tài khoản demo gửi `/start`, worker trả lời và được giới hạn bằng allowlist local.
- Tin thử đã tạo phiên kênh `telegram`; API đọc lại có tin khách và phản hồi agent.
  Phản hồi ở bước hỏi tên/SĐT. Chưa chứng minh tư vấn sản phẩm qua LLM, tạo đơn,
  continuity hai phiên, handoff hoặc KPI latency bằng lần thử này.
- 44 test trong `test_telegram_adapter.py`, `test_api.py`, `test_graph_controls.py`
  chạy đạt. Không tuyên bố toàn bộ pytest xanh.
- TypeScript mặc định vướng `.next/types/validator.ts` còn tham chiếu trang `/chat`
  đã không tồn tại trong source. Kiểm tra lại với cấu hình tạm loại đúng validator
  sinh cũ này chạy đạt; không sửa/xóa generated cache trong repo để che lỗi.
- Backend từng báo `EMAXCONNSESSION` khi warmup; lượt Telegram trên vẫn hoàn tất
  sau đó. Chưa thay URL, pool setting hoặc ngắt kết nối database của ứng dụng khác.
  Nếu lỗi lặp lại, kiểm tra số backend/worker và connection limit trước khi retry
  write. Không đổi thẳng sang transaction pool: prepared statements và session
  state có khác biệt theo [tài liệu Supabase](https://supabase.com/docs/guides/database/connecting-to-postgres).
