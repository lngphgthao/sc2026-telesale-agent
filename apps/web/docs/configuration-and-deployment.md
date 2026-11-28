# Cấu hình và triển khai

## Biến môi trường

Chỉ server Next đọc các biến này; không đặt tiền tố `NEXT_PUBLIC_` (sẽ lộ ra trình duyệt). Mẫu ở `.env.example`; `.env*` không vào git và không vào Docker image.

| Biến | Bắt buộc | Mặc định | Ý nghĩa |
|---|---|---|---|
| `BACKEND_URL` | Có (khi backend không ở máy này) | `http://127.0.0.1:8000` | Địa chỉ FastAPI. Trong Docker Compose là `http://backend:8000`; backend chung qua Tailscale là `http://100.x.y.z:8000` ([shared-backend.md](../../../README.md#docker)) |
| `BACKEND_INTERNAL_TOKEN` | Có (khi backend bật token) | trống | Proxy gửi kèm header `X-Internal-Token`. Phải khớp `.env` của máy giữ backend. Khi chạy nhiều bản Next, đặt giống nhau ở mọi bản |
| `STAFF_ACCOUNTS` | Có (để nhân viên đăng nhập) | trống | Danh sách tài khoản nhân viên đã băm; xem [auth-and-api-access.md](auth-and-api-access.md). Trống nghĩa là không ai đăng nhập được, modal báo "chưa cấu hình" |
| `ASR_PUBLIC_WS_URL` | Không | suy ra từ `BACKEND_URL` | Địa chỉ WebSocket nhận dạng giọng nói mà **trình duyệt** mở. Chỉ cần khi trình duyệt không tới được backend theo địa chỉ `BACKEND_URL` |

## Docker

`Dockerfile` ba tầng (`node:20-alpine`): cài phụ thuộc, build `output: "standalone"`, rồi chạy `node server.js` bằng người dùng không phải root. Runner chỉ nhận `.next/standalone`, `.next/static` và `public/`.

- **Ảnh sản phẩm:** chỉ WebP trong `public/products` được đưa vào image. PNG/JPG gốc bị `.gitignore` và `.dockerignore` loại ([product-photos.md](product-photos.md)).
- **Thư mục không vào image:** `docs/`, `tests/`, `scripts/` (xem `.dockerignore`).
- **Docker Compose** ([compose.yaml](../../../compose.yaml)): service `frontend` nhận `BACKEND_URL`, `BACKEND_INTERNAL_TOKEN` và `STAFF_ACCOUNTS` từ `.env` ở thư mục gốc repo.

Build riêng frontend khi đổi mã nguồn; log chi tiết giúp phân biệt tải thư viện với compile Next.js:

```powershell
docker compose --progress plain build frontend
docker compose up -d --no-build frontend
```

Dockerfile giữ cache tải npm bằng BuildKit, kể cả khi lần cài trước bị ngắt. Lần build đầu vẫn cần tải thư viện; các lần sau ưu tiên gói đã cache. Không dùng `--no-cache` hoặc xóa build cache khi chỉ muốn khởi động lại. Nếu mã nguồn chưa đổi, dùng `docker compose up -d --no-build frontend`.

Nếu chờ lâu ở `npm ci`, xem dòng `npm http fetch` và lỗi mạng trong log. Nếu build xong nhưng frontend chưa lên, chạy `docker compose ps -a` và `docker compose logs --tail=100 backend`: Compose đợi backend healthy trước khi chạy frontend. Backend tải model hoặc healthcheck timeout cần được kiểm tra riêng. Healthcheck backend chạy mỗi 30 giây, cho phép tối đa 20 giây mỗi lần để chịu được tải build trên máy local.

Dùng Compose với `STAFF_ACCOUNTS` thì giá trị chứa ký tự `|`, `:` và `;`. Đặt trong `.env` không cần dấu nháy; nếu dùng shell, đặt trong dấu nháy đơn.

## HTTPS và cookie

Cờ `Secure` của cookie đăng nhập nhân viên và cookie chat của khách được bật theo giao thức thực của yêu cầu, không theo `NODE_ENV` ([auth-and-api-access.md](auth-and-api-access.md#cờ-secure-của-cookie)). Hệ quả:

- Truy cập qua `http://localhost` hoặc Tailscale `http://100.x.y.z:3000`: chạy được, cookie không có `Secure`.
- Đặt sau proxy HTTPS (nginx, Caddy, Cloudflare): proxy phải gửi `X-Forwarded-Proto: https` thì cookie mới có `Secure`.

## Phiên bản Next.js

Next từ chối build khi phiên bản đang dùng có lỗ hổng đã công bố (`SecurityFatalError`). Trước khi build hoặc deploy, chạy `npm audit`; nếu báo `next`, nâng lên bản vá cùng dòng (`npm install next@<bản> --save-exact`) rồi khởi động lại dev server để nó nạp bản mới.

## Bộ nhớ đệm

| Gì | Chính sách |
|---|---|
| `/fonts/*` | `Cache-Control: public, max-age=31536000, immutable` (cấu hình trong `next.config.ts`; đổi font thì **đổi tên file**) |
| Danh mục sản phẩm đọc ở server | Next cache 5 phút (`revalidate: 300`) |
| Phản hồi `/api` | Không cache ở proxy; `knowledge-gaps` có `no-store` |
| Cache dữ liệu ở trình duyệt | Trong bộ nhớ, theo URL, xem `lib/api/api-data.tsx` |

## Chuyển hướng URL cũ

Khai báo trong `next.config.ts` (`redirects()`, tạm thời 307) để đường dẫn đã lưu hoặc đã chia sẻ vẫn chạy.

| URL cũ | Chuyển tới |
|---|---|
| `/san-pham?nhom=gia-dung` / `me-be` / `thoi-trang` | `/products?category=home-appliances` / `mother-baby` / `fashion` |
| `/san-pham`, `/shop` | `/products` |
| `/chinh-sach` | `/policies` |
| `/customer`, `/customer/login`, `/customer/guest` | `/chat`, `/chat/start`, `/chat/guest` |
| `/workspace` | `/staff` |
| `/customers`, `/promotions`, `/knowledge-gaps`, `/evaluation` | `/staff/customers`, `/staff/promotions`, `/staff/knowledge-gaps`, `/staff/evaluation` |
| `/staff/login` | `/?signin=staff` |

Không chuyển hướng được `/products` và `/policies` cũ (trang nhân viên) vì hai đường dẫn này nay là trang khách: ai lưu bookmark cũ sẽ vào trang khách và phải vào lại qua `/staff/...`. Có thể gỡ khối `redirects()` khi không còn ai dùng link cũ.
