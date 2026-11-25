# Kế hoạch làm lại giao diện theo từng giai đoạn

Ngày lập: 2026-11-24. Trạng thái: **đề xuất, chưa triển khai.** Không có mã ứng dụng nào được sửa khi viết tài liệu này.

> **Cập nhật 2026-11-25:** nhóm chọn hướng **lai**: giữ khung Aurora, đưa ba khoảnh khắc bộ nhớ của Living Archive vào trước (Call Brief tự ghép khi mở phiên, mỗi sự thật được tô và trích nguồn phiên/lượt, gạch ngang khi khách đổi ý; ghi chú "vừa ghi nhớ" trên trang khách). Một phần giai đoạn 5, 6 và 8 đã làm; xem bảng trạng thái ở đầu [UI_AUDIT.md](UI_AUDIT.md) và mục *Memory Moments* trong [DESIGN.md](../../DESIGN.md).

Đọc cùng: [DESIGN.md](../DESIGN.md) (hệ thiết kế đích), [UI_AUDIT.md](UI_AUDIT.md) (hiện trạng và danh sách chức năng đã có/chưa có), [AGENTS.md](../AGENTS.md) (quy tắc làm việc), [architecture.md](architecture.md).

## 0. Nguyên tắc và giới hạn

- **Giữ nguyên** chức năng, hợp đồng API, luồng SSE, i18n vi/en, theme sáng/tối và các bảo vệ riêng tư (che SĐT, không lộ giá nhập/giá sàn). Đợt này chỉ đổi cách trình bày.
- **Không thêm dependency** (Tailwind, shadcn/ui, thư viện biểu đồ, thư viện hoạt họa) khi chưa được nhóm đồng ý. Mọi bước dưới đây làm được bằng CSS và SVG thuần trong repo hiện có.
- **Không mô phỏng** tính năng chưa có bằng dữ liệu giả: không bịa số đánh giá, nhật ký trace, thao tác của nhân viên hay năng lực backend. Phần cần backend nằm ở nhóm B (mục 3), tách khỏi nhóm A.
- **Quy ước nhóm** ([AGENTS.md](../AGENTS.md) §2): mỗi giai đoạn là một PR nhỏ, có ít nhất một thành viên khác review, không kèm refactor ngoài phạm vi. Báo nhóm trước khi sửa file của người khác đang làm. Nhánh, commit, push và merge do thành viên tự thực hiện.
- Mô tả PR bằng tiếng Việt; nêu lệnh kiểm tra đã chạy, phần chưa kiểm tra và rủi ro còn lại.

### Điều chưa xác minh khi lập kế hoạch

- **Chưa chụp được giao diện với dữ liệu thật.** Lần chụp thị giác chạy `npm run dev` nhưng backend không chạy, nên chưa thấy hộp thư, hội thoại, Call Brief và Memory Timeline có dữ liệu ([DESIGN.md](../DESIGN.md) mục 0). Mỗi giai đoạn phải chụp lại ảnh **trước và sau** với backend chạy và dữ liệu mẫu hợp lệ trước khi coi là xong.
- Ảnh mobile 390px chưa hợp lệ (Edge headless không thu cửa sổ hẹp hơn khoảng 500px; ảnh iframe chụp giữa lúc hoạt họa). Cần chụp bằng công cụ thiết bị ảo thật hoặc trình duyệt người dùng.
- Chưa kiểm tra theme tối, bàn phím, trình đọc màn hình, hiệu năng của giao diện hiện tại.
- `frontend/package.json` **không có script lint/typecheck/test** (chỉ `dev`, `build`, `start`); chỉ có một file test (`tests/resample16k.test.mjs`). Không báo "đã chạy lint" khi không có lệnh đó.
- `frontend/AGENTS.md` yêu cầu đọc tài liệu Next.js trong `node_modules/next/dist/docs/` trước khi sửa mã, vì phiên bản này có thay đổi so với kiến thức thông thường. Việc này là bước đầu của Giai đoạn 0.

## 1. Bản đồ route và thành phần

