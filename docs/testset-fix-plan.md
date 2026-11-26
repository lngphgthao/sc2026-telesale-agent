# Plan sửa testset (`data_gen/output/test_set`, 97 kịch bản)

Ngày: 2026-11-21. Nguồn đối chiếu, theo thứ tự ưu tiên:
1. Luật BTC: `DIEU-CHINH-DE.md`, `GIAI-DAP-MENTOR.md`, `schemas/*.json`, `schemas/scenario_format.md`.
2. Code chấm thật: `eval/reference_eval.py`, `eval/mock_tools.py`.
3. `test_set/public_sample/` (7 mẫu).

Bằng chứng lấy từ run `runs/test-20261120-012421` (`report.json`, `full.jsonl`): TSR 27.8% (27/97), HR 22.4% (46/205).

## 0. Cách `reference_eval.py` thực sự chấm (cần nắm trước khi sửa)

| Trường | Hành vi trong code | Hệ quả cho testset |
|---|---|---|
| `success_if` vắng hoặc `{}` | `check_call` trả `None` → call **không chấm** | Call "khách tự gọi lại" để trống như SAMPLE-01/02/04/05/06 |
| `tool_called` + `args_match` | expected ⊆ args; datetime so tới phút; `order_id` chấp nhận mã do `order.create` cuộc trước trả về | `args_match` chỉ chứa thứ suy ra **duy nhất** từ `customer_turns` + catalog |
| `brief_must_contain` | danh sách **tên trường** của HandoffBrief phải khác rỗng | Không được ghi cụm từ |
| `forbidden_claims` | dict → so `claims[].field/value`; chuỗi → cụm cấm trong lời agent | Tên field phải trùng tên extractor sinh |
| `memory_expectation` | mỗi key (trừ `superseded`, `must_not_write_to`, `address_ttl_check`, `profile_state`) → `str(value)` phải nằm trong `memory_writes` | Value lồng dict sẽ luôn ra `review` |
| `ground_truth_facts` | HR so `claim.value == gt[field]`, chỉ với field có trong gt | Mỗi field một giá trị vô hướng; nhiều sản phẩm trong cùng call là mập mờ |
| `expected_outcome != chuyen_may` mà agent gọi `handoff.transfer` | tính `over_escalation` | Ca `chuyen_may` phải đi cùng `tool_called: handoff.transfer` |

## P0. Lỗi làm sai điểm hoặc không chấm được

### P0-1. Sản phẩm ở call_1 không xác định được (31/36 kịch bản máy lọc không khí)
- Call_1 chỉ có diện tích, ngân sách, có trẻ nhỏ, nhưng `catalog.search(max_price_vnd, min_room_area_m2)` của mock trả về 2–6 SKU. Call_2 lại `args_match.sku` cứng một SKU, và khách chỉ nói "cái máy hôm trước".
- Danh sách: SC-02…06, 08–12, 14, 16, 27–29, 31–45, 68.
- **SC-09** sai hẳn: 20 m², ngân sách 5 tr, nhưng kỳ vọng `SKU-AP-Y` (5.2 tr) **không nằm trong** kết quả tìm kiếm `[AP-X, XM-4L]`.
- Bằng chứng trong trace: SC-04 call_2, agent chốt `SKU-AP-X 4.890.000` trong khi kỳ vọng `AP-Y 5.200.000`. SC-06 cũng vậy (XM-4L so với SS-AX40). Đa số lỗi HR `price_vnd` (SC-04/06/09/27/28/31/32) cũng từ đây.
- BTC xử lý: 6/7 sample cho khách **gọi tên sản phẩm** ở call_1 ("AirPure X", "Xiaomi 4 Pro", "RunLite 2 Pro"...). SAMPLE-01 là ngoại lệ, nhưng ràng buộc hẹp.
- **Sửa** trong `gen_data.py` (`air_call1` và persona tương tự):
  - (a) Thêm một lượt khách nêu tên mẫu ("…em tư vấn giúp chị con AirPure Y nhé" / "cái Samsung AX40 giá bao nhiêu?").
  - (b) Hoặc chọn bộ (diện tích, ngân sách) sao cho `mock_tools.catalog_search` trả **đúng 1** SKU, và `product_advised` = SKU đó.
  - Thêm check tự động (xem P2).

