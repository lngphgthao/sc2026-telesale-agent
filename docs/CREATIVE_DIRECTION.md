# Định hướng sáng tạo: The Living Archive

Ngày cập nhật: 2026-11-24. Trạng thái: **hướng đã chọn, chưa triển khai.** Không có dòng mã ứng dụng nào được sửa.

Tài liệu này thay bản trước (hướng "Khung dệt"). Hướng mới lấy từ prototype hero **The Living Archive** mà nhóm đã chọn. Prototype đã được dựng, chụp ảnh và phê bình, sau đó thư mục `design-previews/` bị xóa theo yêu cầu. Mọi thông số cần để dựng lại đều ghi ở đây và ở [ART_DIRECTION.md](../ART_DIRECTION.md).

Đọc cùng: [ART_DIRECTION.md](../ART_DIRECTION.md) (hero và các concept đã thử), [DESIGN.md](../DESIGN.md), [UI_AUDIT.md](UI_AUDIT.md), [UI_REDESIGN_PLAN.md](UI_REDESIGN_PLAN.md), [AGENTS.md](../AGENTS.md), [frontend/AGENTS.md](../frontend/AGENTS.md).

## 0. Điều cần biết trước

- **Thông điệp** giữ tiếng Anh cho cả hai ngôn ngữ: *"Remember every voice. Become their first choice."* Chữ phụ, nhãn và **dữ liệu minh họa đổi theo ngôn ngữ**: bản tiếng Anh dùng tin nhắn tiếng Anh, bản tiếng Việt dùng tin nhắn tiếng Việt.
- **Dữ liệu minh họa luôn ghi rõ là minh họa.** Mọi số liệu thật phải đến từ API. Tính năng chưa có phải ghi "chưa kết nối". Không đặt số liệu hiệu quả cạnh slogan khi chưa có số đo M1 đạt chuẩn.
- **Không đổi** API, SSE, i18n, theme, các bảo vệ riêng tư; **không thêm dependency** khi chưa được duyệt. Living Archive làm được bằng CSS, SVG và font đã có trong repo.
- **Đã kiểm chứng** bằng ảnh chụp prototype hero ở 1440×900 và 390 px (khung iframe), cả VI và EN. **Chưa kiểm chứng:** các màn hình workspace dưới đây (mới là thiết kế trên giấy), thiết bị thật, FPS, trình đọc màn hình, theme tối.
- Bản phác cũ trong [creative/concept-board.html](creative/concept-board.html) thuộc hướng trước, chỉ để tham khảo lịch sử.

## 1. Ý tưởng

**Mỗi cuộc trò chuyện là một tờ trong hồ sơ của khách.** Trợ lý đọc lại cả chồng trước khi nói. Những gì khách đã nói được **tô bút dạ**, và một **sợi lụa** nối từ lời gốc tới điều hệ thống ghi nhớ. Ký ức không phải phép màu; nó được ghép lại từ chính lời của khách, và nhìn vào là thấy nguồn.

Vì sao hướng này mạnh hơn các hướng đã thử:
- **Kể đúng chuyện sản phẩm.** Bộ nhớ có bằng chứng, có nguồn theo phiên và lượt (`session_id`, `turn_number` trong `MemoryEvent`).
- **Lấy con người làm trung tâm.** Nhân vật chính là lời khách (in nghiêng serif), không phải robot hay hiệu ứng.
- **Khác hẳn hero SaaS mẫu.** Giấy, ánh sáng thật và bố cục biên tập, không phải nền tối, vật thể bóng loáng hay lưới thẻ.
- **Trung thực.** Hình ảnh chính là "trích dẫn có nguồn", đúng với quy ước không bịa của repo.

## 2. Ngữ pháp hình ảnh

Mỗi yếu tố có một nghĩa dữ liệu. Không vẽ yếu tố nào khi không có dữ liệu tương ứng.

