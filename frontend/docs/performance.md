# Hiệu năng

Mục tiêu: đo trước, sửa điểm nghẽn thật, đo lại. Tài liệu này ghi cách đo, kết quả đợt tối ưu 11/2026 và những việc còn mở.

## Cách đo

Bản **production** (`npm run build` rồi `npm start`) với backend giả có dữ liệu mẫu, Chrome headless điều khiển qua CDP, tải nguội (tắt cache) từng trang. Hồ sơ mobile: CPU chậm 4 lần, mạng 1,6 Mbit/s, độ trễ 150 ms, màn hình 390 × 844. Mỗi trang chạy 3 lần, lấy trung vị, có một lượt khởi động trước để lần đầu không bị phạt oan.

Chỉ số: số request và dung lượng truyền (JS, CSS, font, ảnh), FCP, LCP, CLS, TBT (tổng thời gian tác vụ dài vượt 50 ms), số nút DOM.

Lưu ý khi đọc số:

- Mobile giả lập dao động mạnh giữa các lần chạy (FCP lệch khoảng ±1 s); chỉ tin chênh lệch lớn.
- Chỉ dùng bản production. Dev server chậm hơn hẳn và hay làm trình duyệt headless trả lời trễ.
- Chạy trực tiếp trên máy thật, dùng Lighthouse (`npx lighthouse`) hoặc DevTools nếu cần số chuẩn hóa.

## Kết quả (mobile giả lập)

| Trang | Trước | Sau | Ghi chú |
|---|---|---|---|
| `/` | JS 223 KB, 1 lệnh API, TBT 1820 ms | JS **170 KB**, 0 lệnh API, TBT **360 ms** | Trung vị 3 lần. FCP 3,7 s và 4,2 s nằm trong dao động |
| `/products` | CLS **0,295**, JS 223 KB, 1 lệnh API | CLS **0**, JS 172 KB, 0 lệnh API | Một lần chạy. LCP không so được: trước đó chưa có ảnh thật |
| `/products/[sku]` | CLS 0,295, LCP 12,8 s (tải rồi mới vẽ) | CLS 0,044, LCP 6,2 s (có ảnh) | Một lần chạy |
| `/staff/customers` | JS 238 KB | JS 226 KB | Mỗi màn hình chỉ nạp mã của chính nó |

`/staff` (TBT 2814 ms xuống 1522 ms, FCP 3,8 s xuống 3,2 s) cũng cải thiện nhưng **không quy được cho thay đổi cụ thể nào** (trang này không đổi trong đợt tối ưu); coi là dao động chưa kết luận.

## Đã làm

1. **Danh mục đọc ở server** (`lib/catalog.server.ts`): `/products` và `/products/[sku]` có nội dung ngay trong HTML. Bỏ trạng thái "đang tải" (nguyên nhân CLS 0,295) và một lượt gọi API sau khi hydrate. Backend lỗi thì tự lấy lại ở trình duyệt.
2. **Khung chat nạp theo nhu cầu**: luồng chat, thư viện Markdown và tải danh mục chỉ được nạp khi khách chạm cụm nút liên hệ hoặc mở chat, thay vì nằm trong lần tải đầu của mọi trang storefront (giảm khoảng 50 KB JS và phần lớn TBT ở trang chủ).
3. **Mỗi màn hình nhân viên một chunk**: `staff/[section]` từng import cả 6 màn hình cùng lúc.
4. **Ảnh**: bộ ảnh đầu tiên nạp ngay ở độ ưu tiên cao (ứng viên LCP), phần còn lại lazy; ảnh gốc 90 MB PNG không còn bị đóng gói, thay bằng 1,6 MB WebP.
5. **Dọn code chết**: bỏ `fonts.css` trùng `@font-face`, 21 quy tắc CSS của trang chọn tài khoản cũ, 25 khóa i18n không còn dùng.

## Còn mở

| Việc | Ghi chú |
|---|---|
| Font 265 KB ở trang chủ | Be Vietnam Pro 4 độ đậm × 2–3 bộ ký tự, cộng Playfair Display nghiêng (48 KB) chỉ cho một cụm chữ nhấn. Giảm độ đậm hoặc bỏ serif là quyết định thiết kế |
| Cả hai từ điển vi/en gửi tới trình duyệt | Cần tách theo ngôn ngữ (nạp bản kia khi đổi) |
| CSS toàn cục 138 KB (khoảng 30 KB nén) nạp ở cả storefront | Chứa cả CSS workspace; tách cần chia `aurora.css` theo vùng |
| `/staff` TBT 1,5 s trên mobile giả lập | Là công cụ cho máy tính, ưu tiên thấp; có một lần dọn rác bộ nhớ (MajorGC) dài trong trace, chưa tìm ra nguồn |
| Ảnh 800 px hiển thị ≤ 280 px trong lưới | Sinh bản 400 px và dùng `srcset` |
| Ảnh theo màu chưa dùng | Trang chi tiết có thể đổi ảnh theo màu đã chọn |