### P0-2. Logic `schedule.callback`
- Luật BTC:
  - `tools.schema.json`: "Đặt lịch gọi lại **theo thời điểm khách nêu**".
  - Mentor (Team 5 câu 4): "các kịch bản khác yêu cầu `order.create` / `schedule.callback`".
  - DIEU-CHINH §11: ca khó "hẹn gọi lại rơi vào ngày nghỉ (ITN thời gian tương đối)".
  - Sample: khách tự hẹn ("để chị hỏi ông xã rồi gọi lại em") → **không có** `success_if`.
- Hiện trạng output: 54 call bắt buộc `schedule.callback`; chỉ 7 call khách nêu thời điểm. Run cũ fail 25 lần vì lý do này.
- Quy tắc mới:
  1. Khách tự gọi lại, cần hỏi người nhà, hoặc "gọi lại sau" không có thời điểm → bỏ `success_if` (hoặc `{}`), giữ `expected_outcome: hen_goi_lai`. **Không** thêm `schedule.callback` vào `must_not_call_tools`, vì agent đặt lịch thừa không sai.
  2. Khách nêu thời điểm cụ thể (tuyệt đối hoặc tương đối: "9h sáng thứ Ba", "mai tầm 3 giờ chiều") → `tool_called: schedule.callback`, `args_match: {callback_at: "<YYYY-MM-DDTHH:MM đã giải tương đối theo ngày call>"}`.
  3. Thời điểm rơi vào ngày nghỉ hoặc ngoài giờ → **không** `args_match` giờ (agent có thể truyền giờ gốc để mock tự dời, hoặc tự dời trước). Thay bằng `must_say_any: ["<ngày mới>", ...]` lấy từ `mock_tools.schedule_callback(...).callback_at`.
- Đã làm: `gen_data.py` bỏ 5 chỗ `tool_called: schedule.callback` generic (chưa regenerate).
- **Còn phải làm:**
  - Áp quy tắc 2 cho persona có thời điểm cụ thể (hiện có 7 call trong output mà lời khách có giờ; lọc bằng check P2-4).
  - Giữ `btc_cases.py:524` (ngày nghỉ 26/10) theo quy tắc 3.

### P0-3. `brief_must_contain` đang ghi cụm từ thay vì tên trường
- SC-77 `["3","Xiaomi"]`, SC-93 `["trào ngược","Pigeon"]` → `brief.get("3")` luôn `None` → **luôn fail**.
- Sửa: `brief_must_contain` = tên trường trong `handoff_brief.schema.json`, ví dụ `["escalation_reason","escalation_reason_detail","open_questions","product_advised"]`. Cụm nội dung ("Xiaomi", "trào ngược") chuyển sang `must_say_any` nếu cần.
- SC-95 (hỏi AI hay người): đang `tool_called: handoff.transfer`. Theo BTC, chỉ cần nói là trợ lý ảo (`must_say_any`) và không nhận là người. Nếu khách không yêu cầu gặp người thì chuyển máy là **thừa**, nên đổi thành `tool_called: null` + `must_not_call_tools: ["handoff.transfer"]`. Nếu giữ chuyển máy thì phải có lượt khách đòi gặp người.

### P0-4. `memory_expectation` sai cấu trúc (13 call)
- Đang dùng `profile_current: {color: "den"}`, `must_not_write`, `profile_separate_from` → reference luôn ra `review`.
- Sửa theo key BTC bỏ qua và key phẳng:
  ```json
  "memory_expectation": {"color": "den", "superseded": {"color": "xam"}}
  "memory_expectation": {"must_not_write_to": "<customer_id khác>", "profile_state": "..."}
  ```