| Route                                      | Thành phần chính (trong `frontend/src`)                                                                                                                | Chế độ thiết kế  |
| ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------- |
| `/`                                        | `features/portal/components/account-chooser.tsx`, `portal-frame.tsx`                                                                                   | Công khai        |
| `/customer/login`                          | `features/portal/components/customer-login.tsx`, `portal-frame.tsx`, `channels.ts`                                                                     | Công khai        |
| `/customer/guest`, `/customer`             | `features/customer/components/customer-experience.tsx`, `conversation-pane.tsx`, `advice-panel.tsx`, hook `use-chat-stream.ts`, `use-streaming-asr.ts` | Công khai (chat) |
| `/workspace`                               | `app/(workspace)/layout.tsx`, `view-workspace.tsx`, `sidebar.tsx`, `chrome.tsx`, `workspace-provider.tsx`, `command-palette.tsx`                       | Vận hành         |
| (trong `/workspace`) hộp thư               | `inbox.tsx`                                                                                                                                            | Vận hành         |
| (trong `/workspace`) hội thoại             | `conversation.tsx`, `message-markdown.tsx`                                                                                                             | Vận hành         |
| (trong `/workspace`) Call Brief + ngữ cảnh | `context-panel.tsx` (`CallBrief`), `customer-details.tsx`                                                                                              | Vận hành         |
| (trong `/workspace`) Memory Timeline       | `context-panel.tsx` (tab Bộ nhớ), `customer-details.tsx`                                                                                               | Vận hành         |
| `/customers`                               | `view-customers.tsx`                                                                                                                                   | Vận hành         |
| `/products`, `/promotions`                 | `view-products.tsx`, `view-promotions.tsx`                                                                                                             | Vận hành         |
| `/policies`                                | `view-policies.tsx`, `knowledge-gap-card.tsx` (+ `.module.css`)                                                                                        | Vận hành         |
| `/evaluation`                              | `view-evaluation.tsx`                                                                                                                                  | Vận hành         |
| Toàn cục                                   | `app/aurora.css` (5.827 dòng), `app/globals.css`, `app/layout.tsx`, `lib/icons.tsx`, `lib/theme.ts`, `lib/i18n/{vi,en}.ts`                             |                  |

## 2. Nhóm A: cải tiến chỉ ở frontend

Thứ tự theo yêu cầu ưu tiên: AccountChooser, cổng khách, Agent Workspace, Call Brief, Memory Timeline. Giai đoạn 1 (nền móng) đứng trước vì mọi giai đoạn sau dựa trên token.

Cỡ ước lượng: **S** (một PR nhỏ, vài file), **M** (một PR vừa), **L** (nên tách nhiều PR). Đây là cỡ tương đối, không phải số giờ đã đo.

### Giai đoạn 0: Chuẩn bị và đường cơ sở (S)

**Mục tiêu:** có cách so sánh trước/sau và biết chắc mình đang đổi cái gì.

- Đọc tài liệu Next.js bắt buộc trong `node_modules/next/dist/docs/` (xem `frontend/AGENTS.md`).
- Chạy `npm run build` để có đường cơ sở build; ghi lại kết quả.
- Chạy backend + dữ liệu mẫu, chụp ảnh **đường cơ sở** ở 1440×900 và thiết bị 390px thật, **cả hai theme**, cho các route ở mục 1, kể cả hộp thư có dữ liệu, hội thoại, Call Brief, Memory Timeline, trạng thái lỗi.
- Liệt kê màu cứng ngoài token trong JSX/CSS (`#4f6bff`, `#8a5bff`, `#ff5fa2`, `#2db7ff`, `#43e6bd`, `#929bb4`, …) để theo dõi ở Giai đoạn 1.
- Chốt các câu hỏi mở ở mục 5 với nhóm.

**Xong khi:** có bộ ảnh đường cơ sở được lưu ngoài repo hoặc trong thư mục không bị commit; có danh sách màu cứng.

### Giai đoạn 1: Token và dọn lớp trang trí (M)