| Yếu tố | Hình | Nghĩa | Dữ liệu nguồn |
|---|---|---|---|
| **Tờ** | Giấy phẳng, góc bo 3 px, bóng nhiều lớp | Một phiên / một cuộc trò chuyện | `SessionListItem`, `TurnItem` |
| **Chồng tờ** | Các tờ xếp lệch theo thời gian | Hồ sơ một khách | phiên cùng `customer_id` |
| **Dấu chàm** | Vòng tròn mực chàm nghiêng, có tên kênh | Kênh và ngày của phiên | `channel`, `call_date` |
| **Bút dạ sen** | Dải sen nửa dưới dòng chữ | Lời khách được hệ thống ghi nhớ | `fact_set` có `session_id`, `turn_number` |
| **Sợi lụa** | Ba nét cong mảnh song song (một nét đậm, hai nét nhạt) | Liên kết từ lời gốc tới sự thật đã ghi | cặp (lượt nguồn → sự thật) |
| **Gạch bỏ** | Gạch ngang màu sen trên giá trị cũ, giá trị mới cạnh bên | Khách đổi ý | `fact_superseded` (`previous_value` → `value`) |
| **Ghi chú lề vàng đồng** | Chữ màu đồng, đặt ở lề | Cần xác minh | `stale_warnings`, `open_questions`, `open_blockers` |
| **Tờ nhấc lên** | Tờ trắng, nghiêng nhẹ, bóng sâu | Tổng hợp: Call Brief | `PublicCallBrief` |
| **Tab hồ sơ** | Tab giấy ở mép dưới hoặc mép trái | Kênh / khu vực | `linked_channels`, điều hướng |

**Quy tắc sợi lụa.** Sợi lụa chỉ nối hai thứ có quan hệ thật trong dữ liệu. Nếu một sự thật không có lượt nguồn (`turn_number` rỗng), **không vẽ sợi**; ghi "không rõ lượt nguồn".

## 3. Bảng màu

### 3.1. Sáng (mặc định)

| Token | Giá trị | Dùng cho | Tương phản (tính toán) |
|---|---|---|---|
| `porcelain` | `#e7eae6` | Nền trang (sứ lạnh, không phải kem) | |
| `paper` | `#f7f6f1` | Tờ, panel | |
| `sheet-lifted` | `#ffffff` | Tờ nhấc lên (Call Brief, hộp thoại) | |
| `ink` | `#15171c` | Chữ chính, nút chính | 16,6:1 trên `paper` |
| `ink-2` | `#4d5260` | Chữ phụ | 7,2:1 trên `paper`, 6,4:1 trên `porcelain` |
| `rule` | `rgba(21,23,28,.14)` | Đường kẻ | |
| `cham` | `#2b37c4` | Dấu kênh, liên kết, mục đang chọn | 7,9:1 trên `paper`; chữ trắng trên chàm 8,6:1 |
| `sen-highlight` | `#ff8fb1` ở 55% | Bút dạ, nét phụ của sợi lụa | Chỉ dùng làm nền và nét, không dùng làm chữ |
| `sen-ink` | `#b3245a` | Chữ sen, nét chính của sợi lụa, gạch đổi ý, việc tiếp theo | 6,3:1 trên trắng |
| `dong` | `#8a5a06` | Cần xác minh | 5,9:1 trên trắng |

Không dùng nền kem ấm (`#f4f1ea`) kèm màu đất: đó là mẫu hay gặp. Chàm `#2b37c4` lệch nhẹ khỏi token `cham-700` hiện tại (`#27318f`); xem mục 10.

### 3.2. Tối: "phòng lưu trữ ban đêm" (đề xuất, chưa dựng)

| Token | Giá trị | Tương phản (tính toán, trên `#1c1f25`) |
|---|---|---|
| `porcelain` | `#121418` | |
| `paper` | `#1c1f25` | |
| `ink` | `#ece9e1` | 13,6:1 |
| `ink-2` | `#a9adb8` | 7,4:1 |
| `cham` | `#8f99ff` | 6,4:1 |
| `sen-ink` | `#ff9cc0` | 8,5:1 |
| `dong` | `#e0b25a` | 8,4:1 |