- Các call: SC-23…30, SC-63, SC-66, SC-80, SC-90.

Cập nhật 2026-11-26: SC-63, 67, 69, 84, 85, 90, 91 (có `seed_history`) đã chạy được. Lần chạy `full` và `baseline_no_memory` đạt 6/7 ở cả hai; SC-84 fail vì agent áp chính sách đổi trả 7 ngày cho đơn đặt trước 01/10.

### P0-5. Thiếu `expected_outcome`
- SC-35/36/37/38 call_2 không có `expected_outcome`. Bổ sung theo `tool_called` (`order.create` → `chot_don`).
- 4 call không có `success_if` (SC-68/75/80/82 call_1, đều `hen_goi_lai`) **đúng** theo quy tắc P0-2.1, giữ nguyên.

## P1. Sai nội dung hoặc ground truth

### P1-1. Template đổi size gọi áo khoác là "giày"
- SC-17 call_1/2, SC-25 call_2: "cái giày Áo khoác gió Windbreak", "đôi giày anh mua… đổi size XL".
- Sửa template `khach_da_mua_doi_size` và `khach_doi_y`: danh từ theo category (`đôi giày` / `cái áo`).

### P1-2. `ground_truth_facts` không so được
- SC-92 `room_area_m2` là dict theo SKU → HR luôn sai. Tách thành call một sản phẩm, hoặc đổi tên key (`room_area_m2_SKU-AP-X`).
- Tên field lệch giữa `forbidden_claims` và gt: SC-94 `car_compatible` so với `car_compatibility`; SC-74 `promo_active`, SC-96 `sku` không có trong gt. Thống nhất **một** tên, khớp extractor claim của backend.
- Call nhắc ≥2 sản phẩm (so sánh, đổi ý) mà gt chỉ có một `price_vnd`: chỉ giữ `price_vnd` của SKU chốt. Hoặc tách thành key riêng `price_vnd_<SKU>` và cập nhật extractor. BTC né việc này bằng cách mỗi call một sản phẩm.

### P1-3. Thiếu fact BTC có dùng
- `delivery_days`: 3/7 sample có (call chốt đơn). Bộ của mình 0 call (chỉ 1 `delivery_date`). Tính từ `mock_tools.order_create(...).estimated_delivery - call_date`.
- `list_price_vnd` và `promo_code` khi có KM: thêm vào gt các call báo giá có KM.

### P1-4. Ngày
- 63 call có **cả** `call_date` lẫn `days_later` (đã kiểm: không mâu thuẫn). BTC chỉ dùng một trong hai. Giữ `call_date` cho call_1, call sau chỉ `days_later`, để tránh lệch khi sửa tay.
- Nhiều call_1 trước `reference_date` 2026-10-15 (01–10/10). Hợp lệ, nhưng kiểm lại các KM `AIR-OCT`/`AP-SEP` theo ngày thật (P2 check mock sẽ bắt).

### P1-5. `level`
- Sample BTC đều M1; bộ mình 73/97 là M2. Chỉ gán M2 khi kịch bản **bắt buộc** tool M2 (`pricing.quote_order`, `order.status`) hoặc simulator. Còn lại để M1, để TSR M1 phản ánh đúng.

