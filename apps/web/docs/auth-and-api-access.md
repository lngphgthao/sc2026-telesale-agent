# Đăng nhập nhân viên và quyền truy cập `/api`

Backend chưa xác thực nhân viên. Mọi kiểm soát ở đây nằm ở **lớp Next.js** (proxy, server action, route handler); ai gọi thẳng backend bằng `BACKEND_INTERNAL_TOKEN` vẫn không bị chặn. Phần "Giới hạn đã biết" liệt kê việc còn thiếu.

## Đăng nhập nhân viên

Mã nguồn: `src/features/authentication/` (`auth.ts`, `actions.ts`, `components/staff-login-modal.tsx`) và `src/proxy.ts`.

| | |
|---|---|
| Nguồn tài khoản | Biến môi trường `STAFF_ACCOUNTS`, mỗi tài khoản cách nhau `;`: `tên-đăng-nhập\|Tên hiển thị\|Vai trò\|salt-hex:hash-hex` |
| Mật khẩu | scrypt (salt 16 byte, hash 64 byte); so sánh bằng `timingSafeEqual`; tính hash cả khi tên không tồn tại; đăng nhập sai chờ thêm 600 ms |
| Phiên | Cookie `sc.staff` = `base64url(tên.hạn).chữ-ký`, ký HMAC-SHA256, `HttpOnly`, `SameSite=Lax`, hiệu lực 30 ngày |
| Khóa ký | Dẫn xuất từ chính `STAFF_ACCOUNTS` (HMAC của các hash), không có biến bí mật riêng |
| Chuyển hướng sau đăng nhập | Tham số `next`, chỉ nhận đường dẫn cùng site (`safeNext` chặn `//evil.com`); mặc định `/staff` |

Hệ quả của khóa ký dẫn xuất từ danh sách tài khoản: **sửa `STAFF_ACCOUNTS` (thêm người, đổi mật khẩu) làm mọi cookie cũ mất hiệu lực**, tức mọi người phải đăng nhập lại. Đây cũng là cách thu hồi duy nhất hiện có.

### Thêm hoặc đổi tài khoản

```powershell
node scripts/hash-password.mjs <tên-đăng-nhập> "<Tên hiển thị>" "<Vai trò>"
```

Nhập mật khẩu (từ 10 ký tự) khi được hỏi, rồi dán dòng in ra vào `STAFF_ACCOUNTS` (cách dòng cũ bằng `;`) trong `.env.local` hoặc biến môi trường của container, và khởi động lại. Không bao giờ commit giá trị này; `.env.local` đã nằm trong `.gitignore` và `.dockerignore`.

### Luồng

1. `src/proxy.ts` chạy cho `/staff` và `/staff/*`: cookie hợp lệ thì cho qua, không thì chuyển về `/?signin=staff&next=<trang>` và xóa cookie hỏng.
2. Trang chủ mở modal đăng nhập khi thấy `signin=staff`, rồi xóa tham số khỏi thanh địa chỉ.
3. Server action `signIn` kiểm tra mật khẩu, đặt cookie và chuyển hướng.
4. `signOut` xóa cookie và về `/`.

## Quyền truy cập `/api/*`

Quy tắc ở `src/lib/api/api-access.ts`, áp dụng trong `src/app/api/[...path]/route.ts`.

| Người gọi | Được phép |
|---|---|
| Nhân viên đã đăng nhập | Mọi route |
| Khách (không có phiên nhân viên) | `GET` sản phẩm, khuyến mãi, chính sách (chỉ tài liệu `visibility = customer`) |
| | `POST /sessions` để mở phiên chat; `POST /transcriptions` để nhận dạng giọng nói |
| | Đọc, gửi lượt và kết thúc **đúng các phiên chính mình đã mở**; đọc hồ sơ và bộ nhớ của khách thuộc các phiên đó |
| Khác | `401` (không được phép) hoặc `404` (không phải phiên/khách của họ) |

Cơ chế: khi khách mở phiên thành công, proxy ghi `id phiên → id khách` vào cookie `sc.chat` (ký HMAC, `HttpOnly`, `Path=/api`, 7 ngày, tối đa 8 phiên gần nhất). Các lần gọi sau được đối chiếu với cookie này. Khóa ký của `sc.chat` dẫn xuất từ `BACKEND_INTERNAL_TOKEN` và `STAFF_ACCOUNTS`; nếu cả hai trống thì dùng khóa ngẫu nhiên mỗi tiến trình (cookie mất hiệu lực khi khởi động lại). **Chạy nhiều bản Next phía sau một bộ cân bằng tải thì phải đặt `BACKEND_INTERNAL_TOKEN` giống nhau** để các bản đọc được cookie của nhau.

Tài liệu chính sách dạng `agent` (playbook telesale, changelog) bị lọc khỏi mọi phản hồi cho khách ở proxy, ngoài việc backend đã không trả tài liệu `internal`.

Thêm route công khai mới gọi `/api` thì phải thêm quy tắc vào `customerAccess`, nếu không khách nhận 401.

## Cờ `Secure` của cookie

Cả hai cookie chỉ có cờ `Secure` khi yêu cầu đến qua HTTPS (đọc `X-Forwarded-Proto`, hoặc `Origin`); xem `src/lib/secure-cookie.ts`. Lý do: trình duyệt âm thầm bỏ cookie `Secure` nhận qua HTTP thường (ví dụ địa chỉ Tailscale `http://100.x.y.z:3000`), khiến đăng nhập nhân viên và chat của khách hỏng dù server vẫn trả 200. Đặt Next sau một proxy HTTPS thì nhớ chuyển tiếp `X-Forwarded-Proto`.

## Giới hạn đã biết

- Backend không xác thực nhân viên; ai biết địa chỉ backend và có token đều gọi được mọi API. Muốn đóng hẳn cần bảng tài khoản hoặc IdP ở backend, đăng nhập ở backend và phân quyền theo vai trò trên các router của nhân viên (thay đổi API, cần nhóm thống nhất).
- Khách tự khai số điện thoại hay ID khi mở phiên; ai gõ số của người khác sẽ thấy bộ nhớ của người đó. Cần OTP hoặc xác minh ở backend.
- Chưa có giới hạn tần suất đăng nhập (chỉ chậm 600 ms mỗi lần sai), chưa có khóa tài khoản.
- Vai trò chỉ để hiển thị; chưa có phân quyền theo vai trò.
- Phiên 30 ngày cố định, không thu hồi từng người.
- Nhật ký "ai làm gì" chưa có; người duyệt Knowledge Gap chưa lấy tên từ tài khoản đang đăng nhập.
