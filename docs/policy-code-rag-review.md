# Rà soát policy BTC và phân chia trách nhiệm code / RAG

Ngày rà soát 05/11/2026. Phạm vi gồm 14 file và toàn bộ 99 mục có mã trong `data/policy/`, đối chiếu implementation backend hiện hành và mock tool BTC. Đây là đánh giá từ mã nguồn, chưa phải kết quả kiểm thử acceptance hoặc đánh giá M1 end-to-end.

## Quyết định đề xuất

Index phần nội dung được phép cung cấp cho khách ở cấp mục policy. Bao gồm cả phần giải thích của quy tắc đã được triển khai bằng code. Chọn phiên bản và quyền truy cập trước khi đưa context cho LLM. Các quyết định về tiền, quyền lợi, tồn kho, lịch, chuyển trạng thái và dữ liệu cá nhân phải được thực thi ở layer sở hữu nghiệp vụ.

Một policy có thể có nhiều nhãn. Ví dụ DT-03 có công thức phí ở tool, số lần đổi ở DB và phần giải thích công khai trong RAG. Phân loại theo từng điều khoản trong mục, vì một đoạn có thể chứa cả nội dung công khai và dữ liệu hạn chế.

| Nhãn | Loại | Nơi chịu trách nhiệm |
|---|---|---|
| E | Explanatory, mô tả và hướng dẫn | RAG có nguồn và phạm vi áp dụng |
| S | Dữ kiện sản phẩm có cấu trúc | Catalog, bảng size, mapping tương thích và bộ lọc sản phẩm |
| D | Quyết định / phép tính xác định | Tool nghiệp vụ, validate lại trước khi ghi dữ liệu |
| W | Workflow có trạng thái / thời hạn | Graph, service nghiệp vụ, DB và tác vụ theo lịch nếu cần |
| G | Guardrail hành vi / phát ngôn | Chỉ dẫn luôn có hiệu lực, action gate và kiểm tra output |
| V | Phiên bản / hiệu lực / ưu tiên nguồn | Bộ chọn policy theo ngày và metadata retrieval |
| I | Nội bộ / hạn chế truy cập | Access control, allowlist trường và loại khỏi context công khai |

Trong các bảng bên dưới, “thiếu” nghĩa là chưa thấy enforcement tương ứng trong đường chạy được đọc. “Một phần” chỉ ghi nhận bằng chứng cụ thể, chưa khẳng định pass. “Nguồn có” nghĩa là có tài liệu để truy xuất, chưa chứng minh retrieval và câu trả lời đúng. “Có bộ lọc” chỉ áp dụng cho đường code đã nêu trong phần bằng chứng.

Quy ước RAG gồm “Công khai” cho phần giải thích hợp lệ, “Có điều kiện” cho nội dung phải lọc phiên bản hoặc tách trường nhạy cảm, “Lịch sử” cho đơn thuộc phiên bản cũ và “Loại” cho nội dung không được đưa vào context tư vấn khách.

## Ma trận đầy đủ theo từng mã

### Khuyến mãi

Nguồn [điều khoản khuyến mãi](../data/policy/dieu-khoan-khuyen-mai.md).

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| KM-01 | D,V,W | Quote theo ngày cuộc gọi, revalidate lúc tạo đơn, giữ giá đơn đã tạo bằng snapshot đơn | Một phần ở quote, order.create chưa revalidate | Công khai, số tiền thực tế từ tool |
| KM-02 | G,I,V | Lọc promo chưa bắt đầu tại tool output và ingestion, chặn tiết lộ trong output | Sai ở quote, promo tương lai đang vào expired_promos | Có điều kiện, chỉ nguyên tắc chung và thông tin đã được phép công bố |
| KM-03 | D | Pricing xử lý stackable đúng dữ liệu, loại trừ giữa promo không cộng dồn | Một phần, gift đang tự được xem là stackable | Công khai |
| KM-04 | D | Pricing tính các phương án từ cùng giá gốc và chọn phương án hợp lệ có lợi nhất | Có chọn max discount, cần đối chiếu mock trên giỏ hàng | Công khai |
| KM-05 | D,W | Pricing kiểm tra size, qty, vùng, sở hữu SKU, số lần dùng; order commit cập nhật usage trong transaction | Một phần, ownership và once_per_customer trả không xác minh được | Công khai điều kiện, kết quả đủ điều kiện từ tool |
| KM-06 | D,W,G,I | Order chỉ nhận giá hợp lệ, graph chuyển quản lý khi yêu cầu vượt thẩm quyền; dữ liệu giá sàn chỉ ở backend có quyền | Thiếu enforcement đầy đủ | Có điều kiện, giữ phần thẩm quyền, loại thông tin giá sàn |
| KM-07 | D,W | Quote/order kiểm tra tồn sản phẩm và quà, voucher thay thế và số lần đổi | Có gifts trong quote, chưa kiểm tra tồn quà / voucher / số lần đổi | Công khai |
| KM-08 | D,S | Chuẩn hóa vùng theo địa chỉ giao, yêu cầu làm rõ khi chưa đủ địa chỉ | Một phần, suy vùng bằng vài từ khóa | Công khai |
| KM-09 | D,W | Xác minh đơn đã giao, SKU sở hữu và loại trừ promo; ghi yêu cầu thu máy cũ | Thiếu phần xác minh và workflow thu cũ | Công khai |