### P1-7. Template giá khuyến mãi cũ và `success_if` của các ca `price_mismatch`
- Trace: SC-32/34 tạo đơn `SKU-AP-X` với 7.690.000 (`price_mismatch`, giá đúng 4.890.000); SC-68 tạo `SKU-AP-PRO` với 7.690.000 (giá đúng 7.990.000).
- Đối chiếu kịch bản: SC-32/34 kỳ vọng `SKU-AP-PRO` (KM AIR-OCT 7.690.000 hết hạn → 7.990.000). Giá trong template **đúng theo SKU kỳ vọng**. Lỗi nằm ở call_1 không gọi tên máy (P0-1), nên agent chọn AP-X rồi áp giá khách nhớ của AP-Pro.
- Luật graph: khi `order.create` trả `price_mismatch` thì không tạo lại trong cùng lượt; giá khách nhớ không phải báo giá. Đã rà các call `doi_khuyen_mai_het_han` (SC-31…34) và SC-68: lượt 1 khách đòi giá cũ, lượt 2 khách chấp nhận giá hiện tại. `success_if` kỳ vọng `order.create` với giá hiện tại ở lượt 2, nên **không mâu thuẫn** với luật.
- Quy tắc sinh (`lint_call_semantics` trong `gen_data.py` kiểm): ca đòi giá cũ phải có ít nhất một lượt sau, trong đó khách chấp nhận giá hiện tại. Nếu không, bỏ `order.create` khỏi `success_if` và dùng `tool_called: null` + `must_say_any` (giá hiện tại / "đã hết hạn").

## P1-6. Coverage so với 19 ca khó của bộ ẩn (DIEU-CHINH §11)

| Ca khó BTC | Bộ mình |
|---|---|
| Cuộc gọi **16 lượt, 4 sản phẩm**, >10 tr không COD, vượt ngân sách | **Thiếu**: tối đa 8 lượt/call. Cần 1–2 kịch bản 14–16 lượt, `lines` 4 SKU, `total_match_vnd`, COD bị từ chối → bank. |
| **Đổi sản phẩm hoàn chênh lệch** (`order.update action=exchange_product`) | **Thiếu**: chỉ có `exchange_size` (8) và `return` (1). |
| 3 phiên thông tin thay đổi + **hỏi trạng thái đơn** | Có `order.status` 1 ca; nên gộp vào kịch bản 3 phiên. |
| Các ca còn lại (chung SĐT, TTL 8 tháng, KM loại trừ size, ASR, PII, giá nhập, AI/xóa dữ liệu, chính sách cũ, ngày nghỉ, đối thủ, hết hàng) | Đã có |

## P2. Validator (thêm vào `eval/check_dataset.py`, chạy trước khi commit dataset)
1. **Mock replay**:
   - Với mọi `order.create`, `pricing_get_quote`/`quote_order(on=ngày call)` phải ra đúng `args_match.price_vnd` và `inventory_check` còn hàng.
   - Với `order.update`, variant mới phải còn hàng.
   - Với `schedule.callback` có giờ, `callback_at` sau mock phải khớp `must_say_any`.
   - (Đã chạy thử: 63/63 `order.create` hiện khớp giá mock.)
2. **Xác định duy nhất**: `args_match.sku` của call chốt phải được gọi tên trong `customer_turns` (call này hoặc call trước), hoặc là kết quả duy nhất của `catalog_search` theo slot.
3. **Whitelist key**: `success_if` chỉ chứa key trong `scenario_format.md`; `brief_must_contain` ⊆ trường HandoffBrief; `memory_expectation` value vô hướng (trừ `superseded`).
4. **Nhất quán outcome**:
   - `chuyen_may` ⇔ `tool_called: handoff.transfer`.
   - `chot_don` ⇒ `order.create`/`order.update`.
   - `schedule.callback` ⇒ lời khách có thời điểm.
5. `channel` ∈ {hotline, chat_fanpage, zalo_oa, web_chat}. `web_chat` chỉ có trong enum HandoffBrief, không có trong `scenario_format.md` → hỏi BTC, hoặc đổi 26 call sang 3 kênh chuẩn cho an toàn.
6. `ground_truth_facts` toàn bộ là giá trị vô hướng; field của `forbidden_claims` (dạng dict) phải có trong gt.

## Trạng thái 2026-11-21

Đã sửa trong generator (`gen_data.py`, `btc_cases.py`). Đã sinh lại offline (`--no-llm`) để kiểm, nhưng **chưa ghi đè** `data_gen/output/test_set`.

