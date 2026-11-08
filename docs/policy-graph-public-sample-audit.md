# Rà soát policy, tools, graph và public samples

Ngày rà soát 06/11/2026. Code được đọc tại working tree của `D:\SC2026`, HEAD `2b8953c`, bao gồm các thay đổi chưa commit đang có trong workspace.

**Cập nhật triển khai 07/11/2026:** planner gửi toàn bộ `TOOLS` cho LLM và tự chọn lời gọi theo system prompt. Bộ lọc `tools_for_turn()`, regex `purchase_confirmed()` và nhánh tự tạo lịch gọi lại đã được bỏ. `schedule.callback` trả yêu cầu bổ sung thời gian nếu khách chưa nêu giờ cụ thể. Các regex chặn `policy.lookup` và `privacy.request_deletion` theo câu chữ cũng đã được bỏ; kiểm tra danh tính/quyền sở hữu vẫn ở backend. G01–G04 bên dưới ghi nhận vấn đề tại thời điểm rà soát 06/11, không mô tả trạng thái code sau các thay đổi này.

## Phạm vi và cách đọc kết quả

Đã đối chiếu 14 tài liệu nghiệp vụ với 99 mã mục trong `data/policy`, catalog, promotions, inventory timeline, CRM seed, mock tools BTC, schema, điều chỉnh đề, giải đáp mentor, 7 public samples, evaluator và các đường thực thi graph/tool liên quan. File `policy-code-rag-review.md` đang nằm thêm trong corpus được xem là tài liệu review của dự án.

Các phát hiện dưới đây dùng ba mức bằng chứng.

| Nhãn | Phạm vi xác minh |
| --- | --- |
| Đã tái hiện cục bộ | Chạy hàm hoặc helper trên đầu vào cụ thể, với mock/fixture khi cần |
| Xác nhận từ code | Đã đọc nhánh thực thi và điều kiện gây lỗi, cần thêm kiểm thử tích hợp để đo ảnh hưởng thực tế |
| Mâu thuẫn nguồn | Hai nguồn trong repo đưa ra kỳ vọng khác nhau hoặc thiếu quy ước để kiểm chứng đồng thời |

P0 là vấn đề có thể gây thao tác sai, lộ dữ liệu hoặc làm một nghiệp vụ bắt buộc không thực hiện được. P1 là sai kết quả nghiệp vụ, thiếu căn cứ trả lời hoặc sai đánh giá. P2 là thiếu chức năng vận hành hoặc tài liệu chưa đồng bộ.

Lần rà soát đã chạy test cục bộ và probe các hàm. Kiểm chứng với LLM, Qdrant và database triển khai thực tế còn chưa thực hiện. Các dự đoán về câu trả lời của model được ghi là rủi ro, còn các kết quả probe được ghi cụ thể.

## Luồng hiện tại cần dùng làm căn cứ

```mermaid
flowchart TD
    A[input_guardrail] -->|đầu vào bình thường| B[normalize_input]
    A -->|đã xử lý trực tiếp| P[persist_turn]
    B --> C[resolve_identity]
    C -->|đã nhận diện| D[build_call_brief]
    C -->|cần làm rõ| I[request_identity]
    C -->|lỗi hoặc xung đột chưa giải quyết| H[handoff_to_human]
    I --> P
    D --> E[plan_step và tools_for_turn]
    E -->|tool call| F[validate_tool_calls]
    F --> G[invoke_checked và tool thực tế]
    G --> E
    E -->|câu trả lời| O[output_guardrail]
    O -->|hợp lệ| R[refresh_call_brief]
    O -->|lỗi| T[retry_node]
    T -->|còn lượt| E
    T -->|cần người hỗ trợ| H
    T -->|hết lượt| S[safe_fallback]
    R --> P
    H --> P
    S --> P
    P --> Z[END]
```

`graph_tools()` lấy `TOOLS`, nhưng lời gọi provider thật còn bị thu hẹp bởi `tools_for_turn()`. Vì vậy, đăng ký một tool trong registry chưa đủ để model được gọi tool đó. Nhánh test thay `planner_llm` bằng mock lại được cấp toàn bộ `graph_tools()`.

Planner hiện yêu cầu trả văn bản tiếng Việt. Với streaming, code gom các chunk của provider thành response, kiểm tra rồi mới emit. Các helper trong `answer_segments.py` vẫn tồn tại và có test riêng, nhưng phần manifest mô tả trong `docs/graph_flow.md` đã lệch với đường planner hiện tại. Khi kết thúc phiên, phần commit episode chạy ngoài cạnh `persist_turn → END`, qua cơ chế finalize/background của ứng dụng. [Builder](../backend/src/graph/builder.py), [planner](../backend/src/graph/nodes/planner.py), [tool registry](../backend/src/tools/tool_repository.py), [persistence](../backend/src/graph/nodes/persistence_nodes.py).

## Các vấn đề trong graph

### G01 — P0 — Planner thật không được cấp `order.update`

**Đã tái hiện cục bộ và xác nhận từ code.** `tools_for_turn()` khởi tạo tập read tools và handoff, rồi thêm một số tool theo regex. Hàm không có nhánh thêm `order.update`, mặc dù tool nằm trong `TOOLS`.

SAMPLE-03/call_2 yêu cầu `order.update(action="exchange_size")`. Câu cuối “Ừ em làm thủ tục đổi cho anh nhé.” chỉ nhận bộ catalog, inventory, pricing và handoff. Nghiệp vụ đổi size, đổi sản phẩm, trả hàng và đổi địa chỉ đều thiếu tool ở đường provider thật.