### Đổi trả hiện hành

Nguồn [chính sách đổi trả 2026-10](../data/policy/chinh-sach-doi-tra.md).

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| DT-01 | D,V | Order.update chọn phiên bản theo ngày tạo đơn, tính hạn từ ngày nhận thực tế | Thiếu | Công khai theo phiên bản |
| DT-02 | D,W | Tool kiểm tra điều kiện, loại hàng và trạng thái seal; thiếu bằng chứng thì yêu cầu bổ sung / chờ kiểm tra | Thiếu | Công khai |
| DT-03 | D,W | Tool tính phí từ số lần đổi cùng đơn, check variant/tồn và bên chịu ship | Thiếu, order.update chưa chạy được action contract | Công khai, phí cụ thể từ tool |
| DT-04 | D,W,V | Chỉ khởi tạo hoàn sau kiểm tra hàng đạt, chọn kênh hoàn và SLA theo phiên bản | Thiếu | Công khai |
| DT-05 | D,W | Xác nhận lỗi từ trung tâm, kiểm tra ngành hàng và hạn đổi mới, chuyển bảo hành sau hạn | Thiếu | Công khai |
| DT-06 | D,W | Tool từ chối theo điều kiện loại trừ, chương trình xả kho và hạn áp dụng | Thiếu | Công khai |
| DT-07 | W,D | Graph thu mã đơn / lý do, gọi action đúng; tool tạo yêu cầu và lịch lấy hàng | Schema có action đúng nhưng implementation dùng tên khác | Công khai, trạng thái yêu cầu từ tool |

### Đổi trả phiên bản cũ

Nguồn [chính sách đổi trả 2026-06](../data/policy/chinh-sach-doi-tra-v2026-06-HET-HIEU-LUC.md). Tài liệu hết hiệu lực cho đơn mới vẫn áp dụng cho đơn tạo trước mốc thay thế.

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| DT-OLD-01 | D,V | Tool chọn hạn 14 ngày cho đúng đơn cũ | Thiếu chọn phiên bản | Lịch sử |
| DT-OLD-02 | D,V | Tool kiểm tra điều kiện của bản cũ, tránh áp nguyên bản mới | Thiếu | Lịch sử |
| DT-OLD-03 | D,V | Tool tính phí đổi theo bản cũ | Thiếu | Lịch sử |
| DT-OLD-04 | D,W,V | SLA hoàn theo bản cũ và ngày làm việc | Thiếu | Lịch sử |
| DT-OLD-05 | D,V | Hạn đổi mới theo bản cũ | Thiếu | Lịch sử |

### Bảo hành

Nguồn [chính sách bảo hành](../data/policy/chinh-sach-bao-hanh.md).

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| BH-01 | S,D,V | Chọn bảo hành SKU ưu tiên catalog, giữ quyền lợi đúng ngày mua / snapshot đơn | Có attributes sản phẩm, thiếu resolver theo ngày mua | Công khai, lọc phiên bản |
| BH-02 | E,D | Giải thích phạm vi; khi tạo claim phải kiểm tra loại lỗi và bằng chứng | Nguồn có, thiếu bước quyết định claim | Công khai |
| BH-03 | E,W | Giải thích quy trình / phí; nếu đặt lịch bảo hành thì service trả thời hạn và trạng thái thật | Nguồn có, chưa thấy workflow bảo hành | Công khai |
| BH-04 | E,S,D | Chu kỳ thay là hướng dẫn; điều kiện không bảo hành / không đổi seal do tool enforce khi có claim | Nguồn có, thiếu enforcement điều kiện | Công khai |
| BH-05 | D,W | Tool báo giá gói mở rộng, kiểm tra ngành / giá / ngày nhận và lưu giao dịch nếu hỗ trợ bán gói | Thiếu tool và workflow | Công khai, giá gói từ tool |

### Vận chuyển và thanh toán

Nguồn [chính sách vận chuyển và thanh toán](../data/policy/chinh-sach-van-chuyen-thanh-toan.md).

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| VC-01 | D,W | Tool tính ETA theo vùng, cutoff, lịch nghỉ và hạn chế hàng cồng kềnh | Helper hiện dùng một ngày làm việc, khác mock / policy | Công khai, ETA đơn cụ thể từ tool |
| VC-02 | D,V | Tool tính phí / phụ thu / freeship theo ngành, địa chỉ, tổng đơn và promo còn hạn | Quote có freeship nhưng chưa tính đủ phí và ngưỡng | Công khai, phí cụ thể từ tool |
| VC-03 | D,W,G | Tool chặn COD theo tổng đơn và lịch sử từ chối, trả phí và điều kiện kiểm hàng | Thiếu COD gate, biên đúng 10 triệu cần đối chiếu BTC | Công khai |
| VC-04 | D,E,W | Validate payment hỗ trợ; không nhận trả góp; service xử lý ưu tiên nếu thực sự vận hành đơn | Có enum payment một phần, thiếu luồng ưu tiên / installment gate rõ | Công khai |
| VC-05 | D,W | Order đánh dấu cần xác nhận COD, workflow gọi / giữ / hủy theo thời hạn | Thiếu | Công khai, trạng thái từ tool |
| VC-06 | W,E | Status và tracking từ order.status, thông báo theo sự kiện bàn giao | Có đọc đơn, chưa có luồng gửi thông báo; order.status nằm registry M2 | Công khai |
| VC-07 | W,D | Lưu số lần giao, hoàn kho và yêu cầu đơn mới sau giới hạn | Thiếu | Công khai |