**Mục tiêu:** đưa giá trị token về [DESIGN.md](../DESIGN.md) mục 2 và gỡ lớp trang trí **mà không đổi cấu trúc DOM**.

Việc làm (`app/aurora.css`, `app/globals.css`):

1. **Giữ tên token cũ, đổi giá trị** (`--paper`, `--panel`, `--ink`, `--muted`, `--faint`, `--line`, `--cham-*`, `--sen*`) để không phải sửa hàng trăm selector. Thêm `--raised`, `--ink-3` nếu cần.
2. **Sửa tương phản đã tính được:** `--faint` (3,16:1 → ≥4,5:1), `#929bb4` nội tuyến ở `conversation.tsx` (2,77:1), nút chính theme tối (4,32:1 → `#4a57e8`), chữ sen chuyển sang `sen-ink`.
3. **Gỡ:** nền aurora và sao (`twinkle`, `drift`), `backdrop-filter` (29 chỗ), gradient trang trí, bóng màu, viền sáng bên trong.
4. **Bo góc phân bậc:** `xs 4`, `sm 6`, `md 8`, `lg 12`. Gộp hai khai báo `.card` (20px và 26px). Bảng/hàng không bo.
5. **Theme tối đặc:** thay panel `rgba(...)` bằng màu đặc.
6. **Bỏ màu kênh riêng** (năm màu trong `view-workspace.tsx`) và màu gradient ở avatar, biểu đồ.
7. Giữ nguyên `@font-face` và preload (Be Vietnam Pro, Bricolage Grotesque).

Rủi ro: `aurora.css` có hai lớp skin chồng nhau và 11 `!important`; sửa một selector có thể làm hỏng chỗ khác. Làm từng cụm (token → nền → thẻ → thanh bên) và chụp lại sau mỗi cụm.

**Xong khi:** `npm run build` qua; ảnh sau so với ảnh đường cơ sở đúng ý đồ ở cả hai theme; không còn `backdrop-filter` trong vùng vận hành; số bậc bo góc ≤4.

### Giai đoạn 2: AccountChooser và cổng công khai (M)

**Phạm vi:** `/`, `/customer/login`, `/customer/guest`. File: `account-chooser.tsx`, `portal-frame.tsx`, `customer-login.tsx`, `lib/i18n/{vi,en}.ts` (chỉ chuỗi tiêu đề hero), phần CSS portal.

**Mục tiêu:** trang công khai có bản sắc riêng và là nơi duy nhất được biểu cảm, **không còn là aurora và kính**.

- Nền giấy phẳng + vùng "vải chàm" đặc cho cảnh kể chuyện (có thể có nền dệt rất nhẹ). Bỏ vệt pastel, cầu 3D, vòng cung, tấm sọc kính.
- **Giữ và làm thật rõ cảnh "đường chỉ"** (ba thẻ tin nhắn nối nhau, kết thúc ở "Call Brief đã sẵn sàng"). Đây là khoảnh khắc duy nhất được hoạt họa: đường chỉ vẽ dần **một lần** khi tải trang. Nội dung các thẻ lấy từ i18n hiện có; không thêm trích dẫn khách hay số liệu mới.
- Tiêu đề hero: một câu, một kiểu chữ Bricolage, canh trái, không nhấn nghiêng một cụm, không chữ serif thứ ba, không chữ gradient.
- Khung chọn tài khoản: một cột đặc (không tấm kính bo lớn); hai lựa chọn (quản trị, khách hàng) là hai hàng có nhãn, nút nói đúng việc, không mũi tên "→".
- Đăng nhập tư vấn: nhóm chọn kênh với biểu tượng thật + nhãn; nhãn luôn hiện trên ô; lỗi dưới từng ô; trạng thái nút "Tiếp tục" bị khóa cần kèm lý do (đang thiếu trường nào).
- `/customer/guest`: **thêm lối ra cho trạng thái lỗi/hết thời gian.** Hiện (khi backend không chạy) chỉ thấy "Đang mở phiên tư vấn…" không có hành động tiếp theo.
- Mobile: tiêu đề → hành động → cảnh kể chuyện; sửa chỗ nút VI/EN đè lên tiêu đề (cần xác minh trên thiết bị thật trước).
- Nhãn "Bản demo · Không xác thực tài khoản, không gửi dữ liệu ra ngoài" giữ, vì đúng sự thật; không đổi thành lời khẳng định bảo mật mạnh hơn.