Bút dạ ở theme tối: sen 35% độ đậm. Ánh nắng cửa sổ thay bằng một vệt đèn bàn ấm rất nhẹ. Theme tối chưa được dựng thử.

## 4. Chữ

Dùng ba họ chữ **đã có trong repo**, có tập con tiếng Việt; không cần tải font mới.

| Vai trò | Họ chữ | Dùng ở | Quy tắc |
|---|---|---|---|
| **Giọng khách** | Playfair Display italic | Slogan (trang công khai), trích dẫn lời khách | Luôn set **cả câu**, không nhấn một từ. Trong workspace chỉ cho trích dẫn ngắn, **tối thiểu 15 px** |
| **Câu khẳng định** | Bricolage Grotesque 700 | Vế "Become their first choice.", tiêu đề trang, tên khách trên Call Brief | `letter-spacing` âm nhẹ |
| **Giao diện và dữ liệu** | Be Vietnam Pro 400/500/600 | Mọi thứ còn lại | Chữ không dưới 12 px |

**Tương phản có chủ đích.** Serif nghiêng (giọng người) đặt cạnh grotesk đậm (lời cam kết), khác nhau về kiểu chữ, không chỉ về cỡ. **Mâu thuẫn với [DESIGN.md](../DESIGN.md)**, vốn đề xuất bỏ Playfair; xem mục 10.

**Thông số hero đã dựng:**
- Slogan vế một: Playfair italic 400, `clamp(60px, 8.4vw, 138px)`, `line-height .9`, `letter-spacing -.025em`; dòng hai thụt `.55em`.
- Vế hai: Bricolage 700, `clamp(26px, 2.6vw, 40px)`, rộng tối đa 12 ký tự.
- Mobile: vế một `clamp(52px, 15vw, 76px)`, bỏ thụt dòng.

## 5. Ánh sáng, chất liệu, chiều sâu

- **Ánh nắng cửa sổ** (chỉ trang công khai):
  - hai vệt sáng chéo 115° bằng `linear-gradient`, làm mờ `blur(26px)`;
  - bóng song cửa bằng `repeating-linear-gradient` 115°, sọc 14 px cách 120 px, mờ `blur(10px)`, độ đậm 45%.
- **Grain giấy:** SVG `feTurbulence` (`baseFrequency .9`), chế độ hòa `multiply`, độ đậm 25%. Chỉ trang công khai.
- **Bóng giấy nhiều lớp:** viền sáng bên trong 1 px, bóng tiếp xúc `0 2px 3px` và bóng môi trường `0 18px 40px -12px`. Tờ nhấc lên có thêm bóng sâu `0 40px 80px -30px`.
- **Không gian 3D thật** (chỉ hero công khai): `perspective: 1700px`; mặt bàn `rotateX(50deg) rotateZ(-24deg)`; các tờ cách nhau `translateZ(26px)` và xoay ±2–6°.
- **Trong workspace:** không nghiêng 3D, không ánh nắng, không grain. Giữ giấy phẳng trên nền sứ, bóng nhẹ, đường kẻ mảnh. Chiều sâu đến từ thứ tự tờ, không từ hiệu ứng.
- Không `backdrop-filter`, không gradient trang trí, không bóng màu.

## 6. Thiết kế từng trải nghiệm

### 6.1. Trang công khai và AccountChooser (`/`, `/customer/login`, `/customer/guest`)

- **Hero** theo prototype đã dựng:
  - Slogan ở trái trên; chồng năm tờ hội thoại trong không gian 3D chiếm phải và giữa.
  - Tờ Call Brief nhấc lên ở phải dưới; sợi lụa nối ba cụm lời được tô tới đúng ba dòng trong Call Brief.
  - Tab hồ sơ theo kênh ở mép dưới trái.
  - Chi tiết hero ở [ART_DIRECTION.md](../ART_DIRECTION.md) mục 4.1.
