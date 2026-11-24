# Báo cáo kiểm toán giao diện (UI Audit)

Ngày lập: 2026-11-24. Nhánh: `fix/graph`. Phạm vi: `frontend/` (Next.js), đối chiếu với router FastAPI trong `backend/src/api/` và `docs/architecture.md`.

## 0. Cách đọc báo cáo này

- **Phương pháp:** đọc mã nguồn, schema, router và i18n. **Chưa chạy ứng dụng, chưa chụp màn hình, chưa chạy lint/build.** Mọi nhận xét về thị giác (độ tương phản, hiệu năng kính mờ, bố cục thực tế) là suy luận từ CSS, cần xác minh trên màn hình thật trước khi sửa.
- **Không sửa gì** trong mã ứng dụng, backend, schema hay dependency. Báo cáo này là file duy nhất được thêm.
- **Nhãn trạng thái:**
  - **Có chạy**: có mã gọi API thật và hiển thị dữ liệu thật (theo mã, chưa chạy thử).
  - **Một phần**: có giao diện nhưng thiếu hành vi cốt lõi.
  - **Chưa có**: chưa có mã giao diện tương ứng, hoặc giao diện cố ý khóa.
- Kết luận về tiến độ M1 phải dựa trên [m1-todo.md](m1-todo.md) và bằng chứng eval, không dựa vào báo cáo này.

## 1. Kiến trúc và công nghệ frontend

| Hạng mục | Hiện trạng |
|---|---|
| Framework | Next.js 16.4.2, React 19.3.0, TypeScript 7.0.2 (App Router) |
| Thư viện UI | Không có (không Tailwind, không shadcn). Chỉ có `react-markdown` + `remark-gfm` để vẽ tin nhắn |
| CSS | Một file [aurora.css](../frontend/src/app/aurora.css) (5.827 dòng) + [globals.css](../frontend/src/app/globals.css) + một CSS module cho Knowledge Gap |
| Dữ liệu | `lib/api-data.tsx`: hook `useApiResource`/`useApiPage`, có cache và polling |
| i18n | Từ điển tự viết `vi.ts` / `en.ts` + `LocaleProvider` |
| Theme | Sáng/tối bằng `data-theme` trên `<html>`, lưu `localStorage` (`sc.theme`) |
| Proxy | `app/api/[...path]/route.ts` chuyển tiếp tới `BACKEND_URL`, gắn `BACKEND_INTERNAL_TOKEN` ở server; trình duyệt không thấy token |
| Kiểm thử | Chỉ có `tests/resample16k.test.mjs`. `package.json` không có script lint/typecheck/test |

Font tự host (Be Vietnam Pro cho nội dung, Bricolage Grotesque cho tiêu đề), có subset tiếng Việt và preload.

## 2. Bản đồ route

| Route | Đối tượng | Nội dung | Trạng thái |
|---|---|---|---|
| `/` | Mọi người | Chọn tài khoản/cổng vào (`AccountChooser`) | Có chạy |
| `/customer`, `/customer/login`, `/customer/guest` | Khách hàng | Đăng nhập theo kênh (Facebook, Zalo, điện thoại) hoặc khách vãng lai; chat | Có chạy |
| `/workspace` | Nhân viên | Tổng quan (KPI, biểu đồ) + màn hình ba cột (hộp thư, hội thoại, ngữ cảnh khách) | Có chạy (chỉ đọc, xem §4) |
| `/customers` | Nhân viên | Danh sách khách + tìm kiếm | Có chạy |
| `/products` | Nhân viên | Danh mục sản phẩm, biến thể, tồn kho | Có chạy |
| `/promotions` | Nhân viên | Khuyến mãi | Có chạy |
| `/policies` | Nhân viên | Chính sách + thẻ Knowledge Gap | Có chạy |
| `/evaluation` | Nhân viên | Chỉ số đánh giá | Một phần (xem §4) |

Ghi chú: các route `/customers`, `/products`, `/promotions`, `/policies`, `/evaluation` đi qua một route động `app/(workspace)/[section]/page.tsx`.

## 3. Hợp đồng API và luồng dữ liệu

### 3.1. Endpoint backend và nơi frontend dùng

