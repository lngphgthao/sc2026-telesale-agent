# Kiến trúc frontend

## Ba lớp

```text
Trình duyệt ──► Trang Next.js ──► /api/[...path] (proxy, kiểm tra quyền) ──► FastAPI
   khách            storefront, chat                  gắn X-Internal-Token
   nhân viên        /staff (có đăng nhập)             chuyển tiếp SSE
```

1. **Storefront** (công khai): trang chủ, sản phẩm, chính sách và khung chat nổi. Một vỏ chung `StorefrontShell` lo header, cụm nút liên hệ, modal đăng nhập nhân viên và khung chat.
2. **Không gian nhân viên** (`/staff`): chỉ vào được khi có cookie đăng nhập hợp lệ. Cổng chặn nằm ở `src/proxy.ts`.
3. **Proxy `/api`**: trình duyệt không bao giờ thấy `BACKEND_INTERNAL_TOKEN`. Proxy còn quyết định ai được gọi route nào ([auth-and-api-access.md](auth-and-api-access.md)).

## Sơ đồ route

| Route | Ai | Nội dung |
|---|---|---|
| `/` | Mọi người | Trang chủ: minh họa trí nhớ nhiều kênh, 3 bước, ba ngành hàng |
| `/products` | Mọi người | Danh mục; lọc bằng `?category=home-appliances` / `mother-baby` / `fashion` |
| `/products/[sku]` | Mọi người | Chi tiết: ảnh, giá, tồn kho, bảo hành, phiên bản, sản phẩm cùng nhóm |
| `/policies` | Mọi người | Chính sách dành cho khách, neo `#returns` `#warranty` `#delivery` `#promotions` `#opening-hours` |
| `/chat` | Khách | Chat toàn trang (panel tư vấn và bộ nhớ); không có phiên thì về `/chat/start` |
| `/chat/start` | Khách | Chọn kênh và nhập ID (đường dự phòng); `?channel=Zalo\|Facebook\|Phone` |
| `/chat/guest` | Khách | Vào chat không cần thông tin |
| `/staff` | Nhân viên | Tổng quan (4 chỉ số, hàng chờ chuyển máy, phân bổ theo kênh) và màn hình ba cột |
| `/staff/customers` `…/products` `…/promotions` `…/policies` `…/knowledge-gaps` `…/evaluation` | Nhân viên | Các màn hình quản lý, đi qua `app/(workspace)/staff/[section]` |
| `/api/[...path]` | Cả hai | Proxy tới backend |
| `/api/transcriptions/stream-ticket` | Khách | Vé ngắn hạn để mở WebSocket nhận dạng giọng nói |

Đăng nhập nhân viên là **modal**, không có trang riêng. Truy cập `/staff/...` khi chưa đăng nhập sẽ chuyển về `/?signin=staff&next=/staff/...` và mở modal; đăng nhập xong quay lại đúng trang đã định.

URL cũ (`/san-pham`, `/chinh-sach`, `/customer…`, `/workspace`, `/customers`…) được chuyển hướng trong `next.config.ts`, xem [configuration-and-deployment.md](configuration-and-deployment.md#chuyển-hướng-url-cũ).

## Luồng dữ liệu

| Cơ chế | Dùng cho | Ghi chú |
|---|---|---|
| Đọc ở server (`lib/api/catalog.server.ts`) | `/products`, `/products/[sku]` | Danh mục nằm sẵn trong HTML, không có trạng thái "đang tải" nên không xê dịch bố cục. Next cache phản hồi 5 phút. Backend lỗi thì trả `null` và view tự lấy lại ở trình duyệt |
| `useApiResource` / `useApiPage` (`lib/api/api-data.tsx`) | Mọi view nhân viên | Cache theo URL trong bộ nhớ, tùy chọn polling (`pollMs`), `reload()` |
| `useChatStream` (`hooks/use-chat-stream.ts`) | Khung chat và `/chat` | Mở phiên, gửi lượt qua SSE, khôi phục phiên từ `sessionStorage`, kết thúc phiên |
| `WorkspaceProvider` (`features/conversations/components/workspace-provider.tsx`) | `/staff` | Phiên đang chọn, bộ lọc, modal, toast, `refreshKey` để các danh sách tải lại sau khi ghi |

Kiểu dữ liệu trong `src/types/api.ts` phản chiếu schema backend (`apps/api/src/vectoriis/api/schemas.py`); đổi schema thì sửa cả hai nơi.

## Khung chat của storefront

`features/storefront/chat-drawer.tsx` là panel bên phải (toàn màn hình trên điện thoại). Bước đầu chỉ hỏi một ô theo kênh (Zalo ID, Facebook ID hoặc số điện thoại; web chat không cần), sau đó chạy chat thật bằng `useChatStream`, cùng phiên với `/chat` nên nút "Mở rộng" tiếp tục đúng cuộc trò chuyện.

Mã của khung chat (luồng chat, Markdown, tải danh mục) **không nằm trong lần tải đầu**: nó được nạp khi khách chạm vào cụm nút liên hệ và được mount lần đầu khi mở chat (`storefront-shell.tsx`). Thu nhỏ khung không hủy phiên; tin trả lời đến lúc thu nhỏ hiện thành số trên nút chat.

## Nơi lưu trạng thái

| Nơi | Khóa | Nội dung |
|---|---|---|
| Cookie (HttpOnly) | `sc.staff` | Phiên nhân viên, 30 ngày |
| Cookie (HttpOnly, `Path=/api`) | `sc.chat` | Các phiên chat khách này đã mở, 7 ngày |
| Cookie | `sc.locale` | Ngôn ngữ (`vi`/`en`), để server render đúng ngôn ngữ |
| `localStorage` | `sc.theme`, `sc.context` | Giao diện sáng/tối; cột ngữ cảnh khách mở hay đóng |
| `sessionStorage` | `sc2026.customerSession`, `sc2026-session:<phạm vi>` | Kênh và ID khách; phiên chat đang chạy |

## Thêm một trang

- **Trang khách:** tạo `app/(storefront)/<tên>/page.tsx` (vỏ chung tự áp dụng), thêm vào `NAV` trong `storefront-shell.tsx` và chữ trong `i18n`.
- **Màn hình nhân viên:** thêm một dòng vào `SECTION_VIEWS` ở `app/(workspace)/staff/[section]/page.tsx` (mỗi màn hình được nạp riêng), mục điều hướng ở `sidebar.tsx`, khóa trong `ViewKey` và `SECTION_VIEWS` của `workspace-provider.tsx`. Proxy đã chặn cả nhánh `/staff`.
- **Route công khai mới gọi `/api`:** phải thêm quy tắc ở `lib/api/api-access.ts`, nếu không khách nhận 401.