- **Dữ liệu trên các tờ đổi theo ngôn ngữ.** Bản VI: "Khách: Ngân sách giờ chị chỉ tầm 28 triệu thôi." Bản EN: "Customer: My budget is only around ₫28M now." Đã kiểm chứng trên prototype.
- **AccountChooser:**
  - Hai lựa chọn là **hai tab hồ sơ** lớn đặt dưới slogan ("Vào không gian làm việc", "Trò chuyện thử"), không phải hai thẻ bo tròn.
  - Nhãn "Bản demo, không xác thực tài khoản" giữ nguyên vì đúng sự thật.
- **Đăng nhập tư vấn:**
  - Như điền một tờ phiếu: nhãn luôn hiện trên ô, lỗi dưới ô.
  - Chọn kênh bằng biểu tượng thật của từng kênh, kèm nhãn.
  - Tờ phiếu đặt phẳng, cạnh chồng hồ sơ thu nhỏ.
- **`/customer/guest`:** có trạng thái lỗi và lối ra; hiện màn hình chỉ có "Đang mở phiên tư vấn…".
- **Mobile:** chữ trước; chồng tờ thu nhỏ bên dưới; Call Brief chồng một phần lên; sợi lụa ẩn; nút xếp dọc toàn chiều rộng. Đã kiểm chứng trên prototype.

### 6.2. Chat của khách

Cuộc trò chuyện là **một tờ đang được viết**.

- **Nền tờ giấy** (`paper`) trên nền sứ.
  - Tin khách: Be Vietnam Pro 16 px, canh trái.
  - Tin trợ lý: khối trắng nhấc nhẹ, có nhãn rõ "Trợ lý AI" (trung thực về AI theo quy ước repo).
- **Khi trợ lý dùng điều đã nhớ** (brief có `recent_sessions`), dưới tin có **trích dẫn nhỏ**: lời gốc in nghiêng kèm dấu kênh và ngày, ví dụ *"rộng 25 mét vuông"* · Hotline · 12/10. Chỉ hiện khi có dữ liệu phiên và ngày; không bịa trích dẫn.
- **Đang soạn:** một dòng mực đang được viết, thay cho ba chấm. Dưới `prefers-reduced-motion` thì đứng yên.
- **Kênh điện thoại:** giữ tải file ghi âm và ASR; trạng thái "đang phiên âm" có chữ.
- **Không đổi hành vi phản hồi 👍/👎** cho đến khi nhóm quyết định.

### 6.3. Agent Workspace

Bàn làm việc của người giữ hồ sơ: chính xác, yên, nhiều thông tin.

- **Thanh bên** là chồng tab hồ sơ dọc trên nền `porcelain`. Mục đang chọn là tab giấy trắng nhô ra, có vạch chàm. Giữ Ctrl K.
- **Hộp thư:**
  - Mỗi phiên là một **dòng phiếu**: dấu kênh, tên khách, trích một dòng tin cuối, giờ.
  - Khách quay lại có ký hiệu **chồng tờ nhỏ** (chỉ khi `is_returning`).
  - Cần người: chấm sen.
- **Hội thoại:**
  - Tờ giấy phẳng.
  - Lượt chuyển máy (`is_handoff`) là **dấu chàm "Đã chuyển cho nhân viên ở lượt N"** đóng ngang tờ.
  - Độ trễ chỉ hiện khi mở rộng lượt.
- **Ô soạn trung thực:** ghi "Bản nháp gợi ý, chưa gửi cho khách", chỉ có "Sao chép bản nháp" và "Xóa". **Không thêm nút Gửi** khi backend chưa có.
- **Mật độ:** thoải mái; **chưa có chế độ gọn**.

### 6.4. Call Brief: tờ nhấc lên