| Endpoint | Frontend dùng? | Ghi chú |
|---|---|---|
| `POST /sessions` | Có | `use-chat-stream.ts` mở phiên; gửi `channel`, `identity` (phone/zalo_id/fb_id) |
| `GET /sessions`, `/sessions/stats`, `/sessions/{id}`, `/sessions/{id}/turns` | Có | Hộp thư, KPI, hội thoại |
| `POST /sessions/{id}/turns` | Có | `Accept: text/event-stream` → SSE; ngược lại trả `TurnResult`. `turn_id` là khóa idempotency |
| `POST /sessions/{id}/end` | Có | Gọi từ `api-data.tsx` |
| `GET /customers`, `/customers/{id}`, `/orders`, `/callbacks`, `/memory-events` | Có | Hồ sơ khách, đơn, hẹn gọi lại, dòng thời gian bộ nhớ |
| `GET /products`, `/promotions`, `/policies`, `/policies/{id}` | Có | |
| `GET/POST /knowledge-gaps…` (xem, duyệt) | Có | Thẻ Knowledge Gap ở trang chính sách |
| `POST /transcriptions` (+ `stream-ticket`, WebSocket) | Có | ASR cho cuộc gọi |
| `POST /chat`, `POST /chat/end-session` | Không thấy | Có thể là đường cũ; cần xác nhận trước khi xóa hoặc dùng |
| `/evaluation/status`, `/scenarios`, `/calls` | Không | Dành cho runner eval có token riêng, không thuộc giao diện |
| `/health`, `/health/ready` | Không | Hạ tầng |

### 3.2. Dữ liệu cốt lõi giao diện nhận được

- **`PublicCallBrief`**: `status` (loading/loaded/empty/partial/error), `is_returning`, `customer_name`, `honorific`, `current_need`, `recent_sessions`, `products_advised` (kèm `promo_still_active`), `open_blockers`, `open_questions`, `stale_warnings`, `suggested_next_action`, `latency_ms`.
- **`SessionResponse`**: có `identity_status` (trạng thái nhận diện) và `customer` (tên, `phone_masked`). SĐT đã được che trước khi tới giao diện.
- **`MemoryEvent`**: `layer` (working/episodic/profile), `kind` (turn_saved, fact_set, fact_superseded, fact_deleted, episode_written, order_created, callback_scheduled, handoff_created), `value` và `previous_value`.
- **`TurnItem`**: có `is_handoff` và `latency` (`ttft_ms`, `total_ms`).
- **SSE** trên đường chat khách: sự kiện `call_brief`, `token`, `memory_event`, `response`, `error`.

## 4. Chức năng đã có và chưa có (đối chiếu giao diện)

### 4.1. Đã có (theo mã)

| Chức năng | Vị trí | Ghi chú |
|---|---|---|
| Đăng nhập khách theo kênh + khách vãng lai | `portal/`, `customer-login.tsx` | Danh tính chuyển thành `identity` khi tạo phiên |
| Chat khách theo luồng (SSE) | `use-chat-stream.ts`, `conversation-pane.tsx` | Idempotency theo `turn_id`; có trạng thái lỗi |
| Nhập giọng nói / tải file ghi âm (kênh điện thoại) | `use-streaming-asr.ts`, `resample16k.ts` | Chỉ ở kênh `Phone` |
| Hộp thư phiên + lọc theo trạng thái | `inbox.tsx` | Trạng thái suy ra từ `status`/`outcome`/`has_handoff` |
| Xem hội thoại, đánh dấu lượt chuyển máy | `conversation.tsx` | Chỉ đọc |
| **Call Brief** cho nhân viên | `context-panel.tsx` (`CallBrief`), `conversation.tsx` | Hiển thị cảnh báo lỗi thời, rào cản, KM đã tư vấn; nhắc kiểm tra lại giá |
| Gợi ý trả lời từ `suggested_next_action` | `conversation.tsx` (khu soạn tin) | Dùng được để điền vào ô soạn |
| Dòng thời gian bộ nhớ theo khách | `context-panel.tsx`, `customer-details.tsx` | Phân theo lớp working/episodic/profile |
| Hồ sơ khách, đơn hàng, hẹn gọi lại, phiên trước | `customer-details.tsx` | Mở trong modal |
| Danh mục sản phẩm, KM, chính sách | `view-*.tsx` | Chỉ đọc |
| Duyệt Knowledge Gap (duyệt/từ chối/áp dụng, kiểm tra phiên bản bằng `expected_updated_at`) | `knowledge-gap-card.tsx` | Đây là cơ chế phản hồi → cải tiến vòng 0/1 phía nhân viên |
| Bảng lệnh (Ctrl K), thu gọn sidebar, sáng/tối, vi/en | `command-palette.tsx`, `sidebar.tsx`, `theme.ts` | |
| KPI tổng quan từ `/sessions/stats` | `view-workspace.tsx` | Gồm độ trễ, số lượt chuyển máy, calls-to-close |

