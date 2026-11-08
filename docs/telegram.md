# Telegram bot SC2026 — hướng dẫn chạy nhanh

Bot cho phép chat với agent SC2026 ngay trên Telegram. Có hai vai:

- **Thành viên**: chỉ cần app Telegram và link mời. Không cần clone repo hay `.env`.
- **Người vận hành**: một người chạy backend + worker trên máy mình. Mỗi bot chỉ
  được **một** worker chạy cùng lúc; máy người vận hành tắt thì bot im lặng.

```text
Telegram (chat riêng) → worker (long polling) → backend /api/sessions → agent → trả lời
```

## Thành viên: dùng bot

1. Xin **link mời** từ người vận hành, dạng `https://t.me/<tên_bot>?start=<mã>`.
2. Mở link → nhấn **Start**. Bot chào và giới thiệu là trợ lý AI.
3. Nhắn tin tư vấn như khách hàng bình thường, trong **chat riêng** với bot.

| Lệnh    | Tác dụng                                                        |
| ------- | --------------------------------------------------------------- |
| `/help` | Xem hướng dẫn                                                   |
| `/end`  | Kết thúc phiên và lưu bộ nhớ khách (nên dùng sau mỗi cuộc demo) |
| `/new`  | Kết thúc phiên hiện tại; tin tiếp theo mở phiên mới             |

Lưu ý:

- Chỉ hỗ trợ tin nhắn văn bản tối đa 4000 ký tự; voice/ảnh/file chưa được xử lý.
- Tin trong group bị bỏ qua. Chỉ dùng tên/SĐT **demo**, không dùng thông tin thật của người khác.
- Muốn thử khách quay lại: `/end`, rồi nhắn lại với cùng tên/SĐT demo.
- Bot không trả lời: hỏi người vận hành xem worker còn chạy không.

## Người vận hành: chạy bot

### Bước 1 — Chuẩn bị (một lần)

- Backend đã chạy được theo [README](../README.md): có `.venv`, `.env` đủ cấu hình
  database/LLM.
- Lấy **bot token**:
  - Dùng bot chung của nhóm: xin token từ người giữ bot. Kiểm tra không ai khác đang
    chạy worker cho bot đó.
  - Hoặc tạo bot riêng: chat với [@BotFather](https://t.me/BotFather) → `/newbot` →
    đặt tên → copy token.

### Bước 2 — Điền `.env`

Sinh một mã mời ngẫu nhiên:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(18))"
```

Thêm vào `.env` ở thư mục gốc repo:

```dotenv
TELEGRAM_BOT_TOKEN=<token từ BotFather>
TELEGRAM_INVITE_CODE=<mã vừa sinh>
```

Không cần thêm biến nào khác. Tùy chọn:

| Biến                        | Khi nào cần                                                                                                                                     |
| --------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `TELEGRAM_ALLOWED_USER_IDS` | Cho phép cố định một số Telegram user ID (số, cách nhau bằng dấu phẩy) mà không cần link mời. Xem [lấy user ID](#lấy-telegram-user-id-tùy-chọn) |
| `TELEGRAM_BACKEND_URL`      | Backend không chạy ở `http://127.0.0.1:8000`                                                                                                    |
| `TELEGRAM_STATE_PATH`       | Đổi nơi lưu state, mặc định `runs/telegram/state.db`                                                                                            |
| `BACKEND_INTERNAL_TOKEN`    | Đã đặt cho backend thì worker tự gửi kèm, không cần cấu hình thêm                                                                               |

Phải có ít nhất một trong `TELEGRAM_INVITE_CODE` hoặc `TELEGRAM_ALLOWED_USER_IDS`,
nếu không worker từ chối chạy. Giữ token trong `.env`, không dán vào trình duyệt hay chat.

### Bước 3 — Chạy (hai terminal PowerShell, từ thư mục gốc repo)

Terminal 1 — backend:

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.api.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Terminal 2 — kiểm tra rồi chạy worker:

```powershell
$env:PYTHONPATH="backend"
.\.venv\Scripts\python.exe -m src.services.telegram_adapter --check
.\.venv\Scripts\python.exe -m src.services.telegram_adapter
```

`--check` thành công khi in `Bot @<tên_bot>: token hợp lệ.` và `Backend health OK`.
Nó chỉ kiểm tra token, webhook và backend `/health`, chưa chứng minh database/LLM chạy đúng.
Worker chạy là thấy dòng `Đang chờ tin nhắn private...`. Nhấn `Ctrl+C` để dừng; phiên và
offset được giữ lại cho lần chạy sau.

### Bước 4 — Gửi link mời

Ghép tên bot từ log với mã mời: `https://t.me/<tên_bot>?start=<TELEGRAM_INVITE_CODE>`,
rồi gửi vào nhóm chat nội bộ. Ai có link đều dùng được bot, nên chỉ chia sẻ trong nhóm.

**Thu hồi quyền**: đổi `TELEGRAM_INVITE_CODE` và khởi động lại worker. Mọi người vào bằng mã
cũ mất quyền; ID trong `TELEGRAM_ALLOWED_USER_IDS` vẫn giữ.

### Lỗi thường gặp