Đây là tính năng chủ lực, và cũng là vật thể chính của hero. Chỉ dùng trường của `PublicCallBrief`.

- **Hình thức:** tờ trắng, nghiêng −2° **chỉ ở trang công khai** (trong workspace đặt thẳng), bóng sâu.
  - Đầu tờ: "Call Brief · KH-…", `latency_ms` nếu có.
  - Tên khách: Bricolage 20 px.
  - Chip nhận diện (`identity_status`) và chip "Khách quay lại" (`is_returning`).
- **Bốn dòng kẻ theo thứ tự đọc** (đã dựng trong prototype):

  | Dòng | Nội dung |
  |---|---|
  | **Đã biết** (mực) | `current_need`, các sự thật đã ghi |
  | **Đổi ý** (gạch sen) | giá trị cũ → giá trị mới |
  | **Cần xác minh** (chữ đồng) | `stale_warnings`, `open_questions`, `open_blockers`, chip "KM đã hết" khi `promo_still_active = false` |
  | **Tiếp theo** (chữ sen đậm) | `suggested_next_action`, nút "Dùng làm bản nháp" |

- **Lần theo nguồn:** bấm hoặc rê vào một dòng "Đã biết" thì **cuộn tới tờ nguồn** trong Memory Timeline, tô lại lời gốc và vẽ sợi lụa 240 ms. Chỉ khi có `session_id` và `turn_number`.
- **Trạng thái `status`:**

  | Trạng thái | Hiển thị |
  |---|---|
  | `loading` | Tờ trắng với các dòng kẻ trống |
  | `empty` | "Khách mới, chưa có hồ sơ" |
  | `partial` | Nói rõ thiếu gì |
  | `error` | Nêu nguyên nhân và cách làm tiếp |
  | `loaded` | Bốn dòng như trên |

- **Không tự tính giá hay tồn kho** ở giao diện; không hiện giá nhập, giá sàn, KM chưa bắt đầu. Khách chưa xác minh chỉ thấy thông tin công khai.

### 6.5. Memory Timeline: chồng hồ sơ

Giao diện chữ ký trong workspace.

- **Chế độ "Chồng tờ"** (mặc định trên desktop):
  - Mỗi phiên là một tờ phẳng, xếp chồng lệch theo thời gian (mới nhất trên cùng). Mỗi tờ có dấu kênh, ngày, `S-…`.
  - Mở một tờ thì nó trượt ra khỏi chồng (200 ms) và hiện các lượt.
  - Trên tờ, lời khách đã được ghi nhớ được tô bút dạ.
- **Lề phải là "Hồ sơ":**
  - Các sự thật bền vững (lớp `profile`) viết như ghi chú lề.
  - Sợi lụa nối từng ghi chú tới cụm lời gốc trên tờ tương ứng.
- **Ba lớp bộ nhớ** phân biệt bằng **vị trí và nhãn chữ**, không chỉ màu:
  - Làm việc: tờ đang mở ở trên cùng.
  - Tóm tắt phiên: dòng tóm tắt in ở chân mỗi tờ.
  - Hồ sơ: ghi chú lề.
- **Đổi ý** (`fact_superseded`): ghi chú lề bị gạch, giá trị mới viết cạnh; nhãn "Khách đổi ý ở lượt N, phiên ngày …". Cả hai sợi lụa (lời cũ, lời mới) đều được vẽ, sợi cũ nhạt hơn.
- **Xóa** (`fact_deleted`): ghi "Đã xóa khỏi hồ sơ" chỉ khi sự kiện có; không khẳng định xóa hoàn tất ở mọi nơi.
- **Chế độ "Danh sách"**: bảng theo thời gian, cùng dữ liệu. Đây là bản thay thế đầy đủ cho trình đọc màn hình và là mặc định trên mobile.
- **Điều kiện dữ liệu:**
  - `MemoryEvent` có `session_id` và `turn_number` nhưng không có kênh; kênh lấy bằng cách ghép với danh sách phiên (`/api/sessions?customer_id=…`, đã dùng ở `customer-details.tsx`).
  - Vị trí chính xác của cụm lời trong lượt **không có trong schema**. Bút dạ tô **cả lượt** có `turn_number` đó, không tô một cụm từ đoán ra. Muốn tô đúng cụm từ thì backend phải trả vị trí (đổi schema, cần nhóm duyệt).