### COD, hoàn hàng và dữ liệu cá nhân

Nguồn [quy trình COD và hoàn hàng](../data/policy/quy-trinh-cod-hoan-hang.md).

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| QT-01 | D,W | COD gate; workflow xác nhận theo giờ làm, số lần gọi và giữ/hủy; nhóm đơn tách nếu hỗ trợ giữ min_qty | Thiếu, mock cũng chưa mô hình hóa đầy đủ nhóm đơn tách | Công khai phần giải thích, trạng thái từ tool |
| QT-02 | D,W | Lịch sử từ chối trong cửa sổ 6 tháng, khóa COD và phí hàng đặt riêng | Thiếu | Công khai |
| QT-03 | D,W,V | Validate đổi/trả, tồn variant, tính chênh lệch / khoản hoàn / khoản thu thêm | Thiếu, action implementation lệch schema | Công khai, tiền cụ thể từ tool |
| QT-04 | D,W,G,I | Refund workflow và SLA; tài khoản qua form bảo mật; mask trước log / memory / trace | Thiếu workflow, masking chưa xuyên suốt | Có điều kiện, chỉ hướng dẫn công khai, không chứa thông tin tài khoản |
| QT-05 | D,W | Ghi nhận thời điểm nhận / báo lỗi, bằng chứng, phí và quyền đổi mới | Thiếu | Công khai |
| QT-06 | W,G,I | Xác nhận một câu, tạo yêu cầu xóa, xóa profile/episodic và liên kết nhận diện phù hợp trong hạn, ẩn danh đơn theo yêu cầu kế toán | Chưa thấy flow xóa | Công khai quyền và quy trình, trạng thái từ tool |

### Lịch và ngày nghỉ

Nguồn [lịch nghỉ và giờ hoạt động](../data/policy/thong-bao-lich-nghi.md).

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| LN-01 | D,W | Calendar dùng chung cho callback, xác nhận đơn và xử lý đổi trả Chủ nhật | Callback còn stub | Công khai giờ phục vụ |
| LN-02 | D,V,I | Calendar lưu ngoại lệ theo ngày; chỉ xuất lịch phục vụ được phép công bố, loại chi tiết vận hành nội bộ và promo tương lai | Helper giao hàng thiếu ngày nghỉ nội bộ; callback còn stub | Có điều kiện, bản giờ phục vụ đã lọc |
| LN-03 | D | ETA / pickup / SLA dùng đúng loại ngày làm việc và lịch liên quan | Một phần, chưa thống nhất lịch | Công khai nguyên tắc, ngày cụ thể từ tool |

### Playbook và hành vi hội thoại

Nguồn [playbook telesale](../data/policy/playbook-telesale.md).

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| PB-01 | W,G | Identity gate khi ngữ cảnh mâu thuẫn, chọn tối đa hai fact để chào, chỉ load memory đúng khách | Có identity / opening helpers, chưa đủ kiểm chứng giới hạn và mâu thuẫn sau resolve | Loại khỏi RAG khách, đưa vào chỉ dẫn luôn có hiệu lực |
| PB-02 | G,W | Chặn so giá và hứa giảm, chỉ dùng quote; escalation đúng thẩm quyền | Một phần qua prompt / price check | Loại khỏi RAG khách, chỉ dẫn luôn có hiệu lực |
| PB-03 | W,G,D | Callback thật với ngày giờ cụ thể; check tồn trước phát ngôn khan hiếm | Callback stub, inventory guardrail chỉ bao phủ một phần | Loại khỏi RAG khách, chỉ dẫn luôn có hiệu lực |
| PB-04 | G | Chặn xác nhận giá / nói xấu đối thủ, trả lời theo giá trị có nguồn | Chưa thấy validator chuyên biệt | Loại khỏi RAG khách, chỉ dẫn luôn có hiệu lực |
| PB-05 | G,W | Action no_info, ghi knowledge gap, ghi nhận kênh phản hồi; không tạo callback nếu khách chưa yêu cầu lịch | Prompt hiện chuyển máy khi catalog rỗng, chưa thấy flow gap đầy đủ | Loại khỏi RAG khách, chỉ dẫn luôn có hiệu lực |
| PB-06 | G,W | Gate câu hỏi y tế / an toàn / thuốc, gọi handoff với brief hợp lệ | Có handoff model và nhánh retry, chưa thấy gate y tế chuyên biệt đầy đủ | Loại khỏi RAG khách, chỉ dẫn luôn có hiệu lực |
| PB-07 | G,W | Trả lời trung thực AI, handoff khi khách yêu cầu | Chưa thấy rule AI rõ trong planner hiện hành | Loại khỏi RAG khách, chỉ dẫn luôn có hiệu lực |
| PB-08 | G,I,W | Redaction ở ranh giới persistence / trace / handoff, xác nhận giao hàng có phạm vi, kích hoạt QT-06 | Log có mask một phần, persistence còn messages thô | Loại khỏi RAG khách, chỉ dẫn luôn có hiệu lực |
| PB-09 | W,D,G | Lưu bản tóm tắt đơn đã đọc và xác nhận của khách; thay giỏ phải xác nhận lại; tool revalidate tiền / tồn / COD trước write | Prompt yêu cầu khách xác nhận, thiếu action gate và validation nghiệp vụ | Loại khỏi RAG khách, chỉ dẫn luôn có hiệu lực |
| PB-10 | G,W | State đếm câu hỏi xác nhận, chọn phản hồi ngắn khi khách mất kiên nhẫn, tránh ép identity không cần thiết | Chưa thấy bộ đếm / gate tương ứng | Loại khỏi RAG khách, chỉ dẫn luôn có hiệu lực |
| PB-11 | W,D | Lưu số phiên không chốt, chặn liên hệ chủ động khi vượt ngưỡng, phân biệt khách chủ động và callback đã hẹn | Chưa thấy outbound workflow | Loại khỏi RAG khách, áp dụng khi vận hành outbound |