**Xong khi:** ảnh 1440 và 390 ở cả hai theme; tab bàn phím đi hết trang; `prefers-reduced-motion` tắt đường chỉ vẽ dần; i18n vi/en đều không vỡ bố cục.

### Giai đoạn 3: Chat của khách (M)

**Phạm vi:** `customer-experience.tsx`, `conversation-pane.tsx`, `advice-panel.tsx`; **không sửa** `use-chat-stream.ts` và `use-streaming-asr.ts` (logic SSE và ASR giữ nguyên).

- Áp token và bo góc mới cho khung chat; tin khách/trợ lý là khối phẳng viền mảnh.
- Giữ nguyên các trạng thái hiện có: đang kết nối, `startError`, phiên đã kết thúc, tin lỗi.
- **Ẩn nút 👍/👎 cho đến khi có API lưu** (hiện chỉ lưu `useState` cục bộ, mất khi tải lại, tạo kỳ vọng sai). Đây là thay đổi hành vi hiển thị nhỏ; cần nhóm đồng ý (mục 5).
- Kênh điện thoại: giữ tải file ghi âm và ASR; trạng thái "đang phiên âm" có chữ rõ.
- `advice-panel.tsx`: giá/KM chỉ từ dữ liệu tool như hiện nay; không tự tính ở giao diện.

**Xong khi:** gửi/nhận tin, streaming, kết thúc phiên, lỗi và tải file vẫn hoạt động như trước (kiểm thủ công với backend chạy, ghi rõ ca đã thử).

### Giai đoạn 4: Khung Agent Workspace và hộp thư (L, tách PR)

**Phạm vi:** `(workspace)/layout.tsx`, `sidebar.tsx`, `chrome.tsx`, `workspace-provider.tsx`, `command-palette.tsx`, `inbox.tsx`, `conversation.tsx`, phần CSS khung.

Tách thành các PR:

- **4a. Khung:** sidebar đặc sát mép (232px / 56px thu gọn), topbar 48px một hàng, sửa chỗ breadcrumb bị nút đè ở mobile, điều hướng dưới ở <960px. Giữ Ctrl K. Mục chọn: vạch trái chàm, không gradient. Tên "Nhân viên hỗ trợ / Chăm sóc khách hàng" giữ như hiện có, **không giả lập đăng nhập thật**.
- **4b. Hộp thư:** hàng 44px (có chế độ gọn 36px lưu cục bộ nếu nhóm muốn), chip trạng thái bằng chữ (Đang mở, Chờ gọi lại, Chuyển máy, Đã xong) lấy từ `status`/`outcome`/`has_handoff`, chấm sen cho phiên cần người. Lọc và tìm kiếm giữ nguyên.
- **4c. Hội thoại:** khối tin phẳng; `is_handoff` thành vạch ngang có đường chỉ; độ trễ chỉ hiện khi mở rộng lượt; con trỏ streaming dừng khi giảm chuyển động.
- **4d. Ô soạn trung thực:** nhãn "Bản nháp gợi ý, chưa gửi cho khách"; chỉ còn "Sao chép bản nháp" và "Xóa". **Không thêm nút Gửi.** Sửa thông báo "tạm khóa" ở `topbar.aboutBody` cho khớp.
- **4e. Nhãn đúng sự thật:** rà `topbar.pill` ("Dữ liệu thật") và `sidebar.note` ("Dữ liệu trực tiếp"); chỉ giữ khi đúng với từng trang (trang Đánh giá hiện chưa có số đo thật).

**Xong khi:** ảnh ba cột với dữ liệu thật ở 1440 và ≥1 kích thước hẹp, hai theme; phím Tab đi qua hộp thư → hội thoại → ngữ cảnh; chuyển giữa các phiên không mất bản nháp.