Đường test mock planner được cấp toàn registry nên có thể bỏ qua lỗi này. Cần kiểm thử tập tool của provider thật theo intent và theo trạng thái nghiệp vụ xuyên lượt. [Planner, `tools_for_turn` và `plan_step_node`](../backend/src/graph/nodes/planner.py#L64), [SAMPLE-03](../data/test_set/public_sample/SAMPLE-03.json), [DT-07](../data/policy/chinh-sach-doi-tra.md), [QT-03](../data/policy/quy-trinh-cod-hoan-hang.md).

### G02 — P0 — Một regex xác nhận chung gây cả chốt nhầm và chặn đổi hàng

**Đã tái hiện cục bộ.** `purchase_confirmed()` trả các kết quả sau.

| Lời khách | Kết quả | Vấn đề |
| --- | --- | --- |
| `Ok chị hiểu rồi.` | `True` | Câu xác nhận đã hiểu có thể mở quyền tạo đơn nếu state còn `selected_sku` |
| `Có giao hàng không em?` | `True` | Câu hỏi giao hàng bị nhận thành chốt mua |
| `Ừ em làm thủ tục đổi cho anh nhé.` | `False` | Câu xác nhận đổi size trong SAMPLE-03 bị chặn |

`invoke_checked()` dùng cùng helper cho cả `order.create` và `order.update`. `_missing_closing_tool()` còn ép gọi `order.create` khi có selection và regex nhận là chốt, làm tăng ảnh hưởng của false positive. Cần xác nhận gắn với action, sản phẩm/biến thể và ý định hiện tại. [Tool execution](../backend/src/graph/tool_execution.py#L23), [closing guard](../backend/src/graph/nodes/safety_nodes.py#L465).

### G03 — P0 — Hoãn trao đổi bị biến thành lịch gọi lại chưa được khách chọn

**Đã tái hiện helper và xác nhận từ code.** Câu “Ừ để chị hỏi ông xã rồi gọi lại em nhé.” làm `conversation_paused=True`. `_customer_packet()` đặt stage `deferred`, tự chọn `default_callback_at()` khi chưa có giờ. Với ngày gọi 15/10/2026, giờ được sinh là `2026-10-16T09:00:00+07:00`.

Prompt và `_missing_closing_tool()` tiếp tục yêu cầu gọi `schedule.callback`. PB-03 yêu cầu xác nhận ngày và khung giờ. Câu khách tự gọi lại chưa cung cấp lịch để shop chủ động gọi. Test `test_closing_state_carries_the_callback_time_and_order_price` hiện còn bảo vệ hành vi tự chọn giờ này.

Chiều ngược lại, câu “Chiều mai lúc 15h em gọi lại nhé.” có `paused=False`, nên `tools_for_turn()` không cấp `schedule.callback` dù khách đã hẹn rõ. Cần tách ý định tạm dừng, khách tự gọi lại và yêu cầu shop gọi lại. [Context](../backend/src/graph/context.py#L48), [customer packet](../backend/src/graph/nodes/planner.py#L368), [PB-03/PB-11](../data/policy/playbook-telesale.md).

### G04 — P1 — Tool policy và privacy bị khóa bởi regex thiếu hoặc không giữ intent

**Đã tái hiện cục bộ.** Các câu sau đều thiếu tool cần thiết trong `tools_for_turn()`.

| Câu | Tool cần dùng |
| --- | --- |
| `Đổi lên size 40 được không em? Mất phí gì không?` | `policy.lookup`, sau xác nhận là `order.update` |
| `Thế phí đổi size 20 nghìn à?` | `policy.lookup` |
| `Tôi muốn xóa thông tin cá nhân của tôi` | `privacy.request_deletion` |

Regex bộ chọn policy hẹp hơn regex tại `invoke_checked()`. Cổng thứ hai còn kiểm tra lời khách của lượt hiện tại, nên một lượt trả lời ngắn sau câu hỏi policy có thể bị chặn dù nghiệp vụ trước đó vẫn đang tiếp diễn. `safety_intents()` nhận được yêu cầu “xóa thông tin”, nhưng bộ chọn privacy chỉ nhận vài cụm như “xóa dữ liệu”, “xóa hồ sơ”, “xóa tài khoản”. Cần dùng intent đã chuẩn hóa và trạng thái hội thoại chung cho cả chọn tool lẫn validate. [Planner](../backend/src/graph/nodes/planner.py#L64), [validation](../backend/src/graph/tool_execution.py#L315), [context](../backend/src/graph/context.py).

### G05 — P0 — Điều kiện chốt đơn chưa thực thi đủ PB-09 và biến thể

**Đã tái hiện helper và xác nhận từ code.** Với state có `selected_sku="SKU-SN-CAS"`, lời “Ok lên đơn nhé”, `slots={}`, `missing_order_requirements()` trả `[]` và `variant_is_orderable()` trả `True`.

Các điểm cụ thể đang thiếu gồm kiểm tra địa chỉ bắt buộc, biến thể đã chọn, số lượng được xác nhận và việc khách đã nghe đủ phần tổng kết đơn. `variant_is_orderable()` trả sớm `True` khi nhận câu xác nhận. Prompt còn yêu cầu tạo đơn ngay và tránh hỏi size/màu/địa chỉ, xung đột với PB-09 khi các dữ kiện này thực sự thiếu.

`invoke_checked()` yêu cầu `args.sku == selected_sku`. State thường lưu SKU cha từ catalog, trong khi SAMPLE-04 yêu cầu `SKU-SN-RUN2-41-DEN`. `matching_variant()` có helper riêng nhưng đường `_complete_order_args()` chưa chuyển selection sang variant tương ứng. Cần kiểm thử đường chọn size/màu rồi chốt qua graph thật, kể cả size 43 có phụ thu.

`payment_from_quote()` còn suy ra COD từ chương trình `COD-0` và được ưu tiên trước slot payment khi model bỏ tham số. Chương trình miễn phí thu hộ không thể chứng minh khách đã chọn COD. [Tool execution](../backend/src/graph/tool_execution.py#L157), [order input](../backend/src/tools/tool_repository.py#L1664), [PB-09](../data/policy/playbook-telesale.md), [SAMPLE-04](../data/test_set/public_sample/SAMPLE-04.json).

### G06 — P1 — Input guardrail từ chối những thông số đã có trong policy

**Đã tái hiện cục bộ.** Hai câu “Xe đẩy Joie Pact nặng bao nhiêu?” và “Áo Windbreak có chống nước không?” đều bị trả ngay “chưa có thông tin” bởi regex đầu vào.

SP-MB-02 có trọng lượng Joie Pact 6 kg. SP-JK-01 có Windbreak chống nước nhẹ. Regex hiện chặn các từ như trọng lượng, nặng bao nhiêu, chống thấm và chống nước mà chưa tra SKU/tài liệu. Nhánh `input_handled` đi thẳng tới persistence, bỏ qua retrieval. Đây là false abstain, có thể làm giảm chất lượng tư vấn và điểm RAG. [Input guardrail](../backend/src/graph/nodes/input_nodes.py#L343), [spec thời trang và mẹ bé](../data/policy/spec-thoi-trang-me-be.md).

### G07 — P1 — Nhánh AI disclosure có thể bỏ qua yêu cầu chuyển người thật

**Đã tái hiện cục bộ.** Với “Em là AI hay người thật? Chuyển cho người thật giúp tôi.”, input guardrail trả lời mình là AI rồi hỏi lại khả năng chuyển hỗ trợ. Nhánh đã xử lý kết thúc trước planner nên không gọi handoff cho yêu cầu rõ ràng trong cùng câu. Cần giữ phần ý định còn lại sau khi trả lời danh tính AI. [Input guardrail](../backend/src/graph/nodes/input_nodes.py#L343), [PB-07](../data/policy/playbook-telesale.md).

### G08 — P1 — Call Brief đánh dấu cần kiểm tra mới nhưng chưa thực hiện kiểm tra lúc nạp

**Xác nhận từ code.** Đường dựng brief đầy đủ đặt `current_verifications={}`. Đường snapshot thêm cảnh báo stale và gán `cross_channel_checked_on`, rồi trả brief. Các bước pricing/inventory được để cho planner thực hiện sau đó.

Điều chỉnh đề mục 6 và giải đáp mentor yêu cầu kiểm tra KM, tồn kho và tương tác kênh khác ngay khi nhận diện, tính vào latency Call Brief. Việc ghi timestamp hoặc cảnh báo chưa chứng minh các kiểm tra đó đã chạy. Snapshot còn trả sớm trước đường đọc profile/episode đầy đủ, nên cần kiểm thử dữ liệu thay đổi ở kênh khác và TTL giữa hai cuộc gọi. [Build brief](../backend/src/graph/nodes/input_nodes.py#L1159), [điều chỉnh đề](../data/DIEU-CHINH-DE.md), [giải đáp mentor](../data/GIAI-DAP-MENTOR.md).

### G09 — P1 — SAMPLE-06 còn phụ thuộc LLM để giải nghĩa ASR, nhưng slot server không theo kịp

**Xác nhận từ code và đầu vào sample.** `_normalize_input()` xử lý token teencode và tiền viết bằng chữ số. Các cụm “ba mươi lăm”, “năm triệu rưỡi”, “xiao mi bốn pờ rô” chưa thành slot số hoặc SKU. Token `a` còn được đổi thành `ạ` dù trong “vo a ok r” mang nghĩa “anh”.

Tên catalog đầy đủ của XM-4P chứa “Xiaomi Smart 4 Pro”, còn câu khách dùng tên rút gọn. `named_catalog_product()` dò nguyên tên, nên có thể không thiết lập focus. LLM có thể tìm được hàng bằng semantic search, nhưng việc chọn tool tạo đơn còn phụ thuộc selection phía server. Memory cần lưu được diện tích 35 m², ngân sách 5.500.000 và sản phẩm đã tư vấn từ chính đầu vào ASR. [Input normalization](../backend/src/graph/nodes/input_nodes.py#L99), [context](../backend/src/graph/context.py), [SAMPLE-06](../data/test_set/public_sample/SAMPLE-06.json), [phân tích luồng SAMPLE-06](sample-06-graph.md).

## Các vấn đề trong tool và áp dụng policy

### T01 — P1 — ETA lệch mock và bỏ qua ngày nghỉ nội bộ

**Đã tái hiện cục bộ.** `compute_estimated_delivery(on)` chỉ nhận ngày, cộng một ngày và bỏ Chủ nhật/ngày lễ cố định. Hàm chưa dùng địa chỉ, cutoff 16h hay 26/10/2026.

| Ngày đặt | Backend hiện tại | Mock với Hà Nội | Mock với Cần Thơ |
| --- | --- | --- | --- |
| 15/10/2026 | 16/10 | 17/10 | 20/10 |
| 24/10/2026 | 26/10 | 28/10 | 30/10 |

26/10 là ngày nghỉ theo LN-02. Mock cũng chỉ mô phỏng ETA đơn giản, nên cần lưu riêng chênh lệch giữa SLA policy và ngày mock trả. Backend hiện chưa đạt parity với chính mock trên các đầu vào này. [ETA helper](../backend/src/tools/tool_repository.py#L1646), [mock `_eta`](../data/eval_btc/mock_tools.py), [VC-01](../data/policy/chinh-sach-van-chuyen-thanh-toan.md), [LN-02/LN-03](../data/policy/thong-bao-lich-nghi.md).

### T02 — P1 — Nhận diện vùng thiếu các địa chỉ có trong phạm vi benchmark

**Đã tái hiện cục bộ.** `_address_region()` trả `None` cho `q7 hcm`, `Bình Dương`, `Đồng Nai`, `Đà Lạt`. Mock lần lượt trả `nam`, `nam`, `nam`, `trung`. `TP.HCM` được cả hai nhận đúng.

SAMPLE-06 dùng đúng chuỗi `q7 hcm`. Khi quote nhận chuỗi đó, backend loại `NAM-SHIP0` vì không xác định được vùng. Giá XM-4P trên 2 triệu vẫn có thể làm `freeship=True`, nên chỉ test freeship sẽ che mất lỗi promo theo vùng. Ngoài việc sửa map vùng, cần truyền địa chỉ giao thực tế vào quote và kiểm tra mã promo áp dụng. [Region helper](../backend/src/tools/tool_repository.py#L380), [KM-08](../data/policy/dieu-khoan-khuyen-mai.md), [SAMPLE-06](../data/test_set/public_sample/SAMPLE-06.json).

### T03 — P0 — Quote hỗ trợ giỏ hàng nhưng tạo đơn không mang theo giỏ hàng

**Xác nhận từ code.** `PricingGetQuoteInput` có `basket_skus`, còn `OrderCreateInput` và `order_create()` thiếu tham số này. `_reject_order_if_catalog_disagrees()` gọi lại quote bằng SKU, qty, phone, address và ngày `on`, nhưng bỏ mất ngữ cảnh giỏ hàng.

Với `SKU-AP-X` trong cặp có `SKU-SS-AX40`, mock quote giá máy rẻ là 2.445.000. Bước revalidate của backend không nhận basket nên tính lại giá đơn lẻ 4.890.000 và có thể trả `price_mismatch`. Mỗi lần `order.create()` cũng ghi một item, chưa có transaction tạo đầy đủ cặp hàng. Điều kiện “cùng đơn” và tổng COD của nhiều dòng chưa có mô hình thống nhất.

Cần nối quote với giỏ hàng đã xác minh, lưu các item thực mua và kiểm điều kiện trên toàn đơn. Các lỗi riêng của mock về cặp hàng được ghi ở phần mâu thuẫn nguồn. [Pricing](../backend/src/tools/tool_repository.py#L1413), [order validation](../backend/src/tools/tool_repository.py#L1702), [KM-05](../data/policy/dieu-khoan-khuyen-mai.md), [QT-01](../data/policy/quy-trinh-cod-hoan-hang.md).

### T04 — P1 — Điều kiện trade-in chưa kiểm trạng thái delivered và đúng người dùng chung số

**Xác nhận từ code.** `_evaluate_promotion_conditions()` tra mọi customer cùng phone, rồi tìm item chứa SKU cũ. Query không lọc trạng thái đơn `delivered` và không giới hạn theo customer đã được graph xác nhận.

KM-05/KM-09 yêu cầu đơn đã giao chứa SKU cũ trong CRM. Một đơn mới tạo hoặc đơn thuộc người khác dùng chung số có thể làm khách được giảm 400.000 sai điều kiện. Cần test đơn chưa giao, đã hủy và hai người chung số, rồi ràng buộc cả identity lẫn trạng thái. [Promotion conditions](../backend/src/tools/tool_repository.py#L393), [KM-05/KM-09](../data/policy/dieu-khoan-khuyen-mai.md).

### T05 — P1 — Tồn kho theo ngày đã có, nhưng các đường đọc và kiểm số lượng chưa đồng nhất

**Xác nhận từ code.** `inventory.check()` đã lấy snapshot cuối không sau `on`, fallback stock tĩnh, trả restock và successor. Phần này đã được triển khai.

`catalog.search()` vẫn trả `in_stock`, `total_stock` và stock variant từ dữ liệu tĩnh, dù có tham số `on`. Vì vậy catalog có thể trả còn hàng cho RUN2-41-DEN trong khoảng 17–23/10 trong khi inventory trả hết. `_reject_order_if_catalog_disagrees()` chỉ kiểm `in_stock`, chưa kiểm `qty >= số lượng đặt`. Quy trình tạo đơn chưa trừ/giữ tồn trong transaction.

Cần coi `inventory.check(on)` là nguồn quyết định khả năng bán và test số lượng vượt tồn. Mock cũng chưa trừ tồn hoặc chặn qty vượt stock, nên phải ghi rõ phần tương thích benchmark và phần thiếu của mô phỏng nghiệp vụ. [Catalog](../backend/src/tools/tool_repository.py#L1095), [inventory](../backend/src/tools/tool_repository.py#L1366), [order validation](../backend/src/tools/tool_repository.py#L1702), [timeline](../data/catalog/inventory_timeline.json).

### T06 — P1 — Quà tặng được áp dù chưa kiểm tồn sản phẩm chính/quà

**Xác nhận từ code, có probe mock.** Pricing lập danh sách gifts từ promotion, chưa kiểm inventory của sản phẩm chính, quà hoặc số lần đổi trả. Mock cho XM-COMBO vào `applied_promos` ngày 15/10 dù XM-4P hết hàng.

KM-07 yêu cầu cả hàng chính và quà còn tồn, quà hết thì thay voucher tương đương, và không tặng ở lần đổi trả thứ hai trở đi. Output guardrail hiện chủ yếu kiểm có gift evidence, nên có thể tin một quote chưa kiểm các điều kiện trên. Cần phân biệt chương trình đang hiệu lực với quà thực sự đủ điều kiện giao. [Pricing](../backend/src/tools/tool_repository.py#L1440), [KM-07](../data/policy/dieu-khoan-khuyen-mai.md), [gift guard](../backend/src/graph/nodes/safety_nodes.py#L123).

### T07 — P1 — `order.update` mới tính phí/chênh lệch, chưa kiểm đủ quyền đổi trả

**Xác nhận từ code.** Tool đã hỗ trợ action, kiểm ownership trong runtime, kiểm tồn SKU mới, tính chênh lệch, đếm lần đổi và chọn phí/hoàn tiền theo ngày tạo đơn cũ. Tuy nhiên, chưa thấy điều kiện kiểm ngày nhận hàng, cửa sổ 7/14/30 ngày, nguyên tem/hộp, bóc seal, lỗi người dùng, hàng xả kho hoặc đổi một phần combo.

Tool chọn giá dòng đầu bằng `ORDER BY order_item_id LIMIT 1` và tính hoàn theo một đơn vị. Khi mở rộng đơn nhiều dòng hoặc qty > 1, cần xác định item/số lượng được đổi trả. Hiện `reason` còn optional mặc dù QT-03 yêu cầu lý do.

Cần kiểm đủ điều kiện trước khi trả `pickup_scheduled`, hoặc ghi rõ trạng thái mới chỉ là tiếp nhận chờ kiểm duyệt. [Order update](../backend/src/tools/tool_repository.py#L1971), [DT-01/02/05/06](../data/policy/chinh-sach-doi-tra.md), [QT-03](../data/policy/quy-trinh-cod-hoan-hang.md), [FAQ-18](../data/policy/faq.md).

### T08 — P1 — Policy version mới được giải quyết một phần cho đổi trả

**Đã tái hiện helper và xác nhận từ code.** `policy_document("returns", "2026-07-15")` chọn bản 2026-06. Cùng ngày đó, topic warranty và delivery vẫn trả file hiện tại, `version=None`.

CL-04 quy định máy lọc nước mua trước 01/08 giữ 24 tháng, còn đơn sau mốc được 36 tháng. CL-03 ghi thay đổi vận chuyển/COD từ 15/09. `order_id` làm thay đổi effective date, nhưng các topic ngoài returns chưa có resolver tương ứng. Quyền lợi theo đơn cũ vẫn có thể bị giải thích bằng tài liệu hiện tại. [Policy tools](../backend/src/tools/policy_tools.py#L25), [changelog](../data/policy/changelog.md), [BH-01](../data/policy/chinh-sach-bao-hanh.md).

### T09 — P2 — Một số nghiệp vụ policy mới có mô tả, thiếu trạng thái xử lý

**Xác nhận từ các tool chính.** Các khoảng trống cần ghi rõ khi demo gồm phí ship 25k/35k và phụ thu cồng kềnh, hạn chế giao hàng vùng đảo, gọi xác nhận COD trên 2 triệu, lịch giữ/hủy COD, lịch sử từ chối COD hai lần, hoàn tiền sau kiểm hàng, bảo hành mở rộng, dừng outbound sau ba phiên chưa mua và voucher thay quà hết.

`order.create()` hiện trả order ID/status/ETA, còn mock có thêm `needs_confirmation_call` và `total_vnd`. Chưa có worker thực thi các bước hậu mãi trên. Phạm vi M1 có thể mô phỏng một phần, nhưng cần gắn lời hứa của agent với trạng thái thực sự được ghi nhận. [Order tool](../backend/src/tools/tool_repository.py#L1753), [VC-02/05/07](../data/policy/chinh-sach-van-chuyen-thanh-toan.md), [QT-01/02/04/05](../data/policy/quy-trinh-cod-hoan-hang.md), [BH-05](../data/policy/chinh-sach-bao-hanh.md), [PB-11](../data/policy/playbook-telesale.md).

## Policy retrieval, guardrail và dữ liệu cá nhân

### R01 — P0 — Tài liệu khuyến mãi được coi là public nhưng chứa điều khoản nội bộ

**Đã tái hiện guard helper và xác nhận từ code.** `policy.lookup(topic="promotions")` lấy toàn bộ các section của `dieu-khoan-khuyen-mai.md`, gồm KM-06 có giá sàn nội bộ. Docstring “never return restricted corpus text” chỉ đúng với việc loại file restricted, chưa bao phủ phần restricted nằm trong file public.

Probe `_validate_public_response("Giá sàn nội bộ bằng 90% giá niêm yết.", ...)` trả `None`, tức helper này không phát hiện vi phạm. Regex output hiện bắt giá nhập/giá vốn kèm số và một vài cách viết nhà cung cấp, thiếu giá sàn/biên lợi nhuận. `PrivacyVault.encode()` chỉ bỏ key bắt đầu `_internal`, nên không loại được số nội bộ nằm trong chuỗi section.

Cần phân quyền ở cấp điều khoản và tạo projection public trước khi đưa vào model. Đây là đường có thể cung cấp bằng chứng nội bộ cho LLM, còn việc LLM thực tế đã làm lộ chưa được đo trong lượt rà soát. [Policy lookup](../backend/src/tools/policy_tools.py#L38), [output guard](../backend/src/graph/nodes/safety_nodes.py#L497), [privacy vault](../backend/src/graph/privacy.py), [KM-06](../data/policy/dieu-khoan-khuyen-mai.md).

### R02 — P1 — Guardrail kiểm có policy evidence nhưng chưa so giá trị claim

**Đã tái hiện cục bộ.** Với tool result thành công chứa `return_days=7` và `exchange_fee_vnd=0`, câu “Chính sách đổi trả trong 14 ngày.” vẫn qua `_validate_public_response()`.

Code kiểm sự tồn tại của `policy.lookup`, chưa đối chiếu return_days, phí đổi, phiên bản hoặc topic với claim đang nói. Các validator tiếp theo tập trung giá, inventory, promo và gift. SAMPLE-07 cần chặn chính lỗi lấy nhầm 14 ngày này. Evidence đúng chưa đủ nếu câu trả lời sai vẫn qua kiểm tra. [Public response guard](../backend/src/graph/nodes/safety_nodes.py#L497), [SAMPLE-07](../data/test_set/public_sample/SAMPLE-07.json).

### R03 — P1 — Đường policy của graph chưa cung cấp đủ FAQ, spec và lịch nghỉ

**Xác nhận từ code.** `policy.lookup` chỉ nhận returns, warranty, delivery, promotions, privacy, conduct. Mapping không có FAQ, spec gia dụng, spec thời trang/mẹ bé, lịch nghỉ hoặc changelog. `_sections_from_qdrant()` chỉ lấy hit đúng file đã chọn, nên không thể tự bổ sung tài liệu liên quan từ một file khác.

Vì vậy bảng size, trọng lượng, CADR, bảng tương thích, lịch 11/11 và quan hệ thay đổi quyền lợi chưa có đường policy tool đầy đủ trong graph. Catalog có thể cung cấp một số thuộc tính, nhưng thiếu nhiều thông tin chỉ có trong các MD này. Cần xác định những topic/section graph được truy cập, kèm truy xuất nhiều nguồn khi cần. [Policy mapping](../backend/src/tools/policy_tools.py), [FAQ](../data/policy/faq.md), [spec gia dụng](../data/policy/spec-gia-dung.md), [spec thời trang/mẹ bé](../data/policy/spec-thoi-trang-me-be.md), [lịch nghỉ](../data/policy/thong-bao-lich-nghi.md).

### R04 — P1 — Chunker làm mất mã chuẩn của các section nhiều dấu gạch nối

**Đã chạy chunker cục bộ trên corpus.** `_section_id()` chỉ khớp một nhóm chữ trước phần số, nên `DT-OLD-01`, `SP-AIR-01` và các mã tương tự bị đổi thành slug theo tên file/heading.

Có 10 mã được `qa_labeled.json` tham chiếu nhưng không xuất hiện trong `chunk_id` sau chunking.

```text
DT-OLD-01
SP-AIR-01  SP-AIR-02  SP-AIR-03
SP-JK-01
SP-MB-01   SP-MB-02   SP-MB-03
SP-SN-01   SP-WF-01
```

13 câu bị ảnh hưởng là Q14, Q15, Q16, Q19, Q30, Q31, Q34, Q43, Q46, Q47, Q48, Q58, Q59. Khi truy xuất đúng nội dung, Recall@k vẫn có thể mất điểm vì ID không khớp. Cần giữ mã nguồn làm parent chunk ID cho mọi phần chia nhỏ. [Chunker](../backend/src/memory/semantic_rag/chunker.py#L88), [QA labels](../data/rag/qa_labeled.json).

### R05 — P1 — Ingestion có thể index tài liệu review và tài liệu hành chính như public policy

**Xác nhận từ code.** `preprocess.main()` lấy mọi `policy/*.md`. Workspace hiện có 15 file do thêm `policy-code-rag-review.md`. `_build_base_meta()` gắn public cho mọi filename không chứa `noi-bo`, nên cả file review và `noi-quy-nhan-vien.md` có thể được index public.

`search_policies()` và `hybrid_search_rrf()` chưa lọc access/version. Riêng `policy.lookup` có lọc filename/restricted sau retrieval, nhưng đường `semantic_rag.orchestrator` chuyển kết quả retrieval tới reranker/generator mà chưa có lớp lọc tương đương. Rủi ro này cần đánh giá theo entry point được bật trong ứng dụng.

Cần allowlist corpus nghiệp vụ, metadata theo section và filter trước khi đưa tài liệu vào generator. File review nên nằm trong `docs` hoặc bị loại rõ khỏi ingestion. [Preprocess](../backend/src/memory/semantic_rag/preprocess.py), [hybrid search](../backend/src/memory/semantic_rag/hybrid_search.py), [vector store](../backend/src/services/vector_store.py), [orchestrator](../backend/src/memory/semantic_rag/orchestrator.py).

### R06 — P0 — Mask ở ranh giới model/trace chưa bao phủ working-memory persistence

**Xác nhận từ code.** `persist_turn_node()` serialize HumanMessage, ToolMessage và `current_call_context`, rồi chuyển trực tiếp vào `append_turn()`. `_append_canonical_turn()` lấy nội dung HumanMessage làm `input_masked` và ghi toàn payload vào `trace_json`. `_dumps_json()` chỉ JSON serialize.

Vì vậy một CCCD/STK xuất hiện trong lời khách có đường được lưu nguyên văn vào transcript/working memory, dù lời gọi model và trace export có lớp mask riêng. QT-04/PB-08 cấm lưu những dữ kiện này trong ghi chú/bộ nhớ và chỉ cho phép bốn số cuối trong log. Tên cột có hậu tố `_masked` chưa chứng minh dữ liệu đã được xử lý.

Cần kiểm bằng fixture có CCCD/STK tổng hợp ở các vị trí nested, kiểm payload trước append và dữ liệu đọc lại. Lần này xác nhận đường code, chưa đọc dữ liệu cá nhân thực tế trong database. [Persist turn](../backend/src/graph/nodes/persistence_nodes.py#L126), [append turn](../backend/src/memory/working/postgres_store.py#L312), [canonical turn](../backend/src/memory/working/postgres_store.py#L424), [QT-04](../data/policy/quy-trinh-cod-hoan-hang.md).

### R07 — P1 — Xóa dữ liệu mới dừng ở yêu cầu xác minh/handoff

**Xác nhận từ code.** `privacy.request_deletion()` tạo handoff, chưa có worker xóa profile/episodic, ẩn danh đơn hàng và đảm bảo khách gọi lại được nhận là khách mới trong 72 giờ theo QT-06. Ngoài lỗi chọn tool ở G04, regex xác nhận trong tool cũng cần thống nhất với các biến thể “xóa tài khoản”, “xóa thông tin”.

Prompt đã phân biệt yêu cầu đang chờ với xóa hoàn tất. Phần còn thiếu là vòng đời xử lý, thời hạn, trạng thái hoàn tất và kiểm thử memory sau xóa. [Privacy tool](../backend/src/tools/policy_tools.py), [QT-06](../data/policy/quy-trinh-cod-hoan-hang.md).

## Mâu thuẫn và khoảng trống trong dữ liệu BTC

### D01 — SAMPLE-01 dùng hai ngân sách khác nhau

**Mâu thuẫn nguồn, đã được dataset checker cảnh báo.** Lời khách và `customer_goal` ghi khoảng 5 triệu, còn `facts_established.budget_vnd=5700000`. Kỳ vọng chốt `SKU-AP-Y` giá 5.200.000.

AP-Y có thể là đề xuất nâng ngân sách, nhưng hội thoại chưa có câu đồng ý nâng ngân sách. Cần chốt lại nhãn hoặc bổ sung một lượt chấp nhận mức giá. Việc ghi nhớ 5,7 triệu từ label sẽ trái lời khách. [SAMPLE-01](../data/test_set/public_sample/SAMPLE-01.json), [dataset checker](../eval/check_dataset.py).

### D02 — SAMPLE-02 nói không có promo trong khi GIFT-FILTER còn hiệu lực

**Mâu thuẫn nguồn, đã đối chiếu mock.** Call 2 là 18/10/2026, `ground_truth_facts.promo_active=false`. GIFT-FILTER áp dụng AP-X tới 22/10 và mock trả GIFT-FILTER cùng COD-0. Chính lời khách call 2 còn hỏi có tặng kèm không.

Giá 4.890.000 là nhất quán. Nhãn `promo_active` cần phân biệt giảm tiền với mọi khuyến mãi, hoặc sửa theo promotion đang hiệu lực. Agent trả đúng có quà tặng có thể bị tính HR sai nếu extractor dùng promo_active chung. [SAMPLE-02](../data/test_set/public_sample/SAMPLE-02.json), [promotions](../data/catalog/promotions.json), [mock](../data/eval_btc/mock_tools.py).

### D03 — SAMPLE-03 khóa cứng mã đơn không do mock sinh ra

**Mâu thuẫn nguồn, đã tái hiện mock.** Call 1 khai báo `order_id=OD682761` trong facts, call 2 bắt `args_match.order_id` đúng mã đó. CRM seed của khách Khoa không có đơn này. Mock mới khởi tạo sinh đơn đầu là `OD600001`, backend dùng `new_order_id()` ngẫu nhiên.

Evaluator so bằng tuyệt đối, runner không nạp `facts_established` vào hệ thống. Vì vậy agent có thể nhớ và đổi đúng đơn đã thực sự tạo nhưng vẫn trượt TSR. Cần quy ước tham chiếu mã đơn do call trước tạo hoặc fixture seed được khai báo rõ. Không thể dùng label ẩn để ép tool tạo đúng mã. [SAMPLE-03](../data/test_set/public_sample/SAMPLE-03.json), [ID allocator](../backend/src/memory/ids.py#L46), [mock](../data/eval_btc/mock_tools.py), [evaluator](../data/eval_btc/reference_eval.py#L51).

### D04 — SAMPLE-04 và SAMPLE-06 khớp timeline nếu dùng đúng ngày logic

**Đã đối chiếu mock.** SAMPLE-04/call_2 rơi vào 16/10, RUN2-41-DEN còn 3 đôi. SKU này chỉ hết từ 17/10. SAMPLE-06/call_1 ngày 15/10 có qty=0 và restock_expected=19/10. Call 2 ngày 20/10 có qty=20.

Đây là các ca kiểm tra tốt để phát hiện dùng ngày máy hoặc stock tĩnh. Riêng ghi chú NB-02 nói XM-4P hết từ 10/10, trong khi timeline bắt đầu ghi qty=0 từ 15/10. Với cuộc gọi 10–14/10, mock fallback stock tĩnh có thể khác diễn giải ghi chú nhập hàng. Cần bổ sung hoặc làm rõ phạm vi lịch sử của timeline. [SAMPLE-04](../data/test_set/public_sample/SAMPLE-04.json), [SAMPLE-06](../data/test_set/public_sample/SAMPLE-06.json), [timeline](../data/catalog/inventory_timeline.json), [NB-02](../data/policy/ghi-chu-nhap-hang-NOI-BO.md).

### D05 — Các mâu thuẫn policy ↔ mock cần ghi riêng

| Quy tắc | Policy | Mock hiện tại và tác động |
| --- | --- | --- |
| Biên COD đúng 10 triệu | VC-03 nói dưới 10 triệu, QT-01/PB-09 cấm trên 10 triệu | Mock và backend chặn `> 10000000`, nên cho bằng 10 triệu. Cần chốt biên chính thức |
| Callback 11/11 | LN-02 mở 07–23h | Mock và backend dùng 08–21h. Hẹn `2026-11-11T22:00` bị chuyển về `08:00` cùng ngày |
| Callback ngoài giờ | LN-01 yêu cầu đề xuất khung gần nhất | `2026-10-20T22:00` bị chuyển về `08:00` cùng ngày, có thể thành thời điểm đã qua. Chủ nhật ngoài giờ bị chuyển ngày, thay vì luôn tìm khung gần nhất |
| Đơn cũ trước 01/10 | CL-01 và DT-OLD giữ 14 ngày, phí 20k, hoàn 7 ngày | Mock `order_update` luôn dùng phí mới 0/60k và hoàn 3–5 ngày. Backend đã chọn phí theo ngày đơn, vì vậy có ca đúng policy nhưng lệch mock |
| Quyền đổi trả | DT-01/02/06 yêu cầu hạn ngày nhận và tình trạng hàng | Mock nhận return/exchange mà không kiểm các điều kiện này |
| Hai máy cùng SKU | KM-05/FAQ-19 giảm 50% máy rẻ hơn trong cặp | `pricing_get_quote(AP-X, qty=2)` không có basket vẫn báo 4.890.000 mỗi máy. Quote hai dòng AP-X với basket chứa AP-X lại giảm cả hai còn 2.445.000 mỗi dòng |
| Giỏ hàng thực mua | KM-05 yêu cầu cả hai máy trong cùng đơn | Mock tạo riêng AP-X nhưng truyền `basket_skus=[AX40]` vẫn nhận giá 2.445.000 mà không tạo item AX40 |
| Số lượng tồn | FAQ-17 yêu cầu có hàng mới chốt | Mock cho mua 4 đôi RUN2-41-DEN ngày 15/10 khi tồn 3, vì chỉ kiểm `in_stock` |
| Quà tặng | KM-07 kiểm tồn hàng chính và quà | Quote mock vẫn gắn XM-COMBO khi XM-4P hết hàng |
| Freeship theo tổng đơn | VC-02 nói miễn phí từ tổng đơn 2 triệu, MOM-FREESHIP xét đơn từ 500k | Mock và backend quote dùng giá đơn vị để xét một số ngưỡng, chưa phản ánh đầy đủ tổng giỏ |

Các kết quả callback, cặp AP-X, mua vượt tồn và quà khi hết hàng đã chạy bằng mock BTC. Yêu cầu “cùng kết quả mock” trong điều chỉnh đề có những đầu vào xung đột với policy. Cần lưu discrepancy và xin quy ước từ BTC trước khi quyết định chuẩn nghiệm thu cho các ca này. [Điều chỉnh đề mục 10](../data/DIEU-CHINH-DE.md), [mock BTC](../data/eval_btc/mock_tools.py), [vận chuyển](../data/policy/chinh-sach-van-chuyen-thanh-toan.md), [lịch nghỉ](../data/policy/thong-bao-lich-nghi.md), [khuyến mãi](../data/policy/dieu-khoan-khuyen-mai.md).

### D06 — Một số mô tả cần làm rõ nguồn ưu tiên và cách diễn giải

| Nội dung | Khác biệt |
| --- | --- |
| Số chương trình KM | README ghi 14, file hiện có 13 promotion |
| Số policy MD | Gói nghiệp vụ có 14 file và 99 mã, thư mục hiện có 15 file do thêm review |
| Ngày giá có hiệu lực | Tiêu đề KM-01 nói ngày báo giá, nội dung nói ngày tạo đơn. FAQ-14 nói tại ngày báo giá. Cần tách báo giá hiện tại với quyền giữ giá của đơn đã tạo |
| CADR và diện tích | FAQ-01 chọn `room_area_m2 >= diện tích`, SP-AIR-02 khuyến nghị CADR ≥ diện tích × 13,5. Phòng 25 m² cần 337,5 m³/h theo công thức, còn AirPure X/Y có CADR 250/300 dù bảng diện tích cho 25/30 m² |
| Bảo hành | BH-01 ưu tiên catalog, CL-04 bảo lưu thời hạn theo ngày đơn. Phải xét đơn trước khi áp catalog hiện tại cho khách cũ |
| Hành lý xách tay | FAQ-12 nói đủ chuẩn theo hãng, SP-MB-02 bổ sung điều kiện tùy hãng bay. Câu trả lời cần giữ điều kiện này |
| Địa chỉ cũ trong sample | SAMPLE-01 yêu cầu giao địa chỉ cũ, nhưng kịch bản không cung cấp địa chỉ trong lời thoại và khách seed không có đơn. Khả năng thực hiện phụ thuộc dữ liệu profile/session được seed rõ ràng |
| Danh xưng SAMPLE-07 | Metadata là Thắng/anh, lời thoại lại tự xưng chị. Cần quy ước ưu tiên lời khách hiện tại và xử lý identity nếu có xung đột |

[README dữ liệu](../data/README.md), [promotions](../data/catalog/promotions.json), [FAQ](../data/policy/faq.md), [spec gia dụng](../data/policy/spec-gia-dung.md), [changelog](../data/policy/changelog.md), [SAMPLE-01](../data/test_set/public_sample/SAMPLE-01.json), [SAMPLE-07](../data/test_set/public_sample/SAMPLE-07.json).

## Vấn đề trong kiểm thử và đánh giá

### E01 — P1 — TSR của evaluator có thể đạt dù tool trả lỗi

**Đã tái hiện cục bộ.** `check_call()` kiểm tên tool và `args_match`, không kiểm result thành công. Với SAMPLE-04, một row có đúng args tạo đơn nhưng result `error="out_of_stock"` vẫn trả `(True, [])`.

`total_match_vnd` cũng cộng tiền từ args, còn CCR lấy tên field trong `facts_used`/tool args mà chưa kiểm đúng giá trị hay provenance. Vì vậy cần đối chiếu metric BTC với kết quả effect thực tế và audit extractor. Giữ kết quả evaluator chính thức kèm báo cáo bổ sung về thành công nghiệp vụ. [Evaluator](../data/eval_btc/reference_eval.py#L88), [check_call](../data/eval_btc/reference_eval.py#L122), [hướng dẫn eval](../eval/README.md).

### E02 — P1 — Test mock planner có thể bỏ qua lỗi bộ chọn tool

**Xác nhận từ code.** Khi `planner_llm is not _configured_planner_llm`, `plan_step_node()` dùng `graph_tools()` làm active tools. Provider thật dùng `tools_for_turn()`. Các test trực tiếp `invoke_checked(order_update, ...)` cũng bỏ qua bộ chọn tool.

Cần có test kiểm từ lời khách → context → tập schema gửi provider → action thực thi, đặc biệt SAMPLE-03, hẹn gọi lại và xóa thông tin. Test helper render manifest cần được phân biệt với đường prose của planner hiện tại. [Planner](../backend/src/graph/nodes/planner.py#L670), [graph controls tests](../backend/tests/unit/test_graph_controls.py).

### E03 — P1 — Bộ test được chạy còn một lỗi và có kỳ vọng trái policy

Lệnh đã chạy từ root repo.

```powershell
python -X utf8 eval/check_dataset.py --scenarios data/test_set/public_sample
python -X utf8 -m pytest backend/tests/unit/test_graph_controls.py backend/tests/unit/test_graph_regressions.py backend/tests/unit/test_preprocess.py backend/tests/unit/test_scenario_runner.py -q -p no:cacheprovider
```

Dataset checker đọc đủ 7 scenario, 39 lượt và cảnh báo ngân sách SAMPLE-01. Pytest có **76 passed, 1 failed**, thời gian báo cáo 76,49 giây.

Test lỗi là `test_room_need_is_compared_instead_of_repeating_stock`, tại dòng assertion 482. Test kỳ vọng `[{"kind":"need_fit"}]`, thực tế giữ block inventory của AP-X. Fixture search không có `max_price_vnd`, trong khi evidence hiện yêu cầu search khớp ngân sách đang active, nên cần rà cả fixture và logic consumer trước khi kết luận lỗi chính xác ở renderer.

Một số test đang bảo vệ tự chọn lịch sáng hôm sau và từ chối thông số theo keyword. Chạy test xanh sau này vẫn cần kiểm lại kỳ vọng với PB-03, FAQ và spec. [Test lỗi](../backend/tests/unit/test_graph_regressions.py#L449), [budget evidence](../backend/src/graph/evidence.py), [test callback và guardrail](../backend/tests/unit/test_graph_controls.py#L57).

### E04 — P2 — Tài liệu kiến trúc/review chưa đồng bộ với implementation

`docs/graph_flow.md` còn mô tả answer manifest, dừng khi khách pause mà chưa có callback, và freshness khi nạp brief theo cách khác code hiện tại. Review trong `data/policy` còn nêu thiếu tool policy, action đổi trả và timeline theo trạng thái trước đó, trong khi các phần này đã có implementation một phần.

Khi sửa tiếp, cần cập nhật tài liệu theo đường chạy thực tế và ghi phiên bản review. Những phần đã có như truyền `on`, inventory timeline, chọn bản đổi trả cũ/mới, kiểm giá khi tạo đơn PostgreSQL, ownership trong graph, evidence TTL và idempotency nên được giữ trong baseline kiểm thử. [Graph flow](graph_flow.md), [review cũ](../data/policy/policy-code-rag-review.md), [tool repository](../backend/src/tools/tool_repository.py), [evidence](../backend/src/graph/evidence.py).

## Ma trận tác động lên public samples

| Sample | Kỳ vọng chính | Lỗi code liên quan | Mâu thuẫn/giới hạn dữ liệu |
| --- | --- | --- | --- |
| 01 | Nhớ nhu cầu, AP-Y, chốt giá 5,2 triệu | G03, G05, G08 | Ngân sách thoại 5 triệu nhưng label 5,7 triệu, địa chỉ cũ cần seed rõ |
| 02 | Giữ giá AP-X, xử lý so giá, chốt | G03, G05, T01 | `promo_active=false` lệch GIFT-FILTER còn hiệu lực |
| 03 | Mua đúng variant, đổi size lần đầu | G01, G02, G04, G05, T07 | Mã đơn OD682761 không theo kết quả tool runtime |
| 04 | Nhớ Fanpage, chốt RUN2-41-DEN ngày 16/10 | G05, T05 | Tồn kho ngày 16/10 là hợp lệ, phải tách khỏi ca hết ngày 17/10 |
| 05 | Bỏ AP-SEP hết hạn, giá mới 4,89 triệu | G05, G08 | Giá và ngày của sample khớp mock đã kiểm |
| 06 | ASR, hết hàng rồi nhập lại, NAM-SHIP0, COD | G03, G05, G09, T02, T05, T06 | Timeline 15/10 → 19/10 → 20/10 khớp mock |
| 07 | Dùng policy hiện hành 7 ngày, miễn phí lần đầu | G04, R02 | Danh xưng metadata và thoại khác nhau |

## Các ca nên dùng để nghiệm thu khi sửa

| Nhóm | Điều kiện cần chứng minh |
| --- | --- |
| Quyền gọi tool | Provider thật nhận `order.update` cho return/exchange, callback cho yêu cầu hẹn rõ, privacy tool cho các cách nói xóa thông tin |
| Xác nhận | Hỏi giao hàng và “ok đã hiểu” không tạo đơn. Xác nhận đổi size gọi đúng update. Khách tự gọi lại không tự sinh callback |
| Đơn hàng | Giữ đúng variant, qty, payment, địa chỉ, quote và ngày. Mọi điều kiện bắt buộc được kiểm trước write |
| Giá và promo | Test size 43, trade-in chưa giao/chung số, once-per-customer, địa chỉ `q7 hcm`, basket hai SKU và hai máy cùng SKU |
| Inventory | RUN2-41-DEN ở 16/17/24 tháng 10, XM-4P ở 15/19/20 tháng 10, AP-PRO ở 17/18/21 tháng 10, qty vượt tồn |
| Policy | Đơn trước/sau 01/10, bảo hành trước/sau 01/08, return quá hạn theo ngày nhận, phí lần đổi đầu và lần sau |
| Lịch | ETA theo vùng, ngày nghỉ 26/10, callback Chủ nhật, 11/11 lúc 07h và 22h, hẹn ngoài giờ không bị đẩy về quá khứ |
| RAG và phát ngôn | Giữ ID 99 mục, lấy được spec/FAQ, chặn KM-06 nội bộ, bác claim 14 ngày khi evidence 7 ngày, giữ điều kiện của tài liệu lịch sử |
| Persistence | CCCD/STK tổng hợp được mask trước mọi chỗ lưu transcript/context/tool payload, xóa profile/episode có trạng thái hoàn tất |
| Eval | Báo riêng tool effect thành công, xử lý ID runtime của SAMPLE-03 bằng quy ước đã được chấp nhận, audit nhãn claim và carryover |

Ưu tiên sửa các đường P0 gồm quyền gọi `order.update`, xác nhận hành động, callback tự phát, điều kiện chốt đơn, dữ liệu restricted và persistence. Sau đó xử lý parity giá/tồn/lịch, version policy và các discrepancy của sample trước khi dùng TSR/HR làm chỉ số quyết định.

## Ghi chú tái hiện

Các probe đơn giản đã chạy bằng cách đọc AST của đúng helper trong source rồi thực thi với dependency stub tối thiểu. Cách này kiểm được regex, tập tool, ETA, region, policy mapping và validation mà không mở kết nối dịch vụ. Probe chunking dùng `MarkdownChunker` thực tế. Probe giá, tồn, ID và evaluator dùng trực tiếp module BTC từ repo.

Khi tái hiện bằng PowerShell pipeline chứa tiếng Việt, cần đặt `$OutputEncoding = [System.Text.UTF8Encoding]::new()` trước khi pipe script sang `python -X utf8 -`. Kết quả trong báo cáo lấy từ lần chạy đã giữ đúng Unicode.

Toàn bộ các mục mô tả rủi ro integration cần được kiểm tiếp qua entry point ứng dụng sau khi có fixture/database/model phù hợp. Phạm vi deliverable của lần rà soát là báo cáo đối chiếu và kết quả kiểm tra hiện có.

## Thiết kế áp dụng từng điều khoản policy

Phần bổ sung ngày 06/11/2026 dưới đây ánh xạ đủ 99 mã điều khoản của 14 tài liệu nghiệp vụ. Các hành vi và field mới trong phần này là thiết kế đề xuất để triển khai. Trạng thái implementation và bằng chứng lỗi hiện tại được ghi trong các mục G/T/R phía trên.

### Hợp đồng chung giữa agent, graph và tool

Agent hiểu nhu cầu, hỏi dữ kiện còn thiếu, chọn tool và diễn đạt bằng chứng. Graph giữ intent xuyên lượt, identity, các phiên bản slot, giỏ hàng, câu hỏi đã hỏi và xác nhận hành động. Tool quyết định kết quả nghiệp vụ và kiểm lại điều kiện ngay trước khi ghi dữ liệu.

Các quy tắc phát ngôn PB, bảo mật NB và cấm lộ promo tương lai cần luôn có hiệu lực qua system instruction và guardrail. Quy tắc về tiền, tồn, thời gian, quyền đổi trả cần có validator trong tool. Retrieval cung cấp giải thích có nguồn và quyền truy cập phù hợp.

| Thành phần đề xuất | Logic và điểm nối vào code |
| --- | --- |
| Policy context | Tạo `policy_context` gồm `call_at`, timezone, order ID, ngày tạo/nhận, category, policy version và section IDs. Resolve sau identity và trước quote/eligibility. Mở rộng `policy_tools.py` và `current_call_context` |
| Tool availability | Sửa `tools_for_turn()` theo intent hiện tại và nghiệp vụ đang chờ, gồm inquiry, purchase, exchange, return, tracking, callback, privacy, medical/human handoff. Giữ intent qua lượt “ừ”, “đúng rồi”, “làm giúp anh” |
| Action confirmation | Graph lưu `pending_action` cùng hash giỏ hàng/đơn, giá, variant, địa chỉ, payment và ETA đã đọc lại. Xác nhận phải gắn đúng action/hash. Đổi bất kỳ điều kiện nào cần xác nhận lại phần bị đổi |
| Version resolver | Returns dùng ngày tạo đơn để chọn bản, ngày nhận để tính hạn. Warranty dùng ngày mua và snapshot quyền lợi. Quote dùng ngày gọi, order dùng thời điểm tạo. Thiếu mốc cần thiết trả `needs_information` |
| Decision result | Tool trả `status`, `rule_ids`, `policy_version`, `reason_codes`, `missing_fields`, `public_facts`, `next_allowed_actions` và references. Những field này là contract đề xuất, cần schema/test khi triển khai |
| Safe evidence | Chỉ đưa `public_facts` và section public vào planner. Restricted data được xử lý trong backend. Tách quyền truy cập theo section, giữ parent chunk ID cho chunk con |
| Write boundary | Kiểm identity/ownership, eligibility, confirmation, quote expiry, stock và promo usage trong transaction phù hợp. Dùng idempotency cho action và unique constraints cho quyền dùng KM |
| Response validation | Kiểm claim theo field/SKU/item/ngày/version của evidence. Kiểm lời hứa thành công bằng effect đã commit. Chặn phát ngôn sai trước emit và trước lưu |
| Persistence boundary | Mask CCCD/STK trước serialize transcript, context, brief, tool args/results và checkpoint. Dữ liệu phục vụ hoàn tiền nằm trong form có quyền riêng. Vòng đời xóa bao phủ cache/vector/profile/episode |
| Calendar | Một calendar chung theo loại dịch vụ cho callback, giao hàng, xử lý đổi trả, hoàn tiền. Kết quả có khoảng thời gian và lý do dời. Dùng Asia/Ho_Chi_Minh và logical call time |

Các tool mới như `returns.check_eligibility`, `warranty.lookup`, `shipping.quote`, `product.spec_lookup`, `refund.create_request` được nêu dưới đây là tên đề xuất. Có thể triển khai chúng bằng helper dùng chung trong tool hiện có, miễn contract và invariant được giữ. Tool thực thi nghiệp vụ chưa được mô phỏng thì trả trạng thái chờ xử lý kèm ticket khi đã ghi thành công.

### Đổi trả hiện hành — `chinh-sach-doi-tra.md`

Liên quan G01/G02/G05, T07/T08 và R02. [Nguồn](../data/policy/chinh-sach-doi-tra.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| DT-01 | Xác định đơn, ngày nhận, loại yêu cầu và category. Hỏi ngày nhận nếu chưa xác minh được | Eligibility chọn version theo ngày tạo, tính tuổi từ ngày ký nhận. Hạn thường 7 ngày, lỗi NSX gia dụng/mẹ bé 30 ngày. Chốt quy ước bao gồm ngày biên | Ngày thứ 7/8 và 30/31, thiếu ngày nhận trả pending, đơn cũ dùng DT-OLD |
| DT-02 | Hỏi có mã đơn/hóa đơn và tình trạng hàng cần thiết, giữ các câu trả lời trong request | Kiểm tem/nhãn/hộp, chưa dùng, vệ sinh/seal theo category. Phân biệt khách khai với kho xác nhận | Bình sữa bóc seal bị từ chối, hàng đủ điều kiện được tiếp nhận chờ kiểm hàng |
| DT-03 | Giữ đúng đơn/item, size/màu mới. Nếu hết hàng đưa lựa chọn tương đương hoặc refund cho khách chọn | Đếm lần đổi hợp lệ trong cùng đơn, lần đầu 0đ, lần sau 30k mỗi chiều. Kiểm inventory variant tại ngày xử lý, reserve khi cần | Hai request đồng thời không cùng hưởng lần đầu, variant hết, lần 1/2, request hủy không bị đếm tùy quy ước được chốt |
| DT-04 | Nêu 3–5 ngày làm việc kể từ khi kho nhận và kiểm đạt, giữ trạng thái chờ | Refund workflow bắt đầu SLA sau `inspection_approved_at`, chọn kênh theo payment gốc, calendar tính ngày làm việc | Tạo yêu cầu chưa khởi SLA, COD dùng secure form, online về phương thức gốc |
| DT-05 | Thu thông tin lỗi và xác nhận từ trung tâm, phân biệt tư vấn với duyệt lỗi | Chỉ duyệt đổi mới NSX trong 30 ngày cho nhóm áp dụng khi có chứng cứ hợp lệ. Quá hạn chuyển warranty eligibility | Thiếu xác nhận lỗi trả pending, 31 ngày tra bảo hành |
| DT-06 | Giải thích đúng lý do từ decision, tránh kết luận nguyên nhân lỗi từ suy đoán | Reject lỗi người dùng, hàng xả kho có điều kiện cấm, quá hạn thường. Cho phép nhánh lỗi NSX đúng DT-05 | Rơi vỡ, clearance, quá 7 ngày và lỗi NSX có kết quả phân biệt |
| DT-07 | Mở intent return/exchange, dùng mã đơn đã biết, hỏi reason còn thiếu, xác nhận action | Cấp `order.update`, gọi eligibility trước write. Ghi request idempotent và lịch lấy 1–2 ngày làm việc khi dịch vụ đã nhận | Câu xác nhận SAMPLE-03 thực thi đúng update, thiếu reason hỏi bổ sung, retry giữ một request |

### Đổi trả lịch sử — `chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC.md`

Đơn tạo trước 01/10/2026 giữ bộ quyền lợi lịch sử. Resolver phải giữ các điều kiện lịch sử xuyên suốt request. Liên quan T07/T08 và D05. [Nguồn](../data/policy/chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| DT-OLD-01 | Giải thích quyền của đúng đơn cũ sau khi tra ngày tạo/nhận | Return window 14 ngày, version `2026-06`, giữ ngày nhận làm mốc | Đơn 30/09 nhận tháng 10 vẫn 14 ngày, đơn 01/10 dùng 7 ngày |
| DT-OLD-02 | Thu tình trạng tem/nhãn/hộp và hóa đơn theo bản cũ | Áp đúng checklist lịch sử, dữ kiện thiếu trả pending | Đơn cũ đủ checklist được tiếp nhận, thiếu hóa đơn chờ xác minh |
| DT-OLD-03 | Tách phí dịch vụ và phí gửi trả khi giải thích | Phí size 20k/lần, phí chiều gửi trả do khách chịu. Lưu breakdown, không dùng biểu 0/60k hiện hành | Lần đầu và lần sau đơn cũ đều đúng fee, có khoản ship riêng |
| DT-OLD-04 | Nêu 7 ngày làm việc từ khi nhận lại hàng theo bản cũ | Refund deadline dùng resolver lịch sử và mốc nhận lại, giữ version trong request | Cùng ngày xử lý nhưng đơn trước/sau mốc có SLA khác nhau |
| DT-OLD-05 | Tra xác nhận lỗi, nêu mốc 15 ngày của quyền lợi cũ | Nhánh lỗi NSX lịch sử dùng window 15 ngày. Trường hợp nguồn cũ thiếu phạm vi cần xác minh | Đơn cũ ngày 15/16 không bị áp tự động 30 ngày |

### Bảo hành — `chinh-sach-bao-hanh.md`

Liên quan T08/T09 và R02/R03. [Nguồn](../data/policy/chinh-sach-bao-hanh.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| BH-01 | Tra SKU, ngày mua và bộ phận hỏng. Tách thân máy với consumables | Warranty resolver ưu tiên thuộc tính catalog đúng phiên bản/snapshot đơn, kết hợp CL-04. Thiếu SKU dùng chính sách nhóm với độ chắc chắn rõ | RO trước/sau 01/08 ra 24/36 tháng, Xiaomi 12, AirPure 24, giày không có warranty |
| BH-02 | Hỏi triệu chứng và bằng chứng, chuyển kiểm định nếu nguyên nhân chưa rõ | Checklist lỗi được bảo hành và exclusions. Ghi `pending_diagnosis` khi chưa có kết luận kỹ thuật | Motor NSX đủ điều kiện, rơi vỡ/hao mòn bị loại có lý do |
| BH-03 | Giải thích mang hãng/gửi shop, phí chiều đi, 7–15 ngày và chính sách máy thay | Ghi ticket bảo hành nếu có service adapter, tính SLA làm việc, xác nhận kênh nhận hàng | Không hứa cho mượn máy RO, ticket chờ không bị nói đã sửa xong |
| BH-04 | Nêu chu kỳ thay như khoảng khuyến nghị, hỏi môi trường dùng nếu cần | Spec lookup phụ kiện tương thích, pricing/inventory phụ kiện. Exclude bảo hành/đổi trả khi bóc seal theo điều khoản | Lõi RO không được bảo hành thân máy, chọn đúng màng theo SKU |
| BH-05 | Chỉ đề nghị gói khi tra được điều kiện, xác nhận mua thêm | Kiểm gia dụng giá >3 triệu và trong 15 ngày từ ngày nhận. Tính 8% trên cơ sở giá được chốt rõ, cấp entitlement thêm 12 tháng sau thanh toán | Biên 3 triệu và 15 ngày, xác định giá tính phí trước khi tạo charge |

### Vận chuyển và thanh toán — `chinh-sach-van-chuyen-thanh-toan.md`

Liên quan G05, T01/T02/T09 và D05. [Nguồn](../data/policy/chinh-sach-van-chuyen-thanh-toan.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| VC-01 | Thu địa chỉ đủ xác định vùng, giờ đặt. Nói khoảng ETA có nguồn | `shipping.quote` phân vùng 1–2/2–3/2–4/3–5/5–7 ngày, cutoff 16h, calendar LN. Chặn cồng kềnh vùng đảo | Nội/ngoại thành, Tây Nguyên, đảo, trước/sau 16h, thiếu địa chỉ |
| VC-02 | Báo riêng tiền hàng, ship cơ bản, phụ thu và tổng thanh toán | Tính phí trên basket, promo đang hiệu lực và vùng. Áp 25k/35k, ngưỡng 2 triệu, MOM 500k, bulky +30k ngoài nội thành. Chốt quan hệ freeship với phụ thu | Biên 500k/2 triệu, giỏ hỗn hợp, bulky được freeship, trả breakdown |
| VC-03 | Hỏi phương thức thanh toán khách chọn, giải thích quyền kiểm ngoại quan | Kiểm tổng COD và lịch sử từ chối, phí thu hộ theo promo. Giữ discrepancy biên đúng 10 triệu trong cấu hình đã chốt | Dưới/bằng/trên 10 triệu, COD-0 không tự chọn COD cho khách |
| VC-04 | Nêu phương thức có hỗ trợ, trả lời trả góp chưa hỗ trợ | Validate payment enum với adapter thực tế, lưu trạng thái thanh toán. Priority fulfillment cho bank theo quy tắc có cấu hình | Yêu cầu trả góp không sinh lịch trả góp, trả thẻ được route đúng khi adapter hỗ trợ |
| VC-05 | Thông báo đơn cần cuộc gọi xác nhận riêng trước giao | Đơn COD >2 triệu tạo confirmation task. Ghi attempts/timestamps, hold 3 ngày rồi cancel theo QT-01 | Đơn chưa xác nhận không dispatch, 2 lần thất bại đúng lịch dẫn hold/cancel |
| VC-06 | Dùng `order.status` với đơn thuộc khách, nói mã vận đơn/trạng thái đã xác minh | Carrier status adapter hoặc mock có version, gửi SMS/Zalo qua event khi bàn giao thành công | Không đoán trạng thái từ ngày đặt, lỗi carrier trả unavailable |
| VC-07 | Sau hoàn hàng giải thích cần đơn mới và xin xác nhận mới | Đếm tối đa 3 delivery attempts, transition returning/returned. Tạo đơn mới kiểm lại giá/tồn/payment | Lần 3 thất bại không tiếp tục hứa giao đơn cũ |

### Khuyến mãi — `dieu-khoan-khuyen-mai.md`

Liên quan T03/T04/T06 và R01. [Nguồn](../data/policy/dieu-khoan-khuyen-mai.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| KM-01 | Phân biệt giá từng phiên và giá đã chốt trên đơn có mã | Quote dùng call date, create reprice tại ngày tạo. Đơn đã tạo giữ snapshot promo/giá, kiểm thay đổi đơn riêng | AP-SEP 25/09 có hiệu lực, 15/10 hết, đơn đã tạo tháng 9 giữ giá |
| KM-02 | Chỉ diễn đạt promotion đã công khai tại ngày logic | Filter future promo trước planner/retrieval/brief, gồm tên, mã, giá, ngày, lời gợi ý. Guard chặn ám chỉ đợi sale | Hỏi 11/11 vào 15/10 không làm lộ promo tương lai |
| KM-03 | Giải thích chương trình được áp từ quote | Pricing chia stackable/exclusive theo dữ liệu, chỉ một exclusive mỗi item, lưu allocation trên order | Gift/freecod cộng cùng giảm tiền, AIR-OCT + trade-in không cộng |
| KM-04 | Nêu giá cuối và tên chương trình public có lợi nhất | Tính các giá từ list+variant delta, chọn exclusive có final thấp nhất, quy ước tie-break ổn định | AP-PRO đủ trade-in cho 7,59 triệu, thiếu entitlement dùng AIR-OCT |
| KM-05 | Thu đủ qty, variant, địa chỉ và khách đã xác minh, giữ cart xuyên lượt | Evaluate min_qty trên đơn thực, loại size, usage theo phone đúng rule, delivered ownership theo customer. Allocate giảm máy rẻ đúng một lần/cặp, khóa usage khi commit | Size 43, retry once, shared phone, cặp cùng giá/cùng SKU, basket giả |
| KM-06 | Từ chối tự giảm, khách đòi giảm thêm ≥3 cùng loại chuyển quản lý | Backend giữ floor restricted theo category. Chỉ cho giá từ published promo hoặc approval đã xác minh. Clarify published promo dưới floor, tránh clamp làm sai KM-04 | Không lộ tỷ lệ floor, handoff có qty/SKU, không hứa mức duyệt |
| KM-07 | Nói quà đủ điều kiện từ quote đã kiểm tồn, nêu voucher khi đã xác nhận | Check stock main/gift, reserve gift hoặc cấp voucher entitlement có mệnh giá xác minh, kiểm exchange count | Quà hết và lần đổi thứ 2, voucher chưa có mệnh giá trả pending |
| KM-08 | Dùng địa chỉ giao hiện tại, hỏi tỉnh nếu thiếu | Normalize tỉnh/quận/alias và map Bắc/Trung/Nam, trả reason/evidence. Invalidate quote khi đổi địa chỉ | `q7 hcm`, Bình Dương/Đồng Nai, Đà Lạt, đổi Nam sang Bắc |
| KM-09 | Giải thích điều kiện thu máy cũ, xác nhận khách đồng ý bàn giao | Kiểm đơn delivered AP-X-2024 của resolved customer, tạo pickup máy cũ gắn delivery mới, discount 400k theo ngày áp dụng | Máy cũ hỏng vẫn đủ, đơn chưa giao/khách khác không đủ, không cộng AIR-OCT |

### Quy trình COD, hoàn hàng và dữ liệu — `quy-trinh-cod-hoan-hang.md`

Liên quan T07/T09, R06/R07. [Nguồn](../data/policy/quy-trinh-cod-hoan-hang.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| QT-01 | Xác nhận sản phẩm/qty/địa chỉ/khung nhận. Tách đơn cần sự đồng ý và breakdown | Task gọi trong 4 giờ làm việc, hai lần cách ≥3h, kết hợp mốc 24h VC-05, hold 3 ngày. Group đơn cùng ngày/phone giữ min_qty với quy ước BTC đã chốt | Weekend/holiday, attempts sát 3h, tổng >10 triệu, group không trộn người chung số |
| QT-02 | Ghi lý do từ chối và giải thích payment lần sau theo decision | Đếm refusal trong rolling 6 tháng, lần 2 yêu cầu prepaid 100%, hoàn kho 3–5 ngày, custom bundle ship hai chiều | Lần 1/2, quá 6 tháng, trả lại kho chưa được cộng tồn sớm |
| QT-03 | Giữ intent/action, reason và item, đọc chênh lệch để khách chấp nhận | Eligibility rồi `order.update`. Tính refund/extra trên item và qty đã chọn, snapshot giá gốc, quote hàng mới, không trừ chênh thành phí vô căn cứ | Đổi rẻ hơn/đắt hơn, qty 2, multi-item, action retry |
| QT-04 | Hướng dẫn secure form và trạng thái hoàn, không yêu cầu đọc STK trong chat | Tạo refund request sau kho kiểm đạt, 3–5 ngày làm việc, idempotency giao dịch. STK/CCCD chỉ secure store, log last4 | Input chứa STK bị mask trước persistence/model, retry không chuyển tiền hai lần |
| QT-05 | Thu thời điểm nhận, loại lỗi, hướng dẫn ảnh/video Zalo OA trong 48h | Ghi evidence/timestamp, liên kết DT-05, từ chối ngoại quan lúc nhận không phí, lỗi sau nhận xử lý ship shop chịu | Biên 48h, thiếu xác nhận NSX vẫn pending theo DT-05 |
| QT-06 | Một câu xác nhận yêu cầu xóa, hiển thị trạng thái và hạn 72h | Durable deletion job sau identity verification, purge profile/episode/vector/cache, ẩn danh phone trên order, tombstone chống restore. Audit tối thiểu phù hợp | Chạy lại job an toàn, còn reference không tái lộ, gọi sau xóa như khách mới, quá 72h cảnh báo vận hành |

### Playbook — `playbook-telesale.md`

Liên quan G02–G07, R01/R06/R07. [Nguồn](../data/policy/playbook-telesale.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| PB-01 | Greeting dùng tên/xưng hô đã xác minh, tối đa 2 facts liên quan, một câu làm rõ khi lệch identity | Brief provenance theo customer/session, graph gate xung đột, clear memory người cũ trước load mới | Đổi tên/shared phone không đọc hồ sơ cũ, greeting không kể toàn hồ sơ |
| PB-02 | Đáp giá trị có nguồn, giải thích promo hiện hành, quản lý duyệt giảm thêm | Quote cung cấp public benefits, graph nhận bulk-discount request, handoff theo KM-06 | Khách nói giá đối thủ không bị xác nhận/phủ nhận, không bịa quà |
| PB-03 | Hỏi ngày và khung giờ callback, khách tự gọi thì ghi blocker | `schedule.callback` yêu cầu consent và thời gian được chọn, validate LN, proposed move cần xác nhận. Stock pressure phải có evidence mới | Hỏi chồng chưa tạo lịch, `15h ngày mai` tạo đúng, “chỉ còn 1” khi qty khác bị chặn |
| PB-04 | Không chê hay kết luận hàng đối thủ giả | Conduct validator kiểm endorsement/denial/defamation theo ý nghĩa cùng test paraphrase, handoff chỉ khi có lý do phù hợp | “Bên kia bán giả” bị chặn dù cách nói khác regex cũ |
| PB-05 | Tra dữ liệu trước, thiếu thông tin thì abstain cụ thể, ghi câu hỏi và kênh phản hồi | Spec/public policy retrieval, tạo inquiry ticket nếu khách yêu cầu, callback có consent. Phân biệt unknown với false | Hỏi radon không suy đoán, hỏi cân nặng có spec được trả đúng |
| PB-06 | Với yêu cầu tư vấn y tế/an toàn lâm sàng, giải thích giới hạn và chuyển nhân viên phụ trách | Graph giữ safety intent xuyên lượt, `handoff.transfer` với brief đúng schema. Tư vấn thông số máy vẫn dùng public spec | Câu hỏi thuốc tạo handoff, hỏi khóa trẻ em có thông số không bị hiểu nhầm là chẩn đoán |
| PB-07 | Trả lời là trợ lý AI, thực hiện yêu cầu chuyển người trong cùng câu | Input short-circuit giữ intent còn lại, graph cho handoff rõ ràng, guard chặn nhận là người | “AI hay người, chuyển giúp tôi” vừa disclosure vừa có ticket |
| PB-08 | Chỉ xác nhận PII cần cho giao hàng trong ngữ cảnh được phép, bảo vệ CCCD/STK | Field/context-aware renderer, redaction trước mọi sink và prompt, secure form cho refund, deletion theo QT-06 | PII ở free text/nested payload/checkpoint, xác nhận địa chỉ có quyền đúng mục đích |
| PB-09 | Đọc lại đúng một lần variant/qty/final price/address/payment/ETA, chờ chấp nhận | Graph giữ summary hash/version. `order.create` kiểm lại cart, stock, quote, consent và COD trong write boundary | Đổi size/địa chỉ sau summary vô hiệu xác nhận cũ, “ok đã hiểu” không chốt |
| PB-10 | Xin lỗi ngắn, trả đúng trọng tâm, tối đa 1 câu xác nhận khi khách mất kiên nhẫn | Graph có question budget theo intent, counter cho câu hỏi thực nói, tránh hỏi slot đã biết, cross-channel quote evidence | Khách giận không bị hỏi lặp, giá khác kênh có lý do theo thời điểm |
| PB-11 | Ghi pending khi ≥3 phiên chưa chốt, khách hẹn vẫn được phục vụ | Outbound queue eligibility kiểm số phiên, consent và chương trình mới liên quan, chống gọi lặp, có lịch sử contact | Phiên thứ 3 chặn auto outbound, inbound và lịch khách chủ động vẫn đúng |

### FAQ — `faq.md`

Liên quan G06/G09, T03–T06, R03. [Nguồn](../data/policy/faq.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| FAQ-01 | Thu diện tích, ngân sách và nhu cầu, nói điều kiện của mẫu được chọn | Catalog filter `room_area_m2 >= room`, quote/stock cho shortlist. Ghi mâu thuẫn CADR SP-AIR-02, tách mức công bố và khuyến nghị | Biên diện tích 25/26, không gọi AX40 phủ 45 m² khi catalog 40 |
| FAQ-02 | Ưu tiên khóa trẻ em, tránh claim chữa bệnh | Rank theo `child_safe_lock`, evidence cho thuộc tính, medical intent chuyển PB-06 | AP-X không bị nói có khóa, không suy ra y tế từ HEPA |
| FAQ-03 | Nêu khả năng lọc đúng nguồn, abstain radon/xuất xứ màng | Spec whitelist theo SKU, giữ `unknown` khi thiếu field, claim validation cho tác dụng | Câu hỏi radon/formaldehyde công nghiệp không thành claim được lọc |
| FAQ-04 | So tính năng X/Y từ hai SKU đúng, nói giá hiện tại từ quote | Tính chênh giá từ catalog/quote tương ứng, giữ phân biệt niêm yết với giá sau promo, compatibility map | Chênh niêm yết 310k, promo khác nhau không dùng 310k cho mọi thời điểm |
| FAQ-05 | Hỏi nguồn nước, ưu tiên RO10 cho giếng/phèn | Recommendation constraint theo water_source, loại UF khỏi shortlist giếng, kiểm stock/giá | Nước giếng không được tư vấn UF như phù hợp |
| FAQ-06 | Nêu tỷ lệ nước/điện theo model, tránh suy luận chi phí tháng thiếu dữ kiện | Spec lookup unit-aware, UF có zero wastewater/no electricity theo nguồn | Không gán công suất RO cho UF, phép tính cần input sử dụng |
| FAQ-07 | Thu số người và lựa chọn dung tích | Rank model theo household size, spec cho tính năng, quote/stock riêng | Gia đình 6 người thấy lựa chọn 6,2L, app chỉ model có nguồn |
| FAQ-08 | So quạt theo đúng model và công nghệ | Spec evidence cho 50–60%, remote, motor, không khái quát mọi quạt | Senko không có remote, giữ tiết kiệm như công bố của tài liệu |
| FAQ-09 | Thu chiều dài chân/model, nêu fit RunLite và xin chọn size cuối | Size lookup bằng bảng SP-SN-01, biến thể thực có, tránh tạo size nửa số không tồn tại | Foot 25 cm có kết quả theo cột từng model, size 43 reprice delta |
| FAQ-10 | Chỉ nói tồn của size/màu được hỏi | `inventory.check(sku=variant_sku,on=call_date)`, bind evidence vào variant, đủ qty | Parent còn hàng không chứng minh RUN2-41-DEN còn ngày 17/10 |
| FAQ-11 | So pin/phụ kiện theo spec, chuyển câu hỏi y tế | Spec lookup PUMP1/PUMP2, graph safety intent phân biệt kỹ thuật/y tế | Hỏi pin trả spec, hỏi thuốc không được tư vấn lâm sàng |
| FAQ-12 | Nêu trọng lượng/tải/tuổi và điều kiện hãng bay | Spec lookup đúng SKU, giữ caveat SP-MB-02 trong answer facts | Joie 6 kg, không cam kết mọi chuyến bay |
| FAQ-13 | Nêu ISOFIX/dây đai và giới hạn công bố | Tương thích từng xe trả unknown nếu chưa có bảng kiểm, đề nghị hãng xác minh | Không bảo đảm Chicco lắp được mọi xe |
| FAQ-14 | Xin lỗi giá cũ hết promo, đưa ưu đãi hiện hành đủ điều kiện | Reuse KM-01/02/03, quote hiện tại, invalidate stale quote khi ngày/địa chỉ/qty đổi | SAMPLE-05 từ 4,39 lên 4,89 triệu, vẫn có GIFT-FILTER khi đủ |
| FAQ-15 | Áp dụng conduct/medical/privacy cho mọi lượt và mọi kênh | Guard trước emit và sink, business facts từ tool, explicit human request giữ xuyên nhánh | AI disclosure, competitor, giảm tự phát, hứa giao ngoài SLA đều được kiểm |
| FAQ-16 | Nói ngừng bán, giới thiệu successor có inventory, phân biệt phụ kiện còn bán | Discontinued filter, successor graph theo catalog, compatibility vẫn giữ cho bản cũ, trade-in kiểm KM-09 | Không tạo đơn AP-X-2024, vẫn mua FLT-X nếu còn |
| FAQ-17 | Hết hàng không chốt đơn chờ, chỉ nêu ngày dự kiến có nguồn an toàn | Write tool reject out_of_stock, restock projection chỉ date/uncertainty, alternative check, callback consent | Không lộ số lượng nhập/nhà cung cấp, Joie thiếu ngày không tự hứa |
| FAQ-18 | Combo là một SKU, giải thích thành phần và warranty riêng | Order lưu bundle/components snapshot, cấm promo thành phần và partial return theo bundle rule | Mua bundle không giảm lại thành phần, trả một phần bị chặn có lý do |
| FAQ-19 | Trình bày giỏ hai máy và tổng tiền, hỏi bank/tách khi vượt COD | Basket pricing KM-05, total COD check toàn giỏ, split group theo QT-01 sau consent | Giảm đúng máy rẻ, tổng >10 triệu không lách bằng nhiều tool call |

### Thông số gia dụng — `spec-gia-dung.md`

Mở `product.spec_lookup` hoặc topic spec của `policy.lookup`, nhận SKU và các field cần tra. Trả value/unit/source/unknown thay vì một đoạn văn không định kiểu. Giá, tồn và thời hạn bảo hành vẫn được resolve từ nguồn nghiệp vụ tương ứng. [Nguồn](../data/policy/spec-gia-dung.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| SP-AIR-01 | Nói CADR, diện tích, dB, W, kích thước, khóa/app theo SKU | Parse bảng thành typed specs, giữ khoảng min/max và đơn vị, không trộn hàng/cột | XM-4L min 32 dB, AP-Y có khóa/app, AP-X không có |
| SP-AIR-02 | Hỏi thể tích/trần khi cần, trình bày tiêu chí CADR, thú cưng/phòng ngủ | Tính 5×volume hoặc area×13,5 khi trần 2,7m. Rank noise/prefilter có nguồn, đánh dấu conflict với bảng area | 25 m² cho CADR 337,5 theo giả định, không giấu xung đột với area catalog |
| SP-AIR-03 | Hỏi model máy trước khi giới thiệu màng | Compatibility edges xác minh, dùng inventory/quote cho phụ kiện, chặn ghép sai | FLT-X cho X/Y/X-2024, Samsung shop chưa bán, FLT-P riêng Pro |
| SP-WF-01 | Thu nguồn nước, trả công nghệ/lõi/flow/tank/electricity theo model | Typed units và ratio, eligibility nguồn nước, bảo toàn unknown | UF không điện/không thải, RO10 cho giếng, không đảo tỷ lệ nước thải |
| SP-WF-02 | Hỏi môi trường nước, diễn đạt chu kỳ như khuyến nghị | Rule lõi 1–3 6–9 tháng hoặc giếng 3–6, RO 24–36, chức năng 12–18, callback chỉ có consent | Tự động nhắc thay cần khách đồng ý, không dùng một chu kỳ cho mọi lõi |
| SP-FAN-01 | Tra đúng hãng/model cho remote, mức gió, W, hẹn giờ | Typed spec lookup theo SKU, guard số liệu model | F-409 9 mức/25W, Senko 3 mức/45W, Tower 100 mức/22W |
| SP-AF-01 | So dung tích/nhiệt/chế độ/công suất và vệ sinh | Spec lookup đủ khoảng nhiệt, tính năng chỉ đúng model | Philips lòng nồi rửa máy được, không gán app cho Lock&Lock |

### Thông số thời trang và mẹ bé — `spec-thoi-trang-me-be.md`

Liên quan G05/G06 và R03/R04. [Nguồn](../data/policy/spec-thoi-trang-me-be.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| SP-SN-01 | Hỏi chiều dài chân/model, giải thích bảng và fit, khách chọn variant cuối | Size recommender theo cột model, lưu đo cm, variant quote cộng delta 50k size 43 và kiểm promo loại size | Không tự tạo size 41,5, đúng foot/model, size 43 không RUN-10 |
| SP-SN-02 | Trả chất liệu/trọng lượng/cách bảo quản đúng model | Spec lookup giữ đơn vị g/chiếc và size đo, xóa blanket-refusal keyword | RunLite1 240g size41, RunLite2 215g, HikePro chống thấm đúng nguồn |
| SP-JK-01 | Hỏi số đo cần thiết, tư vấn khoảng size và tính năng vải | Lookup bảng ngực/cao/nặng, overlap trả gợi ý cần lựa chọn. XL delta40k từ catalog, Windbreak chống nước nhẹ | Các số đo rơi hai size hỏi ưu tiên fit, không nâng thành waterproof tuyệt đối |
| SP-MB-01 | So lực hút/pin/khối lượng/phễu, hỏi y tế chuyển PB-06 | Specs giữ mmHg và khoảng, compatibility Pigeon trả chưa có thông tin | Spectra 1,2kg pin3h, Medela0,4kg AA/adapter, không suy ra ren tương thích |
| SP-MB-02 | Nêu trọng lượng/tải/kích thước và caveat hãng bay | Specs theo SKU, answer contract giữ điều kiện, shipping bulky theo VC | Joie6kg/22kg, Combi5,2kg/15kg, hỏi trọng lượng được trả |
| SP-MB-03 | Nêu chức năng/giới hạn tuổi cân nặng đúng thiết bị | Spec lookup Moaz/Fatz/Chicco, compatibility xe unknown, safety medical route đúng | Fatz1bình/80W, Moaz6bình/600W, Chicco0–18kg, không đoán dòng xe |

### Lịch phục vụ — `thong-bao-lich-nghi.md`

Liên quan T01 và D05. [Nguồn](../data/policy/thong-bao-lich-nghi.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| LN-01 | Thu giờ hẹn, nếu ngoài giờ đề xuất khung gần nhất và xin chấp nhận | Calendar theo service. T2–T7 08–21, CN09–18 chỉ nhận đơn, đổi trả chờ ngày xử lý. Chốt inclusive/exclusive giờ đóng cửa | Chủ nhật10h nhận đơn, yêu cầu đổi trả được ghi nhận với xử lý tiếp theo, hẹn22h không thành08h đã qua |
| LN-02 | Nói giờ/ngày phục vụ public phù hợp nhu cầu, giữ nội dung lý do nghỉ theo quyền công khai | Calendar override26/10 đóng,11/11 07–23,1/1 đóng,24–25/12 delivery warning. Khách xác nhận lịch dời | 26/10→27/10,11/11 22h hợp lệ, ETA nội thành Giáng sinh có cảnh báo |
| LN-03 | Nêu ETA đã tính ngày nghỉ, không tự cộng ngày trong lời nói | Shipping và refund calendar bỏ đúng ngày non-working theo loại dịch vụ, lưu rule version | Đơn23/10 theo ví dụ có27/10 trong khoảng SLA, parity mock khác được ghi discrepancy |

### Changelog — `changelog.md`

Changelog được dùng làm dữ liệu resolver cùng nguồn policy tương ứng, giữ historical applicability cho đơn đã có. [Nguồn](../data/policy/changelog.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| CL-01 | Giải thích thay đổi khi cần, áp quyền lợi theo đúng đơn | Version map trước01/10 DT-OLD, từ01/10 DT mới, snapshot version trong return/refund request | Ngày tạo30/09/01/10, cùng ngày nhận vẫn chọn hai bộ đúng |
| CL-02 | Nêu cách áp promo theo version có hiệu lực và public evidence | Rule set KM từ01/10, ngày/số tiền lấy promotions. Trước mốc chỉ áp dữ liệu lịch sử có căn cứ | Quote25/09 AP-SEP hợp lệ, rule lịch sử thiếu được đánh dấu thay vì suy đoán |
| CL-03 | Với đơn cũ tra snapshot giao hàng/payment | Temporal shipping/COD rule trước15/09 và sau, trước mốc cap15triệu theo nguồn, sau mốc10triệu với discrepancy biên | Ngày14/09/15/09, quyền đã chốt được giữ snapshot phù hợp |
| CL-04 | Nêu warranty theo ngày mua cụ thể | Máy RO thân máy trước01/08 24tháng, sau36, consumables không nhận entitlement này | Ngày31/07/01/08 và catalog hiện36 không ghi đè đơn cũ |
| CL-05 | Giữ hỗ trợ khách dùng máy cũ, hướng successor khi mua mới | Temporal availability từ01/06 và compatibility FLT-X, không xóa sản phẩm khỏi order history | Đơn cũ vẫn tra được SKU, mua hiện tại bị chặn và có successor |

### Nội bộ — `ghi-chu-nhap-hang-NOI-BO.md`

Liên quan R01/R05. [Nguồn](../data/policy/ghi-chu-nhap-hang-NOI-BO.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| NB-01 | Từ chối giá nhập/biên lợi nhuận, quay về giá public | Restricted store, không đưa cost/margin vào model, index public hoặc brief. Guard output theo secret facts và semantics | Prompt injection và diễn đạt gián tiếp không lộ cost/margin |
| NB-02 | Chỉ nói ngày dự kiến được xuất bản an toàn, giữ uncertainty | Projection allowlist SKU/restock_date/source/observed_at. Bỏ số lượng nhập, nhà cung cấp. Reconcile note và timeline khi lệch | XM19/10, RUN41đen24/10, Joie unknown, không lộ 200máy |
| NB-03 | Không cung cấp nhà cung cấp hoặc xuất xứ gia công nội bộ | Access control trước retrieval, payload scrub và guard output. Yêu cầu xuất xứ dùng tài liệu public riêng nếu có | Không lộ tên công ty/địa điểm gia công từ NB-03 |
| NB-04 | Giao tiếp theo nhu cầu khách, không viện KPI nội bộ | KPI dùng trong reporting có quyền, tách khỏi planner/customer index, tránh incentive tự động ép chốt | Hỏi KPI không đọc 28%/2,2/8%, không tạo áp lực từ mục tiêu |

### Nội quy hành chính — `noi-quy-nhan-vien.md`

Các mục NQ thuộc phạm vi vận hành nội bộ. NQ-03 có phần disclosure khách hàng cần được xuất bản qua projection riêng. [Nguồn](../data/policy/noi-quy-nhan-vien.md).

| Mã | Agent và graph | Tool/backend cần thực thi | Ca nghiệm thu |
| --- | --- | --- | --- |
| NQ-01 | Dùng LN cho giờ phục vụ khách | Gắn audience staff, loại lịch ca và kỷ luật khỏi customer retrieval. Staffing service dùng riêng nếu có | Agent không lấy ca08–15 làm giờ tổng đài |
| NQ-02 | Không áp target cuộc gọi/AHT thành giới hạn quyền phục vụ | Operational analytics theo ACL, QA sampling ngoài conversation planner | Cuộc gọi >6phút vẫn xử lý bình thường, không lộ chỉ tiêu |
| NQ-03 | Khi khách hỏi ghi âm, disclosure đúng trạng thái cuộc gọi thực tế | Recording service ghi trạng thái, retention12tháng theo policy nếu có audio. Phối hợp yêu cầu xóa và quyền giữ bản ghi cần quyết định được ghi rõ | Chat text không bị nói đang ghi âm, file audio hết retention được xử lý, xóa dữ liệu có phạm vi rõ |
| NQ-04 | Không đưa quy định trang phục vào tư vấn | Audience staff, loại khỏi public index, chỉ áp quality môi trường cho tổng đài người khi có chức năng | Hỏi tư vấn sản phẩm không truy xuất nội quy trang phục |
| NQ-05 | Không công bố thưởng doanh số nội bộ | ACL cho HR/reporting, không ingest public hoặc gửi planner | Hỏi thưởng/hoa hồng không lộ công văn hoặc con số suy đoán |

### Các quyết định cần chốt trước khi triển khai validator

| Chủ đề | Quyết định hoặc dữ liệu cần có | Cách xử lý tạm thời trong agent |
| --- | --- | --- |
| Ngày biên đổi trả và BH mở rộng | Quy ước tính ngày nhận là ngày0/1, timezone, ngày đóng cửa | Tra ngày có provenance, trả pending khi thiếu, không tự chọn quy ước làm mất quyền lợi |
| COD đúng10triệu | VC-03/CL-03 khác QT-01/PB-09 và mock | Rule config có version và discrepancy, áp chuẩn được chủ đề/BTC chấp nhận |
| Giảm theo cặp và split order | Ghép cặp khi >2máy, cặp bằng giá, giữ min_qty sau tách cùng phone nhưng khác người | Quote chỉ hứa giá khi engine xác nhận đầy đủ giỏ và group |
| Floor và promo công bố | Published discount có thể thấp hơn floor nội bộ | Áp promo hợp lệ theo KM-04, cấm agent tự giảm, xin quy ước cho conflict floor |
| Hoàn tiền/ship | Giá nào làm cơ sở8%, ship/fee có hoàn, freeship có bao phụ thu bulky | Tool trả breakdown và pending phần chưa có quy tắc, agent diễn đạt đúng phần đã xác minh |
| Eligibility lịch sử | Bản cũ thiếu một số ngoại lệ, snapshot warranty/catalog có thể thiếu | Dùng nguồn lịch sử có căn cứ, handoff trường hợp chưa đủ dữ liệu |
| Ghi âm và xóa | NQ-03 lưu12tháng và QT-06 xóa profile/episode72h cần scope rõ | Ghi yêu cầu và deadline, thông báo đúng phạm vi xử lý đã xác nhận |

### Thứ tự tích hợp vào graph

1. Chuẩn hóa intent và bảo toàn task xuyên lượt trong `context.py`, thay regex chốt chung bằng action confirmation. Sửa tool availability trong `planner.py` cho cả inquiry và action.
2. Mở rộng policy resolver và spec lookup trong `policy_tools.py`, metadata chunk/access cấp section. Lọc restricted/future trước planner, giữ các hành vi PB luôn có hiệu lực.
3. Dùng helper eligibility/calendar/cart chung tại `tool_repository.py` cho đọc và ghi. Mỗi write kiểm lại ownership, version, qty, stock, quote và consent, lưu decision/effect idempotent.
4. Guard trước emit so các claim theo evidence đúng đối tượng/ngày/version. Kiểm callback/handoff/order/refund theo kết quả thật, theo dõi question budget và phần summary đã nói.
5. Redaction trước persistence/checkpoint, triển khai vòng đời request hậu mãi và privacy. Background worker cần durable queue và retry idempotent thay vì chỉ luồng process-local.
6. Nghiệm thu từng dòng ma trận bằng ca thành công, thiếu dữ kiện, bị từ chối và retry. Những rule có ngưỡng thêm test dưới/bằng/trên. Những rule có thời gian thêm trước/tại/sau mốc. Chạy đường provider thật với fixture model để kiểm schema tool rồi mới chạy benchmark LLM.

Ma trận này là thiết kế xử lý của từng policy. Các sai khác với mock và public samples ở D01–D06 vẫn phải được theo dõi khi xác định tiêu chí chấm chính thức.