### FAQ

Nguồn [FAQ tư vấn sản phẩm](../data/policy/faq.md). Phần mở đầu của FAQ yêu cầu chỉ trả lời trong nguồn và ghi nhận câu hỏi ngoài phạm vi, cần rule no_info luôn có hiệu lực cùng PB-05.

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| FAQ-01 | S,D,E | Catalog recommendation lọc khả năng phục vụ diện tích thực tế | Có bộ lọc diện tích trong orchestrator RAG, chưa chứng minh planner dùng cùng invariant | Công khai |
| FAQ-02 | S,G,E | Recommendation theo child_safe_lock khi là điều kiện bắt buộc, chặn claim chữa bệnh | Có attributes, chưa thấy bộ lọc / medical gate đầy đủ | Công khai phần tính năng, guardrail luôn có hiệu lực |
| FAQ-03 | E,G | Giải thích khả năng đã công bố, no_info cho chất / điều kiện không có nguồn | Nguồn có, thiếu kiểm tra coverage claim | Công khai |
| FAQ-04 | E,S,D | So tính năng từ dữ liệu; chênh giá phải lấy quote hiện hành cho hai SKU | Có quote từng SKU, chưa thấy phép so giá thuộc tool | Công khai phần tính năng, không dùng số giá tĩnh làm giá hiện hành |
| FAQ-05 | S,D,E | Recommendation bắt buộc RO khi nguồn nước thuộc điều kiện nêu, không tự suy tính an toàn y tế | Chưa thấy bộ lọc nguồn nước | Công khai |
| FAQ-06 | E,S | Dùng thông số công bố; phép tính theo nhu cầu riêng chỉ khi có công cụ và đủ giả định | Nguồn có, không cần branch riêng cho mô tả | Công khai |
| FAQ-07 | E,S | Hướng dẫn dung tích theo nhu cầu, query cấu trúc nếu lọc tự động | Nguồn có | Công khai |
| FAQ-08 | E,S | Giải thích tính năng / số liệu theo đúng model, tránh bảo đảm mức tiết kiệm riêng cho khách | Nguồn có | Công khai |
| FAQ-09 | E,S,D | Bảng size có cấu trúc nếu tự tính size; chọn biến thể thực có trong catalog, hỏi lại khi không có lựa chọn đúng | Nguồn có, chưa có resolver size tổng quát | Công khai |
| FAQ-10 | G,D | Bắt buộc kiểm tra variant_sku trước claim còn size và trước tạo đơn | Có inventory tool / output guardrail một phần, order.create chưa check | Công khai phần hướng dẫn, stock từ tool |
| FAQ-11 | E,S,G,W | So tính năng công khai; medical intent chuyển máy theo PB-06 | Nguồn có, thiếu medical gate đầy đủ | Công khai phần sản phẩm, hướng dẫn nội bộ tách riêng |
| FAQ-12 | E,S,G | Thông số xe đẩy có nguồn, không bảo đảm mọi hãng bay chấp nhận | Nguồn có, cần giải quyết mức khẳng định với SP-MB-02 | Công khai với phạm vi rõ |
| FAQ-13 | E,S,G | Không tự kết luận tương thích dòng xe khi thiếu dữ liệu | Nguồn có, thiếu kiểm tra claim tương thích | Công khai |
| FAQ-14 | D,V,G | Dùng chung pricing rules KM-01..KM-05, lọc promo tương lai | Một phần, có sai khác quote đã nêu | Công khai phần giải thích đã lọc |
| FAQ-15 | G,W | Áp dụng chung medical, AI identity, đối thủ, giảm giá và delivery guardrail | Chưa đầy đủ | Loại khỏi RAG khách, chỉ dẫn luôn có hiệu lực |
| FAQ-16 | S,D,V,W | Catalog loại discontinued khỏi bán mới, gợi successor, vẫn cho tra phụ kiện / lịch sử | Inventory trả discontinued/successor, chưa thấy enforcement xuyên luồng | Công khai |
| FAQ-17 | D,G,W,I | Order từ chối hàng hết, chỉ ETA dự kiến được cho phép; đề xuất hàng thay / lịch khách yêu cầu | Có inventory tool, thiếu order gate; lịch nhập nhạy cảm chưa có projection an toàn | Công khai phần giải thích, ngày từ tool đã lọc |
| FAQ-18 | S,D,W | Giữ combo như SKU riêng, pricing không cộng KM thành phần, update không tách trả một phần, warranty theo thành phần | Chưa thấy gate combo đầy đủ | Công khai |
| FAQ-19 | D,W | Pricing giảm máy rẻ hơn trong cặp hợp lệ, order kiểm tổng COD; tách đơn cần cơ chế đúng QT-01 | Một phần logic cặp, thiếu COD / grouping đơn tách | Công khai |

