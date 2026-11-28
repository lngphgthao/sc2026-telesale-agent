# Style

Hệ thống thiết kế đầy đủ (màu, chữ, bóng, thành phần, nguyên tắc nên/không nên) ở [../../../DESIGN.md](../../../DESIGN.md); định hướng sản phẩm ở [../../../PRODUCT.md](../../../PRODUCT.md). Tài liệu này chỉ nói **style được tổ chức ra sao trong code** và các quy tắc dễ phạm khi sửa.

## Các lớp CSS

| File | Vai trò |
|---|---|
| `src/app/aurora.css` | Nguồn token (`:root` và `:root[data-theme="dark"]`), `@font-face`, nền aurora, các thành phần cũ (`.card`, `.btn`, `.modal`, `.sidebar`…). Được nạp vào `@layer components` |
| `src/app/globals.css` | `@import "tailwindcss"`, khối `@theme` ánh xạ token sang tiện ích Tailwind (`bg-panel`, `text-muted`, `rounded-card`…), CSS dùng chung của workspace |
| `src/features/authentication/portal/portal.css`, `src/features/conversations/customer/customer.css` | CSS của đăng nhập khách và giao diện chat đầy đủ |
| `src/features/storefront/storefront.module.css` | CSS Module cho storefront: khung chat, hình minh họa trang chủ (cần keyframes, pseudo-element) |

Quy ước: **component mới viết bằng tiện ích Tailwind**; chỉ dùng CSS Module khi cần keyframes hoặc pseudo-element; không thêm class vào `aurora.css`. Đây là bộ CSS cũ đang được chuyển dần sang Tailwind.

Tailwind chỉ nhìn thấy token đã khai báo trong `@theme` (`--color-*: initial` xóa bảng màu mặc định), nên màu nằm ngoài hệ thống phải được thêm vào token trước khi dùng.

## Token hay dùng

| Token / tiện ích | Dùng cho |
|---|---|
| `--paper` | Nền trang (dưới lớp aurora) |
| `--panel` / `bg-panel` | Thẻ kính mờ nằm trên nền aurora |
| `--pop` / `bg-pop` | Bề mặt nổi, **vẫn trong suốt** (88%) |
| `--solid` / `bg-solid` | **Nền đặc** cho mọi thứ đè lên nội dung |
| `--grad`, `--grad-pop` | Gradient "đang hoạt động" và gradient điểm nhấn (xem quy tắc Live Line trong DESIGN.md) |
| `--sen` / `--said` | Hồng "lời khách": gạch nền câu khách nói và điểm nhấn |
| `--series-1…5` | Bảng màu biểu đồ, cố định thứ tự, đã kiểm tra mù màu |
| `--glow-a`, `--glow-b` | Màu quầng sáng theo con trỏ |

Mọi màu mới phải khai báo cho **cả hai chủ đề** (`:root` và `:root[data-theme="dark"]`).

## Quy tắc bề mặt

- **Lớp nổi phải đặc.** Modal, command palette, khung chat, header và topbar dính đầu trang, sidebar dính trên mobile dùng `--solid`. Nền trong suốt làm lộ chữ ở lớp dưới (đã gặp ở khung chat và header khi cuộn).
- **Thẻ nằm trên nền aurora** dùng `--panel`: nền mờ, viền sáng `--edge`, vạch sáng phía trên (`--hi`) và bóng chàm (quy tắc "Lit Pane" trong DESIGN.md).
- **Gradient chỉ cho trạng thái đang hoạt động** (mục điều hướng đang chọn, nút chính, bong bóng của trợ lý, gạch chân tab). Không dùng làm trang trí.
- **Màu trạng thái** (xanh ngọc, hổ phách, đỏ) luôn đi kèm biểu tượng và chữ, dùng dạng nền nhạt với chữ `-ink`.
- Tôn trọng `prefers-reduced-motion`: quy tắc toàn cục đã đưa mọi animation về 0, và glow con trỏ tự tắt (`components/ui/cursor-glow.tsx`).

## Font

Tự lưu trong `public/fonts/` (woff2, có bộ ký tự tiếng Việt), khai báo `@font-face` trong `aurora.css` với `font-display: swap`, và `app/layout.tsx` preload 6 file dùng ngay trên màn hình đầu. Be Vietnam Pro (chữ đọc), Bricolage Grotesque (tiêu đề, số). Không dùng chữ nghiêng. Đổi font thì **đổi tên file** vì cache `immutable` 1 năm.

## Lớp nền

`body::before` vẽ năm đốm màu lớn (aurora) và trôi chậm; `body::after` là bầu sao ở chủ đề tối. Lớp này phóng rộng hơn khung nhìn 12vmax mỗi cạnh để cạnh không lộ khi xoay nhẹ. Đổi màu đốm qua `--a1…--a5`.