| Hiện tượng                                                   | Cách xử lý                                                                                               |
| ------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------- |
| `Thiếu TELEGRAM_BOT_TOKEN trong .env.`                       | Điền token vào `.env` ở thư mục gốc repo                                                                 |
| `Đặt TELEGRAM_ALLOWED_USER_IDS hoặc TELEGRAM_INVITE_CODE...` | Điền mã mời (Bước 2)                                                                                     |
| `TELEGRAM_INVITE_CODE phải dài 16–64 ký tự...`               | Sinh lại mã bằng lệnh ở Bước 2                                                                           |
| `Kết nối chưa sẵn sàng (...)`                                | Backend chưa chạy/sai `TELEGRAM_BACKEND_URL`, mất mạng hoặc token sai                                    |
| `Bot đang dùng webhook...`                                   | Bot đang được dịch vụ khác dùng qua webhook. Hỏi người quản lý bot; không tự xóa webhook                 |
| Lỗi 409                                                      | Có worker khác đang chạy cùng bot. Chỉ để một người chạy                                                 |
| Lỗi 401 / 429                                                | 401: token sai hoặc đã bị đổi. 429: Telegram giới hạn tần suất, chờ rồi chạy lại                         |
| Bot im lặng với một người                                    | Người đó chưa mở đúng link mời/chưa nhấn Start, mã đã bị đổi, hoặc đang nhắn trong group                 |
| Bot trả `Kết nối hệ thống đang gián đoạn...`                 | Backend lỗi giữa lượt. Xem log terminal 1; kiểm tra phiên/đơn trước khi để khách gửi lại yêu cầu đặt đơn |
| Backend báo `EMAXCONNSESSION`                                | Quá nhiều kết nối Supabase. Tắt bớt backend/worker thừa trước khi chạy lại                               |

## Lấy Telegram user ID (tùy chọn)

Chỉ cần khi dùng `TELEGRAM_ALLOWED_USER_IDS`. Dừng worker, nhắn `/start` cho bot, rồi chạy
đoạn sau từ thư mục gốc repo. Nó chỉ in user ID, không in token hay nội dung chat:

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

## Ghi chú kỹ thuật

Dành cho người sửa worker (`backend/src/services/telegram_adapter.py`).

- **Phạm vi**: worker chỉ là adapter, không thay planner/tool/memory. Chỉ xử lý chat riêng;
  bỏ qua group, tin từ bot và tin đã sửa. Telegram ID không được dùng làm `customer_id`/SĐT
  hay tự ghép vào khách CRM; nhận diện khách vẫn qua tên/SĐT trong hội thoại.
- **Ngày cuộc gọi**: `call_date` lấy từ timestamp tin Telegram theo UTC+7, không dùng ngày fixture.
- **State** (`runs/telegram/state.db`, đã gitignore): hash bot/chat → session, trạng thái update,
  offset và thành viên đã vào bằng link mời. Không lưu token, mã mời, ID thô hay nội dung chat.
- **Không retry mù**: update được claim trước khi ghi. Nếu crash/timeout giữa lượt, update ở
  trạng thái `started`/`uncertain` và không tự chạy lại, để tránh tạo đơn hai lần. Không xóa
  state hay đổi `turn_id` để gọi lại.
- **Thời gian thực**: long polling `getUpdates(timeout=25)` trả ngay khi có tin. Xử lý tuần tự,
  đủ cho demo một phiên. Bot gửi câu trả lời hoàn chỉnh, chưa stream. Dashboard polling
  hội thoại 3 giây, inbox 10 giây.
- **Giới hạn**: chưa có durable outbox (Telegram không bảo đảm gửi đúng một lần), chưa có
  operator trả lời ngược về Telegram, chưa tự kết thúc phiên khi im lặng (dùng `/end`).
  Trước khi mở bot công khai cần xác minh/liên kết tài khoản (OTP/consent), vì SĐT do người
  dùng tự khai. Không công bố adapter là production ready.

Test (HTTP mock, không gọi Telegram/LLM/DB):

```powershell
$env:PYTHONPATH="backend"
.\.venv\Scripts\python.exe -m pytest backend/tests/unit/test_telegram_adapter.py -q
```

Tài liệu Telegram: [Bot API](https://core.telegram.org/bots/api),
[getUpdates](https://core.telegram.org/bots/api#getupdates),
[sendMessage](https://core.telegram.org/bots/api#sendmessage).

### Kiểm tra thực tế ngày 2026-11-08

- Token `@SC2026_call_center_agent_bot` hợp lệ, không có webhook. Tài khoản demo gửi `/start`
  và được trả lời; tin thử tạo phiên kênh `telegram`, API đọc lại có tin khách và phản hồi agent
  (dừng ở bước hỏi tên/SĐT).
- Chưa chứng minh qua Telegram: tư vấn sản phẩm bằng LLM, tạo đơn, continuity hai phiên,
  handoff, KPI latency. Lần thử đó chưa có cơ chế link mời.
- 44 test trong `test_telegram_adapter.py`, `test_api.py`, `test_graph_controls.py` đạt tại thời
  điểm đó; không phải toàn bộ pytest.