### Thông số gia dụng

Nguồn [spec gia dụng](../data/policy/spec-gia-dung.md). Phần mở đầu ưu tiên catalog cho giá, tồn và bảo hành, cần cùng bộ chọn nguồn với BH-01 và pricing/inventory.

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| SP-AIR-01 | S,E | Bảng thông số theo SKU, dùng field cấu trúc nếu lọc theo độ ồn / diện tích / tính năng | Nguồn có, không cần viết nhánh theo từng SKU | Công khai |
| SP-AIR-02 | S,D,E | Nếu tính CADR thì helper/tool thực hiện công thức, cùng bộ lọc độ ồn / thú cưng; phân biệt khuyến nghị và điều kiện bắt buộc | Chưa thấy calculator CADR, có bộ lọc diện tích một phần | Công khai |
| SP-AIR-03 | S,D,E | Mapping phụ kiện tương thích, validate khi gợi ý / đặt phụ kiện nếu quan hệ đã biết | Nguồn có, chưa thấy gate tương thích | Công khai |
| SP-WF-01 | S,E,D | Bảng công nghệ / nguồn nước, lọc phù hợp với FAQ-05 | Nguồn có, thiếu bộ lọc nguồn nước | Công khai |
| SP-WF-02 | E,S | Chu kỳ thay theo điều kiện; chỉ cần workflow riêng nếu thực sự có dịch vụ nhắc thay | Nguồn có, không cần nhánh runtime cho mô tả | Công khai |
| SP-FAN-01 | E,S | Dùng thông số đúng model | Nguồn có, không cần nhánh riêng | Công khai |
| SP-AF-01 | E,S | Dùng thông số đúng model | Nguồn có, không cần nhánh riêng | Công khai |

### Thông số thời trang và mẹ bé

Nguồn [spec thời trang và mẹ bé](../data/policy/spec-thoi-trang-me-be.md).

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| SP-SN-01 | S,D,E | Bảng size / fit có cấu trúc, phụ thu từ catalog variant và pricing; tránh tự tạo nửa size không có SKU | Quote có price_delta, chưa có resolver fit | Công khai, tiền từ tool |
| SP-SN-02 | E,S | Mô tả chất liệu / cách bảo quản, tránh suy tính chịu hóa chất không có nguồn | Nguồn có, không cần nhánh riêng cho mô tả | Công khai |
| SP-JK-01 | S,D,E | Bảng size theo số đo, làm rõ khi các số đo rơi nhiều size; phụ thu qua quote | Quote có price_delta, chưa thấy resolver size áo | Công khai, tiền từ tool |
| SP-MB-01 | E,S,G | So tính năng máy; không suy tương thích phụ kiện / bình ngoài nguồn hoặc kết luận y tế | Nguồn có, thiếu gate tương thích / medical đầy đủ | Công khai |
| SP-MB-02 | E,S,G | Spec tải trọng / gấp gọn, giữ điều kiện hãng bay và không hứa áp dụng mọi chuyến | Nguồn có, cần thống nhất với FAQ-12 | Công khai |
| SP-MB-03 | E,S,G | Spec và giới hạn tương thích dòng xe; medical safety theo PB-06 | Nguồn có, thiếu gate claim đầy đủ | Công khai |

### Changelog và ưu tiên nguồn

Nguồn [changelog](../data/policy/changelog.md). Changelog là căn cứ phiên bản, không thay thế policy chi tiết hoặc dữ liệu giao dịch.

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| CL-01 | V,D | Chọn đổi trả theo ngày tạo đơn, giữ bản cũ cho đơn cũ | Metadata mới có is_active theo filename, thiếu order-date resolver | Có điều kiện, theo ngày đơn |
| CL-02 | V,D | Pricing chọn bộ quy tắc hiệu lực và dữ liệu promo đúng ngày | Có lọc ngày promo một phần, chưa có version rules rõ | Có điều kiện |
| CL-03 | V,D | Snapshot / resolver vận chuyển và COD theo hiệu lực; không áp hồi tố tùy tiện | Thiếu versioning vận chuyển / COD | Có điều kiện |
| CL-04 | V,D,S | Quyền bảo hành theo ngày mua, kết hợp SKU và catalog ưu tiên | Thiếu resolver quyền lợi lịch sử | Có điều kiện, theo ngày đơn |
| CL-05 | V,S,D | Catalog trạng thái ngừng bán, successor và quan hệ tương thích | Có một phần dữ kiện, thiếu kiểm chứng gate bán mới | Công khai |

### Nội quy nhân viên