- **Bộ lọc** theo lớp và loại; "Tải thêm" theo `next_cursor`; trạng thái tải, trống, lỗi đều có chữ.

### 6.6. Trang Đánh giá: báo cáo lưu trữ

- **Mở bằng một câu hỏi** in như tiêu đề bài báo cáo: *"Bộ nhớ có làm trợ lý bớt hỏi lại không?"*
- **Chỉ số là các mục của một biên bản:** tên chỉ số, ngưỡng, baseline, có bộ nhớ, trạng thái.
  - **Chưa đo:** ô để trống có **dấu "Chưa đo"** màu đồng kèm lý do. Sự vắng mặt được trình bày rõ, không giả số.
- **Khi có số thật** (chỉ từ run đạt `qualified_for_metrics`): biểu đồ hai điểm (baseline và có bộ nhớ) trên cùng rãnh, kèm run, cấu hình, phạm vi, như phụ lục.
- **Độ trễ:** hai vạch p50 và p95 trên rãnh có mốc 3 s và 8 s, từ `/sessions/stats`. Không vẽ phân phối khi API không có.
- Không hiệu ứng đếm số, không lưới KPI giống nhau.

### 6.7. Quản lý nghiệp vụ

| Trang | Thiết kế |
|---|---|
| **Khách hàng** | Sổ danh bạ: bảng giấy, cột kênh bằng biểu tượng (`linked_channels`), cột lần cuối (`last_session_at`), số phiên |
| **Sản phẩm** | Bảng kê kho: thanh tồn kho mảnh, nhãn "sắp hết" màu đồng, "hết" màu sen, từ `inventory_summary` |
| **Khuyến mãi** | **Lịch dải ngang** từ `starts_on` tới `ends_on`; đang chạy (mực), sắp tới (viền), hết hạn (gạch). Dữ liệu thật |
| **Chính sách** | Mỗi chính sách là một tờ; các phiên bản (`versions[]`) xếp chồng như bản sửa đổi |
| **Knowledge gaps** | Khay hồ sơ theo trạng thái (mở, đã duyệt, đã áp dụng, từ chối); giữ hành vi duyệt và áp dụng hiện có |

## 7. Chuyển động

**Nguyên tắc:** chuyển động mô phỏng việc xử lý giấy tờ thật, trả lời thao tác hoặc báo thay đổi. Chỉ hoạt họa `opacity`, `transform`, `stroke-dashoffset`.

| Khoảnh khắc | Chuyển động | Thời lượng | Giảm chuyển động |
|---|---|---|---|
| **Vào trang công khai (một lần)** | Các tờ đặt xuống bàn lần lượt (từ `translateZ(160px)` về 0), lệch nhau 70 ms. Tờ Call Brief nhấc lên sau 0,7 s. Sợi lụa hiện cuối | khoảng 1,9 s | Hiện trạng thái cuối |
| **Mở một tờ trong Timeline** | Tờ trượt ra khỏi chồng | 200 ms | Đổi ngay |
| **Lần theo nguồn từ Call Brief** | Cuộn tới tờ nguồn, bút dạ tô lại, sợi lụa vẽ dần | 240 ms | Chỉ tô, không vẽ sợi |
| **`memory_event` mới qua SSE** | Một ghi chú lề được viết vào hồ sơ | 300 ms | Hiện ngay |
| **Đổi ý** | Gạch ngang được vẽ qua giá trị cũ, giá trị mới hiện cạnh | 360 ms | Hiện trạng thái cuối |
| **Chuyển máy** | Dấu chàm đóng xuống tờ (`scale` 1,1 → 1) | 220 ms, một lần | Hiện ngay |
| **Streaming chữ** | Dòng mực đang viết | trong khi nhận | Đứng yên |