### 4.2. Một phần hoặc chưa có

| Chức năng | Trạng thái | Bằng chứng |
|---|---|---|
| **Nhân viên trả lời khách / đổi trạng thái phiên** | Chưa có (khóa có chủ đích) | `vi.ts` (`topbar.aboutBody`): "Các thao tác phía nhân viên như trả lời khách hay đổi trạng thái chưa được kết nối nên đang tạm khóa." Ô soạn tin chỉ có "Xóa" và "Sao chép" ([conversation.tsx](../frontend/src/features/chat/components/conversation.tsx)) |
| **Tiếp nhận handoff (chuyển máy) có hàng đợi, phân công, tiếp nhận** | Chưa có | Chỉ có nhãn "Handoff" và ghi chú trong dòng hội thoại. Không có hành động nhận ca, không có SLA |
| **Phản hồi của khách (👍/👎) gửi về backend** | Chưa có | `conversation-pane.tsx` lưu phiếu bầu trong `useState` cục bộ (`setFeedback`), không gọi API; mất khi tải lại. Backend cũng chưa có endpoint tương ứng |
| **Trang đánh giá (Evaluation)** | Một phần | Chỉ độ trễ từ `/sessions/stats`. RQR/CCR/TSR/HR/WER/CER, so sánh baseline và biểu đồ đều gán `null` cứng và hiện "Chưa đo". Không có đường nối tới báo cáo eval (`runs/`, `eval/`) |
| **Biểu đồ so sánh vòng 0 → vòng 1 (cải tiến sau phản hồi)** | Chưa có | Không có giao diện nào hiển thị số đo trước/sau |
| **Trình xem trace / tool call / MCP** | Chưa có | Không có màn hình nào cho nhân viên thấy tool nào đã gọi, nguồn giá/KM, hay trace graph. Backend có Langfuse nhưng giao diện không liên kết tới |
| **Trạng thái MCP/health hệ thống** | Chưa có | `/health/ready` chưa được dùng |
| **Xác thực nhân viên và phân quyền** | Chưa có | Thanh bên ghi cứng "Nhân viên hỗ trợ / Chăm sóc khách hàng"; `logout` chỉ là nút điều hướng. Mô hình "chọn tài khoản" ở `/` chưa phải đăng nhập thật |
| **Yêu cầu xóa dữ liệu khách** | Chưa có | Không có giao diện (cần cẩn thận: backend cũng chưa khẳng định đã xóa) |
| Kiểm thử tự động giao diện | Gần như chưa có | Một file test duy nhất cho `resample16k` |

Lưu ý nhãn: `topbar.pill` ghi "Dữ liệu thật" và `sidebar.note` ghi "Dữ liệu trực tiếp". Các nhãn này có thể gây hiểu nhầm, vì trang Đánh giá hiện không hiển thị chỉ số thật (xem trên).

## 5. Đường đi của khách quay lại (identity → brief → bộ nhớ) trên giao diện

