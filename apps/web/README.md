# Vectoriis frontend

Ứng dụng web của Vectoriis: **cửa hàng công khai** (trang chủ, sản phẩm, chính sách, khung chat với trợ lý) và **không gian nhân viên** (tổng quan, khách hàng, sản phẩm, khuyến mãi, chính sách, câu hỏi chưa giải đáp, đánh giá). Next.js cũng đóng vai trò lớp proxy `/api/*` tới backend FastAPI.

Tổng quan toàn hệ thống ở [../../docs/architecture/overview.md](../../docs/architecture/overview.md); backend dùng chung qua Tailscale ở [docs/configuration-and-deployment.md](docs/configuration-and-deployment.md).

## Công nghệ

| | |
|---|---|
| Framework | Next.js 16.4 (App Router, Turbopack), React 19.3 |
| Ngôn ngữ | TypeScript 7 |
| Style | Tailwind CSS 4.3 + CSS cũ của skin Aurora (`src/app/aurora.css`), CSS Modules cho storefront |
| Chat | SSE từ backend, hiển thị Markdown bằng `react-markdown` + `remark-gfm` |
| Yêu cầu | Node.js 20 trở lên (Dockerfile dùng `node:20-alpine`) |

## Chạy local

```powershell
cd apps/web
npm install
copy .env.example .env.local   # điền BACKEND_URL, BACKEND_INTERNAL_TOKEN, STAFF_ACCOUNTS
npm run dev                    # http://localhost:3000
```

| Lệnh | Việc |
|---|---|
| `npm run dev` | Dev server cổng 3000 |
| `npm run build` / `npm start` | Build và chạy bản production |
| `npm run typecheck` | Kiểm tra kiểu (`tsc --noEmit`) |
| `npm test` | Chạy toàn bộ `tests/*.test.mjs`, cần Node.js 22.16.0+ |

Khi đổi tên hoặc xóa route, `tsc` có thể báo lỗi trong `.next/types` vì file sinh tự động còn cũ. Chạy `npm run dev` hoặc `npm run build` một lần, hoặc xóa thư mục `.next`, rồi chạy lại.

## Tạo tài khoản nhân viên

Nhân viên đăng nhập bằng tài khoản khai báo trong biến môi trường `STAFF_ACCOUNTS` (không có bảng người dùng). Mỗi người một dòng, tạo bằng:

```powershell
node scripts/hash-password.mjs lan "Lan Nguyễn" "Trưởng ca"
```

Script hỏi mật khẩu (tối thiểu 10 ký tự, không lưu vào lịch sử shell) rồi in một dòng. Ghép các dòng bằng dấu `;` và đặt vào `STAFF_ACCOUNTS`. Sửa biến này sẽ đăng xuất mọi người. Chi tiết ở [docs/auth-and-api-access.md](docs/auth-and-api-access.md).

## Cấu trúc thư mục

```text
src/
├─ app/
│  ├─ (storefront)/        trang công khai: /, /products, /products/[sku], /policies
│  ├─ (workspace)/staff/   trang nhân viên: /staff và /staff/[section]
│  ├─ chat/                chat toàn trang của khách: /chat, /chat/start, /chat/guest
│  ├─ api/                 proxy tới backend và vé ASR streaming
│  ├─ aurora.css           token, skin Aurora, font (@font-face)
│  └─ globals.css          Tailwind, ánh xạ token sang tiện ích, CSS dùng chung
├─ features/
│  ├─ storefront/          header, khung chat, trang chủ, sản phẩm, chính sách
│  ├─ conversations/       không gian nhân viên (hộp thư, hội thoại), chat của khách (customer/), hooks SSE/ASR
│  ├─ authentication/      đăng nhập nhân viên (xác thực ở lớp Next), đăng nhập khách theo kênh (portal/)
│  ├─ customers/           danh bạ và hồ sơ khách
│  ├─ catalog/             ảnh sản phẩm, view sản phẩm, khuyến mãi, chính sách
│  ├─ knowledge-gaps/      vòng Knowledge Gap
│  └─ evaluation/          trang đánh giá và số liệu eval-summary.json
├─ components/ui/          icons, cursor-glow dùng chung
├─ lib/                    api/ (fetch + cache, quyền /api, proxy backend), i18n, theme
├─ types/api.ts            kiểu dữ liệu viết tay phản chiếu schema backend (chưa sinh từ contracts/openapi.json)
└─ proxy.ts                chặn /staff khi chưa đăng nhập
public/  fonts/ favicon/ products/ (ảnh WebP)
scripts/ hash-password.mjs
tests/   resample16k.test.mjs
docs/    tài liệu của frontend
```

## Tài liệu

| File | Nội dung |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Sơ đồ route, các lớp, luồng dữ liệu, nơi lưu trạng thái |
| [docs/auth-and-api-access.md](docs/auth-and-api-access.md) | Đăng nhập nhân viên, quyền truy cập `/api`, giới hạn đã biết |
| [docs/configuration-and-deployment.md](docs/configuration-and-deployment.md) | Biến môi trường, Docker, HTTPS và cookie, chuyển hướng URL cũ |
| [docs/i18n.md](docs/i18n.md) | Thêm chữ mới, hai ngôn ngữ, các lỗi dễ gặp |
| [docs/styling.md](docs/styling.md) | Token, lớp CSS, quy tắc bề mặt (glass, nền đặc) |
| [docs/product-photos.md](docs/product-photos.md) | Quy cách ảnh sản phẩm và cách thêm ảnh |
| [docs/performance.md](docs/performance.md) | Cách đo, kết quả, việc còn mở |
| [../DESIGN.md](../DESIGN.md), [../PRODUCT.md](../PRODUCT.md) | Hệ thống thiết kế và định hướng sản phẩm |

## Kiểm tra trước khi giao

1. `npm run typecheck` sạch.
2. `npm run build` thành công (Next từ chối build khi phiên bản có lỗ hổng đã công bố; chạy `npm audit` và nâng Next nếu cần).
3. Chạy bản build với backend thật và đi qua: trang chủ, mở khung chat từ một thẻ sản phẩm, đăng nhập nhân viên, `/staff`.
4. `npm test` chạy toàn bộ test trên Node.js 22.16.0+ (CI dùng 22.16.0). Runner dùng cờ `--experimental-strip-types` để đọc các module `.ts` và tự tìm file test trên cả Windows/Linux. Xem [hướng dẫn kiểm thử](../../docs/development/testing.md).