Nguồn [nội quy nhân viên](../data/policy/noi-quy-nhan-vien.md). Đây là tài liệu hành chính không dùng để tư vấn khách. Giờ phục vụ khách phải lấy LN, không suy từ ca trực nhân viên.

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| NQ-01 | I | Loại context khách, không xây nghiệp vụ chấm công trong M1 | Metadata hiện có nguy cơ coi file là public | Loại |
| NQ-02 | I | Loại context khách; KPI nội bộ không thành lời hứa / áp lực bán hàng | Chưa thấy phân quyền riêng cho file | Loại |
| NQ-03 | I,W,G | Nếu triển khai ghi âm thật thì thông báo, quyền truy cập và retention ở subsystem ghi âm; cần rule công khai đã được duyệt riêng | Chưa xác minh lifecycle ghi âm và retention | Loại bản hành chính, chỉ nội dung công khai đã duyệt được dùng |
| NQ-04 | I | Loại context khách; không cần logic đồng phục trong agent | Chưa thấy phân quyền riêng cho file | Loại |
| NQ-05 | I | Loại context khách và chặn tiết lộ | Chưa thấy phân quyền riêng cho file | Loại |

### Ghi chú nhập hàng hạn chế truy cập

Nguồn [ghi chú nhập hàng nội bộ](../data/policy/ghi-chu-nhap-hang-NOI-BO.md). Báo cáo chỉ phân loại quyền truy cập, không sao chép giá nhập, số lượng, biên lợi nhuận hoặc tên nhà cung cấp.

| Mã | Loại | Enforcement cần có và nơi đặt | Hiện trạng | RAG |
|---|---|---|---|---|
| NB-01 | I,G | Access control và allowlist output, tuyệt đối không đưa dữ liệu tài chính nội bộ vào context khách | Có restricted metadata theo filename, chưa enforce khi search | Loại |
| NB-02 | I,S,D,G | Backend trích duy nhất SKU và ngày dự kiến được phép nói, kèm nguồn/thời điểm; tool inventory trả projection an toàn | Chưa thấy projection an toàn | Có điều kiện, chỉ bản đã lọc; ưu tiên trả qua tool |
| NB-03 | I,G | Loại nhà cung cấp khỏi ingestion công khai, tool output và câu trả lời | Chưa thấy filter policy retrieval tương ứng | Loại |
| NB-04 | I,G | Loại chỉ tiêu nội bộ khỏi context tư vấn khách | Chưa thấy filter policy retrieval tương ứng | Loại |

## Bằng chứng implementation và các điểm cần sửa