1. Khách chọn kênh và nhập định danh, giao diện gửi `identity` khi `POST /sessions`.
2. Backend trả `identity_status` và `call_brief`. Giao diện nhân viên hiện thẻ nhận diện (`IDENTITY_TAG_CLASS`): có trạng thái "đã xác minh" và "chưa xác định" kèm cảnh báo hạn chế truy cập.
3. Call Brief được hiển thị trước khi có tin nhắn, và cập nhật theo SSE `call_brief` khi khách chat.
4. Khi khách đổi ý, backend ghi `fact_superseded` (có `previous_value`). Giao diện hiện sự kiện bộ nhớ trong dòng thời gian, nhưng **chưa có cách trình bày rõ "giá trị cũ → giá trị mới"** trong tóm tắt brief (cần xem trực quan để xác nhận).
5. Khi kết thúc phiên, `POST /sessions/{id}/end` ghi episode và fact. Giao diện không báo cho nhân viên biết fact nào đã được ghi (trường `profile_facts_written` có trong schema nhưng chưa thấy giao diện dùng).

## 6. Vấn đề UI/UX hiện tại

### 6.1. Ưu tiên cao (ảnh hưởng nghiệp vụ hoặc độ tin cậy)

1. **Trạng thái "tạm khóa" không rõ ràng với người dùng.** Nhân viên thấy ô soạn tin nhưng chỉ có "Sao chép". Cần phân biệt rõ "gợi ý để bạn tự gửi ở kênh khác" với "gửi cho khách".
2. **Trang Đánh giá có nhiều ô trống** nhưng trông như một dashboard hoàn chỉnh (vòng tròn, biểu đồ cột rỗng). Dễ bị đọc nhầm thành số 0. Ghi chú "Chưa đo" đã đúng tinh thần ([AGENTS.md](../AGENTS.md) §4), nhưng bố cục nên bớt "đầy" khi chưa có dữ liệu.
3. **Thiếu việc cần làm đầu trang:** trang tổng quan mở bằng lời chào theo giờ và biểu đồ, chưa ưu tiên hàng chờ chuyển máy, cuộc gọi cần đóng, cảnh báo giá/KM lỗi thời.
4. **Phản hồi 👍/👎 của khách không được lưu**, nhưng giao diện cho phép bấm, tạo kỳ vọng sai. Hoặc nối API, hoặc ẩn cho đến khi nối.
5. **Hiệu năng và độ ổn định hình ảnh:** nền aurora chuyển động liên tục (`drift`, `twinkle`), `backdrop-filter: blur(22px)` trên 29 chỗ, gồm danh sách dài. Cần đo trên máy yếu (chưa đo).

### 6.2. Ưu tiên trung bình

6. **Màu sắc không thống nhất:** token "Chàm & Sen" khai báo tốt trong `:root`, nhưng mã còn hằng số cứng khác hệ (`#4f6bff`, `#8a5bff`, `#ff5fa2`, `#2db7ff`, `#43e6bd`) ở `view-workspace.tsx`, `portal-frame.tsx` và chú giải biểu đồ.
7. **Một bo góc cho mọi thứ:** `.card` bị khai báo hai lần (`--r-lg` 20px ở dòng ~1209, rồi 26px ở dòng ~4513). Bảng dữ liệu và thẻ KPI cùng bo lớn.
8. **CSS khó bảo trì:** 5,8k dòng trong một file, hai lớp skin chồng nhau, 11 `!important`, 140 khai báo `border-radius`, ít nhất 19 `@keyframes`.
9. **Trợ năng chưa đủ nhất quán (cần kiểm thử thực):** có ~115 thuộc tính `aria-`/`role=` và `prefers-reduced-motion` xuất hiện ở 3 nơi trong CSS, nhưng chưa kiểm tra: tab bên ngữ cảnh (`context-tabs` là `button` không có `role="tab"`/`aria-selected`), bảng và danh sách phiên bằng bàn phím, độ tương phản chữ trên nền kính, kích thước vùng chạm ≥44px, `font-size: 11px` ở ghi chú.
10. **Dòng cứng trong JSX:** màu `#929bb4` nội tuyến ở `conversation.tsx`; chuỗi "Call Brief" không qua i18n.

### 6.3. Ưu tiên thấp

11. Tiêu đề hero ở cổng đăng nhập nhấn nghiêng một cụm ("shop vẫn nhớ"), dấu hiệu quen thuộc của trang sinh tự động.
12. Lời chào theo giờ trên trang tổng quan.
13. Tên tài khoản nhân viên và vai trò đặt cứng trong thanh bên.

## 7. Dấu hiệu "thiết kế do AI sinh" và đánh giá