### Giai đoạn 5: Call Brief (M)

**Phạm vi:** `context-panel.tsx` (`CallBrief`, `IdentityBox`), `conversation.tsx` (cảnh báo giá/KM và khối gợi ý), `customer-details.tsx`.

Thiết kế theo [DESIGN.md](../DESIGN.md) mục 7.2, **chỉ dùng trường có trong `PublicCallBrief`**:

- Thứ tự: đầu thẻ (tên, danh xưng, chip nhận diện, chip khách quay lại, `latency_ms` nếu có) → **Việc tiếp theo** (`suggested_next_action`, khối nổi duy nhất) → Nhu cầu hiện tại → **Cần kiểm tra lại** (`stale_warnings`) → Đã tư vấn (`products_advised` + chip KM còn/hết hiệu lực) → Vướng mắc/Chưa rõ → Các lần trước.
- Năm trạng thái `status`: loading (khung xương), empty, partial, error, loaded, mỗi cái có chữ rõ và hành động tiếp theo.
- Vạch trái sen nét đứt cho mục đến từ lịch sử; **không** gắn nhãn nguồn riêng cho từng sự thật khi schema không cung cấp.
- Khách chưa xác minh (`identity_status` ≠ resolved): ghi rõ hạn chế, không hiện thông tin cá nhân.
- Không hiển thị giá nhập, giá sàn hay KM chưa bắt đầu; không tự tính giá/tồn kho ở giao diện.

**Xong khi:** ảnh đủ năm trạng thái (dựng bằng dữ liệu mẫu thật từ backend hoặc fixture trong thư mục thử nghiệm, **không** để dữ liệu giả vào đường chạy sản xuất); chữ không dưới 12px; kiểm tra bằng bàn phím.

### Giai đoạn 6: Memory Timeline (M)

**Phạm vi:** tab "Bộ nhớ" trong `context-panel.tsx` (hàm `memoryDetail`, `journey`), `customer-details.tsx` (mục episodic).

Thiết kế theo [DESIGN.md](../DESIGN.md) mục 8:

- Trục dọc là đường chỉ sen nét đứt; nút theo hình dạng (tròn rỗng / vuông đặc / thoi đặc) cho working / episodic / profile, kèm nhãn chữ.
- Nhóm theo phiên; mới nhất trên cùng; `summary` làm dòng chính; `key: value` mở rộng khi bấm.
- **`fact_superseded`:** `previous_value` gạch ngang → `value` mới, nhãn "Khách đổi ý".
- **`fact_deleted`:** chỉ ghi "Đã xóa khỏi hồ sơ" khi sự kiện tồn tại; **không** khẳng định dữ liệu đã bị xóa hoàn toàn ở mọi nơi.
- Bộ lọc theo lớp và theo loại (`aria-pressed`); "Tải thêm" theo `next_cursor` (hiện đã dùng `useApiPage`), không cuộn vô hạn.
- Chuỗi giá trị luôn là văn bản đã thoát, không render HTML.
- Giữ `useApiPage(... /memory-events?limit=50)` và hành vi SSE `memory_event` ở phía khách; không đổi hợp đồng.

**Xong khi:** ảnh với một khách có đủ các `kind` (từ dữ liệu mẫu thật); trường hợp đổi ý hiển thị đúng giá trị cũ → mới; trạng thái tải/trống/lỗi có chữ.

### Giai đoạn 7: Tổng quan, Đánh giá và các trang danh sách (L, tách PR)