Trong workspace không có chuyển động vào trang và không có chuyển động nền.

## 8. Tài sản

| Tài sản | Cách tạo | Dùng ở |
|---|---|---|
| Biểu tượng thương hiệu | Hai tờ chồng lệch, nét mực 1,6 px, hai dòng chàm (đã vẽ trong prototype) | Logo, favicon |
| Dấu kênh | Vòng tròn viền chàm 1,5 px, chữ 10 px, xoay −14° | Tờ, hộp thư, Timeline |
| Sợi lụa | SVG ba nét cong (nét giữa 1,2 px `sen-ink` 85%, hai nét bên 0,7 px `sen-highlight` 45%, lệch ±5 px), điểm cuối là chấm 3 px | Hero, Call Brief, Timeline |
| Bút dạ | `linear-gradient(transparent 55%, rgba(255,143,177,.55) 55%)` | Lời khách được ghi nhớ |
| Ánh nắng, grain | CSS và SVG như mục 5 | Chỉ trang công khai |
| Biểu tượng kênh | Biểu tượng chính thức của Zalo và Facebook theo hướng dẫn thương hiệu; không tự vẽ bản giống | Mọi nơi |
| Ảnh nền nắng, vân giấy (tùy chọn) | Câu lệnh tạo ảnh A1 và A2 trong [ART_DIRECTION.md](../ART_DIRECTION.md) mục 6 | Thay CSS khi lên production, cần duyệt bản quyền |

## 9. Rủi ro và điều chưa xác minh

- **Playfair italic ở cỡ nhỏ** trong workspace có thể khó đọc với dấu tiếng Việt; giới hạn ở trích dẫn ngắn từ 15 px trở lên. Chưa thử với người dùng.
- **Chữ trên các tờ nghiêng** ở hero chỉ để trang trí (`aria-hidden`); nội dung thật phải có ở chỗ khác.
- **Sợi lụa** đi qua chữ của tờ phía dưới ở hero; trong workspace phải tránh đè lên chữ cần đọc.
- **Vị trí cụm lời** không có trong schema; xem mục 6.5.
- **Theme tối** chỉ là đề xuất màu, chưa dựng.
- **Hiệu năng:** bóng nhiều lớp trên nhiều tờ trong Timeline dài chưa được đo.
- **Trợ năng:** chế độ Danh sách phải đầy đủ như chế độ Chồng tờ; liên kết nguồn phải dùng được bằng bàn phím. Chưa kiểm.
- **Mobile:** chỉ hero đã được xem ở 390 px trong iframe; các màn hình còn lại chưa.

## 10. Việc cần quyết định

1. **Playfair Display italic:** giữ cho giọng khách (trang công khai và trích dẫn), trái với đề xuất bỏ trong [DESIGN.md](../DESIGN.md). Đề xuất: giữ.
2. **Bảng màu:** chuyển token sang hệ Living Archive (nền sứ, giấy, mực, chàm `#2b37c4`), hay chỉ dùng cho trang công khai và giữ token workspace hiện tại?
3. **Tô đúng cụm từ** trong Timeline cần backend trả vị trí cụm lời trong lượt (đổi schema). Có làm không, hay chấp nhận tô cả lượt?
4. **Cập nhật kế hoạch:** nếu chốt hướng này, [DESIGN.md](../DESIGN.md) (mục 1, 2, 3, 7, 8, 12) và các Giai đoạn 1, 2, 5, 6 trong [UI_REDESIGN_PLAN.md](UI_REDESIGN_PLAN.md) cần sửa theo tài liệu này.

Mình sẽ không commit, push hay merge.