| Dấu hiệu | Có trong repo? | Nhận xét |
|---|---|---|
| Nền kem + serif + màu đất nung | Không | Palette chàm–sen có định danh riêng |
| Nền tối + một màu nhấn neon | Không (có theme tối, nhưng cùng bảng chàm) | |
| Bố cục báo in, bo góc 0 | Không | |
| **Bộ thẻ SaaS: mọi khối là thẻ bo giống nhau + bóng nhẹ** | **Có** (`card`, `kpi`, `catalog-card`, `eval-stat`, `demo-card`…) | Thiếu phân cấp |
| **Kính mờ và nền sao/aurora làm trang trí** | **Có** | Không phục vụ công việc; tốn hiệu năng |
| **Gradient tím–hồng–xanh** | **Có** (đường chỉ ở cổng, avatar, chú giải biểu đồ) | Lệch khỏi chủ đề tự đặt "một đường chỉ hồng" |
| Nhãn hoa tracked-out trên mọi tiêu đề | Không thấy (grep `uppercase` = 0) | Tốt |
| Nhấn một cụm trong tiêu đề | **Có** (`portal-frame.tsx`, `<em>`) | |
| Chuyển động rải khắp nơi | **Có** (≥19 keyframes) | |

Điểm mạnh nên giữ: font tiếng Việt đầy đủ, token màu có tên bản địa, i18n hai ngôn ngữ, trạng thái tải/lỗi qua `DataStatus`, idempotency khi gửi tin, SĐT được che từ backend, thông báo trung thực "Chưa đo".

## 8. Khuyến nghị (thứ tự đề xuất, chưa thực hiện)

**Nhóm A: không đổi backend**
1. Bỏ `backdrop-filter`, nền sao/aurora trong khu workspace; giữ nền phẳng.
2. Quy mọi màu cứng về token; bỏ gradient tím–hồng–xanh ở biểu đồ và avatar.
3. Phân bậc bo góc (bảng/dòng nhỏ, nút/ô nhập vừa, modal lớn); gộp khai báo `.card` trùng.
4. Đổi trang tổng quan sang "việc cần làm": hàng chờ chuyển máy, cảnh báo KM/giá lỗi thời, phiên chưa đóng. Dữ liệu đã có (`/sessions/stats`, `has_handoff`, `stale_warnings`).
5. Làm rõ trạng thái "chỉ gợi ý, chưa gửi được" ở ô soạn tin; làm trang Đánh giá gọn khi chưa có số đo.
6. Bổ sung ARIA cho tab, kiểm tra bàn phím và `prefers-reduced-motion` cho toàn bộ keyframes; thử với màn hình đọc.

**Nhóm B: cần quyết định/hỏi nhóm trước (đụng API hoặc phạm vi, xem [AGENTS.md](../AGENTS.md) §3)**
7. Lưu phản hồi 👍/👎 của khách (cần endpoint và quy ước lưu).
8. Cho nhân viên trả lời và tiếp nhận handoff (cần API ghi và quy trình).
9. Hiển thị trace/tool/nguồn giá cho nhân viên (cần nguồn dữ liệu phù hợp, tránh lộ giá nhập, giá sàn hay PII khác).
10. Nối trang Đánh giá với kết quả eval thật (chỉ khi run đạt `qualified_for_metrics`, theo quy ước repo).
11. Xác thực nhân viên thật, thay màn "chọn tài khoản".

**Nhóm C: hạ tầng frontend**
12. Thêm script lint/typecheck và kiểm thử ảnh chụp cho các view chính (cần đồng ý vì có thể thêm dependency).
13. Tách `aurora.css` theo thành phần và dọn lớp skin cũ.

## 9. Việc chưa xác minh

- Chưa chạy `npm run build` hay mở ứng dụng; chưa đo FPS, CLS, độ tương phản, thứ tự tab.
- Chưa kiểm tra giao diện ở màn hình hẹp (CSS có breakpoint 850px và 1251px nhưng chưa thử).
- Chưa xác nhận `POST /chat` và `POST /chat/end-session` còn được dùng ở đâu.
- Chưa kiểm tra hành vi theme tối ở từng view.
- Chưa đối chiếu nội dung `en.ts` với `vi.ts` về độ đầy đủ.