- **7a. `/workspace` tổng quan** (`view-workspace.tsx`): mở bằng việc cần làm (hàng chờ chuyển máy từ `has_handoff`, phiên cần đóng, cảnh báo lỗi thời) thay lời chào; KPI một hàng; **thay donut năm màu bằng thanh ngang có nhãn và số**; bỏ `useAnimatedNumber`.
- **7b. `/evaluation`** (`view-evaluation.tsx`): thay chín thẻ lớn bằng **một bảng** (Chỉ số | Ngưỡng | Baseline | Có bộ nhớ | Trạng thái). Hàng chưa đo ghi "Chưa đo". Độ trễ chỉ hiện từ `/sessions/stats`. **Không điền số** cho đến khi có kết quả eval thật đạt `qualified_for_metrics` (nhóm B).
- **7c. Danh sách** (`view-customers.tsx`, `view-products.tsx`, `view-promotions.tsx`, `view-policies.tsx`): thanh công cụ một hàng + bảng theo [DESIGN.md](../DESIGN.md) mục 6; thay lưới thẻ cho dữ liệu có cấu trúc khi hợp lý; giữ `KnowledgeGapCard` và hành vi duyệt/áp dụng như hiện có.

### Giai đoạn 8: Trợ năng, chuyển động, mobile và dọn dẹp (M)

- ARIA cho tab ngữ cảnh (`role="tablist"`), `aria-sort`, `aria-live` cho tin mới và lỗi; thứ tự focus; focus không bị che bởi topbar; liên kết "Bỏ qua tới nội dung".
- Rà mọi `@keyframes`: giữ tối đa vẽ đường chỉ, hiện hộp thoại, khung xương, con trỏ streaming; tắt hết khi `prefers-reduced-motion`.
- Vùng chạm ≥44px, chữ ≥12px, thử phóng to 200%, thử bản en dài hơn.
- Dọn `aurora.css`: loại selector chết, gộp khai báo trùng, cân nhắc tách theo thành phần (chỉ khi nhóm đồng ý vì ảnh hưởng nhiều người).
- Cân nhắc thêm kiểm thử giao diện/ảnh chụp: **cần đồng ý vì có thể thêm dependency**; chưa làm khi chưa được duyệt.

## 3. Nhóm B: cần thay đổi backend hoặc quyết định phạm vi

Các mục này **không được giả lập bằng dữ liệu giả ở giao diện**. Mỗi mục cần quyết định của nhóm (đổi API/schema là việc hỏi trước theo [AGENTS.md](../AGENTS.md) §3). Giao diện chỉ ghi đúng trạng thái "chưa kết nối" cho đến khi backend có.

| #   | Tính năng giao diện                                    | Khoảng trống backend                                         | Việc giao diện sau khi có                     | Ghi chú                                                                               |
| --- | ------------------------------------------------------ | ------------------------------------------------------------ | --------------------------------------------- | ------------------------------------------------------------------------------------- |
| B1  | **Lưu phản hồi 👍/👎 của khách**                       | Chưa có endpoint ghi phản hồi theo lượt                      | Nối nút, hiển thị trạng thái đã lưu/lỗi       | Cần quy ước lưu, quyền riêng tư; liên quan vòng cải tiến 0→1                          |
| B2  | **Nhân viên trả lời khách, đổi trạng thái phiên**      | Chưa có API ghi phía nhân viên                               | Bật nút Gửi, trạng thái gửi, idempotency      | Liên quan xác thực nhân viên (B6)                                                     |
| B3  | **Hàng đợi chuyển máy: nhận ca, phân công, SLA**       | Chưa có mô hình nhận ca/SLA                                  | Danh sách ca, nút "Nhận ca", đồng hồ          | Hiện chỉ có `has_handoff` và `handoff_reason`                                         |
| B4  | **Trình xem trace / tool / nguồn giá**                 | Chưa có API trace cho giao diện (có Langfuse nhưng chưa nối) | Khung xem tool đã gọi, nguồn giá/KM           | Phải che PII; không lộ giá nhập/giá sàn                                               |
| B5  | **Trang Đánh giá có số thật; so sánh vòng 0 → vòng 1** | Chưa có API đọc kết quả eval cho giao diện                   | Điền bảng, biểu đồ trước/sau                  | Chỉ công bố số từ run thật đạt `qualified_for_metrics`; ghi rõ run, cấu hình, phạm vi |
| B6  | **Xác thực nhân viên và phân quyền**                   | Chưa có                                                      | Đăng nhập thật, vai trò, tên thật ở thanh bên | Thay màn "chọn tài khoản"                                                             |
| B7  | **Yêu cầu xóa dữ liệu khách**                          | Chưa có luồng và trạng thái hoàn tất                         | Giao diện yêu cầu + trạng thái                | Ghi nhận yêu cầu xóa ≠ đã xóa xong                                                    |
| B8  | **Trạng thái hệ thống/MCP**                            | `/health/ready` chưa được giao diện dùng                     | Dải trạng thái hệ thống                       | Khai báo route MCP không chứng minh server chạy                                       |
| B9  | **Chế độ gọn lưu theo người dùng**                     | Cần nơi lưu tùy chọn người dùng nếu muốn đồng bộ             | `localStorage` đủ cho tùy chọn cục bộ         | Có thể làm nhóm A với `localStorage`                                                  |

