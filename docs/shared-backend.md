# Backend dev chung qua Tailscale

Một máy của nhóm chạy FastAPI, ba máy chạy frontend riêng. Chỉ máy giữ
backend cần DB password, Supabase secret key, LLM keys và cấu hình ASR.
Next.js proxy đã gửi `X-Internal-Token`; không cần sửa frontend/API.

## 1. Nối ba máy vào mạng riêng

- Chọn máy thường bật, mạng ổn định, đã chạy được backend và ASR local.
- Cả ba cài [Tailscale cho Windows](https://tailscale.com/docs/install/windows).
  Một người tạo tailnet riêng cho dự án, rồi mời hai người còn lại bằng tài
  khoản riêng theo [quickstart](https://tailscale.com/docs/how-to/quickstart).
  Không chia sẻ tài khoản đăng nhập. Chọn gói Personal cho dự án học tập;
  [pricing](https://tailscale.com/pricing) tại 2026-11-08 ghi miễn phí tối đa
  6 người. Không cần bật trial trả phí, exit node, subnet router hay Funnel.
- Đăng nhập client trên từng máy và chọn cùng tailnet. Trong admin console,
  kiểm tra chỉ có thành viên/thiết bị của nhóm; cấp quyền đến máy backend,
  TCP 8000 theo access policy của tailnet.
- Trên máy giữ backend, lấy IPv4 bằng lệnh dưới hoặc xem trong ứng dụng:

```powershell
& 'C:\Program Files\Tailscale\tailscale.exe' ip -4
```

Trong các ví dụ sau, thay `100.x.y.z` bằng IPv4 thực vừa lấy. Đây là IP của
**máy backend**, không phải IP riêng của từng máy frontend.

## 2. Chạy một backend trên máy giữ

Chạy từ root repo, trong Python environment đã cài `backend/requirements.txt`.
Giữ `.env` backend đang hoạt động ở root; không sao chép toàn bộ file này
cho thành viên chỉ làm frontend. Đặt `BACKEND_INTERNAL_TOKEN` thành giá trị
ngẫu nhiên riêng, không rỗng và không dùng `example`. Có thể sinh bằng
`python -c "import secrets; print(secrets.token_urlsafe(32))"` rồi lưu riêng.
Chia sẻ token qua kênh riêng, không commit hoặc đưa vào ảnh chụp/log.

Giữ connection string đang hoạt động. Nếu checkpoint cần pooler trên mạng
IPv4, lấy **Session pooler** cổng 5432 từ Supabase Connect và đặt vào
`SUPABASE_POOLER_URL`. Không tự đoán hostname hoặc chỉ thay cổng của URL.
Không chuyển checkpoint hiện tại sang transaction pooler 6543: code dùng
prepared statements và `SET search_path` theo session, cần sửa/kiểm chứng
trước khi tương thích transaction mode. Xem
[giới hạn pooler](https://supabase.com/docs/guides/database/connecting-to-postgres).

```powershell
python -m uvicorn src.api.main:app --app-dir backend --host 100.x.y.z --port 8000 --workers 1
```

Chỉ chạy một instance, không `--reload` trong phiên làm việc chung. Dừng
backend/container cũ dùng cùng DB trên các máy còn lại để không giữ pool
kết nối dư. Không chạy migration, seed hoặc reset DB chỉ để đổi nơi truy cập.

Bind đúng IP Tailscale giúp không mở API trên Wi-Fi/public IP. Nếu Windows
Firewall chặn, người giữ máy chỉ thêm rule TCP 8000 trên địa chỉ Tailscale,
giới hạn remote IP là hai máy của nhóm; không tắt firewall hoặc mở mọi nguồn.
Không forward port router. Giữ `MCP_HTTP_ENABLED=false`: route `/mcp/*` không
được mount, và nếu bật thì chúng không kiểm `BACKEND_INTERNAL_TOKEN` dù có thể
tạo đơn và ghi memory. Graph không cần HTTP này. Không công khai port qua
tunnel hay proxy public. `ENV` vẫn để `development` trên máy nhóm là chấp nhận
được chỉ vì mạng Tailscale đã giới hạn ai gọi được; token vẫn phải khác rỗng.

## 3. Cấu hình frontend trên cả ba máy

Máy chạy cả backend lẫn frontend chỉ cần `.env` ở root. Next đọc từ file đó
`BACKEND_URL`, `BACKEND_INTERNAL_TOKEN` và `ASR_PUBLIC_WS_URL`.

Máy chỉ chạy frontend không được copy nguyên `.env` của backend. Tạo
`frontend/.env.local` từ mẫu, rồi điền IP Tailscale và token đã nhận riêng:

```powershell
Copy-Item frontend/.env.example frontend/.env.local
```

```dotenv
BACKEND_URL=http://100.x.y.z:8000
BACKEND_INTERNAL_TOKEN=<token-khop-voi-backend>
```

Không đặt `NEXT_PUBLIC_` cho token. Không cần DB/LLM key trên máy frontend.
`frontend/.env.local` ghi đè ba biến cùng tên trong `.env` ở root.

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev -- --hostname 127.0.0.1
```

Khởi động lại Next.js sau khi sửa env. Mở `http://localhost:3000`; trình
duyệt gọi proxy local, proxy mới gọi backend qua VPN. Không cần mở CORS `*`.
HTTP backend nằm trong kết nối VPN mã hóa; không dùng IP public thay vào.
Giữ frontend local vì proxy có quyền truy cập dữ liệu chung bằng token nhóm.

## 4. Kiểm chứng trước khi cả nhóm sử dụng

Trên từng máy, khi Tailscale và backend đã chạy:

```powershell
(Invoke-WebRequest http://100.x.y.z:8000/health).StatusCode
# Phải là 200. Chỉ xác nhận HTTP sống, chưa chứng minh DB/LLM/ASR hoạt động.
curl.exe -s -o NUL -w '%{http_code}' http://100.x.y.z:8000/api/products
# Phải là 401 vì lệnh không gửi token. Nếu 200, kiểm tra token trên backend.
(Invoke-WebRequest http://localhost:3000/api/products).StatusCode
# Phải là 200 qua proxy có token; kiểm tra thêm UI nạp catalog đúng.
```

Sau đó mỗi thành viên mở phiên khách hàng thử riêng, gửi một lượt chat và
kiểm tra trả lời/brief/timeline. Thử audio nếu dùng: máy backend phải có
FFmpeg trên PATH và `ASR_MODEL_DIR` hợp lệ. Các lượt chat có thể tốn phí LLM.
Không dùng cùng khách hàng/SĐT fixture khi thử độc lập vì memory dùng chung.
Eval vẫn phải theo môi trường cô lập trong [eval/README](../eval/README.md).

Timeout: kiểm tra máy giữ có ngủ/tắt hay VPN ngắt; 401 qua frontend: kiểm tra
token hai bên; 502: kiểm tra `BACKEND_URL`, firewall và backend; 503 audio:
kiểm tra ASR trên máy giữ. Máy host phải bật và không sleep trong giờ làm.
Đổi code backend cần thống nhất commit rồi restart ngoài lượt chat đang chạy.
Rollback cấu hình frontend: đổi `BACKEND_URL` về backend local rồi restart.

## Trạng thái triển khai

Đây là cấu hình/hướng dẫn, chưa phải bằng chứng triển khai thành công.
Chưa cài/đăng nhập Tailscale, mời thành viên, thay token hoặc mở firewall tự
động. Chỉ xác nhận dùng chung sau khi cả ba máy chạy các bước kiểm chứng trên.
Việc gom pool không bảo đảm hết lỗi connection limit; cần đo DB khi chạy thật.