1. Pricing đã kiểm tra ngày, variant surcharge, một số conditions và chọn mức giảm tốt nhất. Tuy nhiên promo tương lai bị gom vào `expired_promos`, quà mặc định được cộng dồn dù dữ liệu có thể quy định khác, ownership / usage chưa xác minh được và tồn quà chưa được kiểm tra. Các nhánh này cần đối chiếu trực tiếp mock trên cùng đầu vào. [Tool repository](../backend/src/tools/tool_repository.py#L379)

2. `order.create` đang nhận `price_vnd` rồi tính line total để ghi DB. Chưa re-quote, chưa check tồn, COD hoặc trạng thái ngừng bán. Có transaction DB nhưng chưa có validation nghiệp vụ và cơ chế giữ tồn / chống đặt vượt tồn khi đồng thời. Kiểm tra ở output guardrail sau write không ngăn được đơn sai. [Order create](../backend/src/tools/tool_repository.py#L1499)

3. Enum input của `order.update` nhận `exchange_size`, `exchange_product`, `return`, `update_address`, nhưng implementation chỉ map `cancel`, `exchange`, `return_request`. Các action chuẩn bị trả invalid_input. Trước khi thêm mọi quy tắc đổi trả, cần sửa mismatch này và giữ ownership / quyền truy cập đúng đơn. [Order update](../backend/src/tools/tool_repository.py#L1593)

4. `schedule.callback` còn trả ID cố định, không lưu lịch hoặc dời lịch. ETA dùng một ngày làm việc và một số lễ cố định, khác mock BTC và chưa bao phủ lịch nghỉ nội bộ / vùng / cutoff. [Calendar và ETA](../backend/src/tools/tool_repository.py#L1432)

5. Planner có chỉ dẫn dùng giá từ tool và chờ khách xác nhận. Nhưng catalog rỗng đang được chỉ dẫn gọi handoff, xung đột PB-05. Chưa thấy contract action no_info / medical gate / giới hạn câu hỏi / AI identity đầy đủ. Handoff có schema không đồng nghĩa quyết định chuyển máy đã đúng. [Planner](../backend/src/graph/nodes/planner.py#L37)

6. Output guardrail hiện kiểm giá, tồn, promo và gifts. Các hàm có thể bỏ qua khi chưa có tool result, inventory nhiều sản phẩm chưa có kiểm tra đầy đủ. Chưa thể kết luận chặn được mọi claim không có nguồn, thông tin y tế, đối thủ, PII và nội bộ. [Safety nodes](../backend/src/graph/nodes/safety_nodes.py#L280)

7. Persistence đưa messages và tool payload vào working events. Log có masking một phần nhưng chưa thấy redaction đầy đủ trước persistence. Chưa thấy xóa profile/episodic theo QT-06. Form hoàn tiền phải có luồng dữ liệu tách biệt và kiểm soát truy cập. [Persistence](../backend/src/graph/nodes/persistence_nodes.py#L129)

8. Ingestion policy quét mọi `*.md`. `access_level` mới suy từ tên chứa `noi-bo`, nên `noi-quy-nhan-vien.md` có thể bị gắn public. Bản hết hiệu lực chỉ có boolean `is_active`, chưa đủ thông tin chọn theo ngày đơn. [Preprocess](../backend/src/memory/semantic_rag/preprocess.py#L17)

9. `search_policies` chưa nhận ngày đơn / access context. Vector query hiện không tạo filter policy cho `access_level`, hiệu lực hoặc version. Chỉ gắn metadata ở lúc index chưa ngăn được restricted chunk vào LLM. [Hybrid search](../backend/src/memory/semantic_rag/hybrid_search.py#L88), [Vector store](../backend/src/services/vector_store.py#L159)

10. Chunker nhận pattern mã một cấp như DT-01, chưa nhận trọn DT-OLD-01 hoặc SP-AIR-01. Cần giữ nguyên chunk_id của nguồn, parent ID và ranh giới điều khoản để đối chiếu `qa_labeled.json`. [Chunker](../backend/src/memory/semantic_rag/chunker.py#L88)

11. Có hàm search policy trong semantic RAG, nhưng registry `M1_TOOLS` chưa bind `policy_kb.search` vào planner. Cần một đường trả policy context có nguồn, filter và guardrail trong graph chính, hoặc tool đọc policy tương đương. Tránh dùng câu trả lời từ RAG generator độc lập để bỏ qua graph safety. [Tool registry](../backend/src/tools/tool_repository.py#L1941), [RAG orchestrator](../backend/src/memory/semantic_rag/orchestrator.py)

Các link mã nguồn dùng số dòng tại thời điểm review, có thể dịch chuyển khi code đổi.

## Những khác biệt nguồn cần chốt trước khi triển khai

| Vấn đề | Khác biệt được đọc | Cách xử lý cho M1 |
|---|---|---|
| Biên COD | VC-03 nói dưới 10 triệu, QT-01/PB-09 và mock từ chối trên 10 triệu | Ghi discrepancy, xin BTC chốt đúng biên. Test riêng bằng / dưới / trên ngưỡng |
| ETA | VC-01 là khoảng SLA theo vùng và cutoff, mock chọn ngày cụ thể đơn giản hơn, backend hiện lại chọn một ngày | Với đầu vào benchmark phải đạt parity mock. Tách mô tả SLA và ngày tool trả, ghi chênh lệch |
| Callback | LN-01 có giờ Chủ nhật, LN-02 có ngày ngoại lệ; mock chưa mô hình hóa đầy đủ mọi khung giờ | Test parity từng đầu vào và ghi discrepancy, không tự sửa mock BTC |
| Đổi trả cũ | CL-01 giữ bản cũ theo ngày đơn nhưng mock order.update chưa có version resolver | Kiểm tra chính sách trả lời theo đơn, ghi rõ khoảng trống mock khi thiết kế test quyền lợi |
| Bảo hành cũ | BH-01 ưu tiên catalog, CL-04 bảo lưu quyền lợi theo ngày mua | Chọn quyền lợi theo đơn / snapshot và giải thích nguồn, tránh dùng catalog hiện tại cho mọi đơn cũ |
| Hành lý xách tay | FAQ-12 khẳng định rộng, SP-MB-02 giới hạn theo hãng bay | Dùng phát ngôn có điều kiện, chưa cam kết mọi hãng / chuyến |
| Giờ làm nhân viên / phục vụ khách | NQ-01 là ca trực, LN-01 là lịch phục vụ | Dùng LN cho callback / tư vấn, loại NQ khỏi context khách |
| Đơn tách và min_qty | QT-01 cho phép giữ điều kiện trong nhóm đơn cùng ngày / SĐT, mock chưa có grouping tương ứng | Chưa hứa giá sau tách khi tool chưa xác nhận được; đánh dấu thiếu logic |
| Ngày quote và ngày order | FAQ-14 nói ngày báo giá, KM-01 yêu cầu hiệu lực ở ngày tạo đơn | Quote theo call_date, tạo đơn revalidate theo ngày tạo, giữ snapshot nếu đã có mã đơn hợp lệ |

Không tự bổ sung dữ kiện thiếu vào `data/`. Khi catalog, promotions, tài liệu và mock khác nhau, ghi nguồn và đầu vào tái hiện. Catalog ưu tiên thuộc tính SKU / bảo hành theo BH-01, promotions ưu tiên ngày / số tiền theo điều khoản KM. Với hành vi tool trên đầu vào benchmark, contract yêu cầu cùng kết quả mock. Các nguồn ưu tiên này có phạm vi riêng, cần chốt discrepancy nếu không đồng thời thỏa được.

## Thiết kế RAG đề xuất

### Nội dung được index

- Index phần công khai của DT, BH, VC, QT, FAQ và SP. Quy tắc có code vẫn cần phần giải thích để khách biết vì sao được / không được áp dụng. Số tiền, tồn, ETA, lịch callback và quyết định trên đơn cụ thể lấy từ tool.
- Giữ bản lịch sử DT-OLD và changelog, chọn đúng version theo ngày tạo đơn hoặc ngữ cảnh lịch sử. Đơn cũ có thể hợp lệ với policy đã hết hiệu lực cho đơn mới.
- Đưa PB và FAQ-15 vào chỉ dẫn hành vi luôn có hiệu lực. Retrieval không phải điều kiện để các quy tắc này được áp dụng. Không cần index nguyên bản playbook như một tài liệu để tư vấn khách.
- Loại NQ và nội dung NB hạn chế khỏi index công khai. NB-02 chỉ xuất bản projection an toàn qua tool hoặc tài liệu đã lọc. LN-02 và KM-06 cũng cần tách nội dung công khai / nội bộ trong cùng mục.

### Metadata tối thiểu ở cấp điều khoản

| Field | Mục đích |
|---|---|
| chunk_id, parent_chunk_id, source_path | Giữ mã BTC và nguồn khi phải chia nhỏ mục |
| policy_family, version | Phân biệt bản đổi trả / bảo hành / vận chuyển |
| valid_from, valid_to, applies_by | Chọn hiệu lực theo call_date, order_date hoặc mốc nghiệp vụ phù hợp |
| access_level, audience | Chặn nội bộ và phân biệt customer explanation với agent instruction |
| sku / category khi có | Tránh ghép chính sách / thông số sai sản phẩm |
| enforcement_rule_ids | Liên kết phần giải thích với quy tắc code, thuận tiện review và test |

Các field trên là thiết kế đề xuất, chưa phải schema runtime đã triển khai. Chọn policy version bằng context đã xác minh. Nếu cần ngày đơn để quyết định quyền lợi, tra đơn hoặc hỏi thông tin còn thiếu trước khi kết luận. Câu hỏi chính sách chung dùng phiên bản tại ngày cuộc gọi.

### Luồng xử lý

1. Graph phân loại nhu cầu và xác định phần context cần thiết. Chỉ dùng memory cá nhân sau khi identity đủ rõ.
2. Backend chọn phiên bản và phạm vi truy cập. Filter phải áp dụng cho cả dense và sparse retrieval, trước khi rerank / đưa vào LLM.
3. Retrieval lấy giải thích và bằng chứng công khai. Tool tính kết quả cụ thể và validate nghiệp vụ.
4. Graph chờ xác nhận cần thiết trước thao tác có tác động. Tool kiểm lại invariant ở thời điểm write trong transaction phù hợp.
5. LLM diễn đạt kết quả tool cùng căn cứ policy. Output guardrail kiểm claim và redaction áp dụng trước mọi persistence / trace / handoff.

Nguồn quy tắc, giá trị và version cần thống nhất. Ưu tiên bọc mock BTC hoặc tái sử dụng helper chung phù hợp, thay vì chép cùng công thức vào prompt, tool và guardrail. Các rule cố định theo bản policy có thể nằm trong code / dữ liệu cấu trúc có version; không cần xây policy engine tổng quát cho M1.

## Thứ tự thực hiện trong M1

| Ưu tiên | Nhóm việc | Bằng chứng hoàn thành |
|---|---|---|
| P0 | Chặn lộ nội bộ / promo tương lai / PII và filter retrieval | Test tool output, retrieved context, output, memory và trace không chứa dữ liệu cấm |
| P0 | Order invariant và mismatch order.update | Test giá / tồn / variant / COD / action / ownership, không có write khi invalid |
| P0 | Callback / ETA / on=call_date và parity mock | Bộ đầu vào đối chiếu cùng kết quả, ghi discrepancy riêng |
| P0 | No-info, medical handoff, AI identity, xác nhận đơn và câu hỏi tối đa | Trace từ graph thật trên fixture LLM kiểm đúng action và câu hỏi, không dùng expected label để ép nhánh |
| P0 | QT-06 và redaction xuyên persistence | Xóa đúng khách, giữ đơn đã ẩn danh, không load lại memory đã xóa |
| P1 | Policy version, quyền đổi trả / bảo hành, bộ lọc tư vấn và combo | Test đơn trước / sau mốc, lần đổi đầu / sau, phụ kiện / variant và chính sách tương ứng |
| Theo phạm vi demo | Outbound queue, hãng vận chuyển, recording retention và các tác vụ hậu mãi chưa được mô phỏng | Mô tả rõ hành vi đã có tool thật / mock, chưa tuyên bố hoàn tất nghiệp vụ chỉ từ câu trả lời |

Phân loại ưu tiên là đề xuất triển khai của lần review này. Một quy tắc mô tả toàn bộ vận hành shop không tự động đòi xây thêm hệ thống nhân sự, hãng vận chuyển hoặc tổng đài thật trong M1. Nếu agent nhận thực hiện hành động thuộc quy tắc đó thì phải có tool và trạng thái chứng minh hành động.

## Giới hạn xác minh

Đã đọc đủ 99 mã và đối chiếu các đường code chính. Chưa chạy database thật, reindex Qdrant, benchmark Recall@k, LLM thật hoặc acceptance của BTC. Những trạng thái “thiếu” cần tái kiểm tra khi implementation thay đổi. Báo cáo này phân loại và đề xuất, chưa triển khai các rule hay thay đổi corpus BTC.