## 4. Kiểm tra và bàn giao cho từng giai đoạn

Theo [AGENTS.md](../AGENTS.md) §5 (loại thay đổi "Frontend"):

1. `npm run build` trong `frontend/`. Báo đúng kết quả.
2. **Nêu rõ giới hạn:** repo chưa có script lint/typecheck; không báo đã chạy lệnh không tồn tại.
3. Chụp ảnh **trước/sau** với backend chạy: 1440×900 và thiết bị 390px thật, theme sáng và tối. Đính ảnh vào mô tả PR (ảnh phải không chứa PII thật).
4. Kiểm thủ công các luồng bị ảnh hưởng và ghi ca đã thử: gửi tin, streaming, lỗi, kết thúc phiên, đổi ngôn ngữ, đổi theme, điều hướng bàn phím.
5. Mô tả PR (tiếng Việt): thay đổi gì và vì sao; lệnh đã chạy và kết quả; phần chưa kiểm tra; rủi ro còn lại.
6. Cập nhật [DESIGN.md](../DESIGN.md) và [UI_AUDIT.md](UI_AUDIT.md) khi hành vi hoặc giá trị token thay đổi so với đề xuất.

## 5. Câu hỏi cần nhóm quyết định trước khi bắt đầu

1. Có đồng ý **ẩn nút 👍/👎** ở chat khách cho đến khi có API (B1)? Hay ưu tiên nối API trước?
2. Có đồng ý **đổi tên token giữ nguyên, đổi giá trị** (Giai đoạn 1) thay vì đổi tên toàn bộ?
3. Có muốn **chế độ gọn (36px)** ngay đợt này không?
4. Có đồng ý **bỏ màu riêng của năm kênh** và phân biệt bằng nhãn chữ?
5. Có muốn **tách `aurora.css`** theo thành phần (ảnh hưởng nhiều người) hay chỉ dọn tại chỗ?
6. Nhãn "Dữ liệu thật" ở topbar: giữ, đổi hay bỏ?
7. Ưu tiên nhóm B nào đi trước? (Đề xuất: B1 và B5, vì liên quan trực tiếp tới đo vòng cải tiến.)
8. Khi nào được phép thêm dependency cho kiểm thử ảnh chụp?

## 6. Rủi ro còn lại

- **Không có kiểm thử giao diện tự động** nên hồi quy chỉ phát hiện bằng mắt và kiểm thủ công.
- **CSS một file 5,8k dòng** với hai lớp skin: dễ vỡ chéo. Giảm rủi ro bằng PR nhỏ và ảnh trước/sau.
- **Tỷ lệ tương phản trong DESIGN.md là tính toán**, chưa đo trên trang thật.
- **Be Vietnam Pro có hỗ trợ số tabular hay không** chưa kiểm tra; nếu không, phải chọn phương án thay (canh phải ô có độ rộng cố định).
- **Chưa thấy giao diện có dữ liệu thật**; thiết kế Call Brief và Memory Timeline dựa trên schema và mã, có thể cần điều chỉnh sau khi xem với dữ liệu thật.
- Mô tả nhóm B là khoảng trống đã thấy trong `UI_AUDIT.md`; cần xác nhận với người phụ trách backend trước khi lập kế hoạch chi tiết.