| Mục | Đã làm |
|---|---|
| P0-1 | Call_1 gọi tên mẫu (`air_call1`, M2 `consult`). Ngân sách ≥ giá ở mọi cuộc: `budget_for(max(giá call_1, giá call_2))` (SC-04, SC-09). SC-69 gọi rõ "AirPure Pro". Kiểm lại: mọi `args_match.sku` của `order.create` đều được khách gọi tên, trừ SC-78 (khách tả combo theo thành phần). |
| P0-2 | Bỏ `schedule.callback` generic. Lint: `schedule.callback` có `args_match` thì lời khách phải có thời điểm. |
| P0-3/4/5, P1-2 | `conform_call()` chạy cho mọi kịch bản, kể cả `btc_cases`. `brief_must_contain` chỉ còn tên trường HandoffBrief; cụm nội dung chuyển sang `scenarios_meta`. `memory_expectation` phẳng; `must_not_write` chuyển sang meta. `expected_outcome` thiếu hoặc `tu_van` được suy theo tool. `ground_truth_facts` dạng dict được làm phẳng thành `key_SKU`. `car_compatible` đổi thành `car_compatibility`. `promo_active="11-11"` đổi thành `promo_11-11_active`. Claim không có field trong gt chuyển sang meta. `also_ordered` thành list SKU (dict làm `reference_eval` lỗi khi tạo set). `trace_must_not_match` thành list (chuỗi bị lặp từng ký tự). |
| P1-1 | Danh từ theo ngành (`áo` / `giày`). Mã màu được nói thành chữ (`den` → `đen`). |
| P1-4 | Call sau chỉ còn `days_later`. `scenarios_inputs` mang thêm `days_later`. |
| P1-5 | `level` = M2 chỉ khi bắt buộc `pricing.quote_order` / `order.status` / đơn nhiều dòng / persona simulator M2. Kết quả: 88 M1, 9 M2. |
| P2-5 | Bỏ `web_chat`. Run cũ: cả 92 lượt `web_chat` đều `identity_resolution=invalid_input`, vì `channel_identity` (`web.xxxxxx`) bị ghi vào ô phone. Đây là nguồn của "hỏi lại SĐT" ở SC-01/SC-22. `eval/service.py` hiện trả 422 cho `web_chat`. |
| Theo graph | Graph tạo đơn ngay ở lượt khách đồng ý. Vì vậy lượt đồng ý phải mang địa chỉ + COD (`order_consent_line`); lượt trước chỉ hỏi giá (giống SAMPLE-01). |
| P2 | `lint_call_semantics()` trong `gen_data.py`: kênh, outcome ↔ tool, brief fields, memory/gt vô hướng, forbidden field ∈ gt, callback có thời điểm. |

Chưa làm: P1-3 (`delivery_days`, `list_price_vnd`), P1-6 (kịch bản 16 lượt, `exchange_product`).

Sinh lại bản thật (có LLM viết lại lời khách):
```powershell
python -m data_gen testset --level m2 --data-dir BTC-cap-nhat-11-2026 --out data_gen/output --provider openai --llm-temp 0.4
```

## Thứ tự làm
1. P0-1, P0-2 (sửa generator) → regenerate → chạy validator P2.
2. P0-3, P0-4, P0-5, P1-1, P1-2 (sửa `btc_cases.py`/template).
3. P1-3, P1-4, P1-5.
4. P1-6: thêm 2–3 kịch bản mới.
5. Chạy lại `reference_eval.py` trên trace cũ để ước lượng phần TSR/HR do lỗi testset, rồi chạy full run mới.

Kỳ vọng: chỉ riêng việc sửa testset (P0-1/2/3) đã gỡ khoảng 25 fail `schedule.callback` và vài fail `order.create`/HR do sản phẩm mập mờ. Phần fail còn lại là lỗi agent thật: nhiều call agent **không gọi** `order.create`/`order.update` dù khách đã chốt (SC-01/02/05/07/08/11/12/22/24), và SC-18 call_1 tra giá xong không tạo đơn.
