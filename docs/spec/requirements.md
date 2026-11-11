# Đặc tả yêu cầu và ma trận truy vết

Nguồn: Markdown chính thức, theo [quy ước nguồn](README.md). Mã `Rxx` là mã nội bộ để truy vết, không phải mã BTC. M1 bắt buộc; M2 khuyến khích khi M1 ổn định; bonus chỉ tính khi M1 hoàn chỉnh. Cột kiểm chứng là bằng chứng cần thu, không phải kết quả đã đạt.

## Mục tiêu và ranh giới

Giải quyết bốn case ở A: khách quay lại bị hỏi từ đầu, ngữ cảnh phân mảnh đa kênh, bàn giao thiếu thông tin và kịch bản không tiến bộ theo feedback. B yêu cầu nhận thức → truy hồi → lập kế hoạch → tool → quan sát → ghi nhớ; hiệu quả phải đo được so với baseline không bộ nhớ. Người dùng chính: khách, telesale nhận bàn giao và nhóm QA/quản trị nội dung.

M1 là chat text và xử lý file ghi âm offline. Không cần hệ thống tổng đài thật, tích hợp Facebook/Zalo thật, voice real-time, GPU hay fine-tune. Đề mô tả nhu cầu đa kênh, nhưng không bắt buộc tích hợp API production của từng nền tảng; thiết kế dùng adapter mô phỏng có nhãn kênh và danh tính nhất quán.

## Yêu cầu M1 và mục chuẩn hóa cần xác nhận

| ID | Yêu cầu từ đề | Mục trong đề chính thức | Bằng chứng nghiệm thu | Thiết kế/kiểm chứng |
|---|---|---|---|---|
| R01 | ≥120 hội thoại transcript | C.1 | Manifest và transcript hợp lệ, không đếm kế hoạch sinh | Dataset card |
| R02 | ≥40 cuộc có audio và ≥1 giờ | C.1 | Audio tồn tại, tổng duration đo được | Dataset card |
| R03 | ≥30 khách có ≥2 cuộc | C.1 | Đếm customer ID phân biệt và session ID | Dataset card |
| R04 | ≥10 khách có cả gọi và chat | C.1 | Manifest liên kết danh tính và kênh | Dataset card |
| R05 | 1 ngành, 2 miền, ≥30 SKU và chính sách giá/KM/đổi trả/ship | C.1 | Phân bố, catalog và policy có nguồn | Dataset card |
| R06 | ≥3 persona: do dự hỏi người nhà, so giá, đã mua đổi size/khiếu nại | C.1 | Coverage từng persona | Dataset card |
| R07 | ASR có sẵn, chạy local; báo WER/CER trên ≥20 file | C.1; D | Model/config local, audio/reference/hypothesis và báo cáo | ASR tests |
| R08 | Chuẩn hóa số tiền, SĐT, ngày callback; phân cấp ITN cần xác nhận (S02) | C.1; A.5; PL C: ITN | Cặp input/output, giữ đúng thực thể | Normalization tests |
| R09 | Chuẩn hóa teencode, viết tắt, không dấu và Việt–Anh | C.1 | Bộ ví dụ, slot đúng | Text tests |
| R10 | Trích intent, sản phẩm, size/màu, giá đã báo, callback, người quyết định, outcome | C.1 | Bản ghi có cấu trúc gắn nguồn hội thoại | Extraction tests |
| R11 | Che SĐT/CCCD/địa chỉ trong log và trước khi gửi model ngoài | C.1; PL C | Kiểm tra payload ra ngoài và log, gồm tên/STK theo định nghĩa PII | Privacy tests |
| R12 | Working, episodic, profile memory | C.1 | Ba lifecycle và tái nạp đúng khách | Memory tests |
| R13 | Chính sách ghi/không ghi, đổi ý vô hiệu giá trị cũ | C.1 | Sau sửa chỉ một giá trị hiệu lực cho một slot | Supersession test |
| R14 | Nhận diện khách quay lại qua SĐT | C.2 | Hai phiên cùng khách dùng đúng lịch sử | Continuity test |
| R15 | Call Brief trước tư vấn: khách, số lần gọi, sản phẩm/giá/KM cũ, blocker, next action | C.2 | Brief đối chiếu lịch sử đúng khách | Brief test |
| R16 | Mở đầu xác nhận tiếp nối; không hỏi mở slot còn hợp lệ | C.2 | Transcript, nhãn câu hỏi/slot và RQR | RQR/CCR |
| R17 | Gọi ≥3 tool; nhóm nêu CRM, catalog/inventory, tạo đơn; giá/KM từ tool | C.2 | Schema và execution log thực tế | Tool tests |
| R18 | Giải thích prompt/cắt ngữ cảnh, gọi tool, timeout, ASR rác, LLM sai format, handoff | C.2 | Thiết kế và ca lỗi tái hiện được | Failure tests |
| R19 | Chat + audio offline; Brief ≤5s, TTFT p95 ≤3s, Total p95 ≤8s; demo 1 phiên đồng thời | C.2 | Timestamp, mẫu đo/config và demo | Latency plan |
| R20 | Chọn MCP hoặc A2A, giải thích lý do và phối hợp thật | C.3 | MCP: ≥2 server gồm memory và catalog/CRM; hoặc router+memory+sales dùng state/handoff thật | Integration tests |
| R21 | ≥20 kịch bản đa phiên, mỗi kịch bản 2–3 cuộc, kỳ vọng từng cuộc; thêm ≥5 ca khó | C.4 | Golden set và assertion khai báo trước | Test catalog |
| R22 | Một lệnh chạy script và in bảng tự động | C.4 | Lệnh chạy lại từ README sinh bảng | Evaluation run |
| R23 | RQR, CCR, TSR, HR, WER/CER và entity tiền/SĐT | C.4; A.1–5 | Trace/nhãn, tử số/mẫu số, báo cáo | Metric definitions |
| R24 | Baseline không memory xuyên phiên, cùng test/model/tham số, A.6 | C.4; A.6 | Cặp run chỉ khác nạp memory cũ; bảng chênh lệch và lượt/kịch bản | Paired runs |
| R25 | Ngưỡng kỳ vọng: RQR giảm tương đối ≥40%, TSR ≥70%, HR giá/KM ≤5% | C.4; A.1/4 | Kết quả thực đo, không đổi ngưỡng để công nhận đạt | Threshold checks |
| R26 | ≥2 nguồn feedback trong outcome, điểm eval, thumbs, khách nhắc lại | C.5 | Feedback có nguồn liên kết phiên/lượt | Feedback loop |
| R27 | ≥1 Knowledge Gap Loop hoặc Exemplar Bank | C.5 | Feedback dẫn đến thay đổi có sử dụng ở lần sau | Improvement test |
| R28 | Vòng 0 và 1 trên cùng test giữ nguyên; nêu thay đổi cần người duyệt | C.5 | Hai run và change/approval record | Improvement report |
| R29 | Web có chat, Call Brief lúc quay lại, memory timeline | C.6 | Quan sát UI và state thật | UI acceptance |
| R30 | Demo hai cuộc: tư vấn/hỏi người nhà → nhận diện/brief/tiếp nối/chốt; chạy eval trực tiếp | C.6 | Demo trực tiếp và video | Demo runbook |
| R31 | Không fine-tune; dùng model sẵn; ASR local, LLM có thể API | C.5; D | Model card/config và quy trình cải tiến | Constraints |
| R32 | Không dùng audio khách thật chưa ẩn danh và đồng ý | C.1; D | Provenance/consent, kiểm tra PII | Dataset/security |
| R33 | Tiếng Việt tự nhiên, không giả làm người thật nếu được hỏi | D | Transcript tiếng Việt và test AI identity | Conduct test |
| R34 | Mã nguồn chạy theo README, có script khởi tạo dữ liệu | D; F | Clean setup và seed từ README | Operations |
| R35 | Nộp dataset/mô tả, tài liệu kiến trúc, báo cáo và ≥10 lỗi, video 5–8 phút, website, ≤15 slide | F | Checklist artifact có vị trí và trạng thái | Delivery |
| R36 | Giải thích mở rộng khách/kênh/ngành, chi phí/cuộc và tác động kinh doanh | G | Ước tính có giả định, không trình bày như conversion thật | Cost/scaling |

R25 là **ngưỡng kỳ vọng nêu trong đề**, không tự diễn giải thành bảo đảm điểm/điều kiện loại. R36 đến từ tiêu chí chấm, dù chi phí cũng xuất hiện trong bảng metric M2. Không có ngưỡng CCR/WER/CER tối thiểu trong đề.

## M2 và bonus — chưa đưa vào đường găng M1

| ID | Nhóm yêu cầu | Nguồn |
|---|---|---|
| M201 | ≥250 transcript; ≥100 audio/≥3h; ≥60 khách đa phiên có khách ≥3 phiên; ≥30 đa kênh; 3 ngành/3 miền; ≥20% nhiễu; ≥100 SKU; thêm persona hỏi không mua và hết kiên nhẫn | C.1 |
| M202 | Diarization, sửa ASR theo từ điển, nhiễu/streaming; objection/sentiment/cam kết; tokenization/xóa dữ liệu | C.1 |
| M203 | Semantic KB/RAG; TTL, provenance, chống poisoning; freshness KM/tồn kho, số lạ | C.1–2 |
| M204 | pricing.get_quote, order.status/update, schedule.callback; barge-in và nén ngữ cảnh | C.2 |
| M205 | Voice gần real-time TTFA p95 ≤2,5s, Brief ≤3s, ≥2 phiên đồng thời | C.2 |
| M206 | MCP order/knowledge, phân quyền tool; hoặc policy/QA agent | C.3 |
| M207 | ≥40 test + simulator; Calls-to-Close, Tool-Call Accuracy, Recall@k, p50/p95, chi phí; judge rubric và người ≥20 mẫu | C.4 |
| M208 | ≥2 cơ chế cải tiến, ≥3 vòng, phân tích tác hại và rollback | C.5 |
| M209 | Copilot/cảnh báo/dashboard; demo cuộc 3 đổi size/vận đơn | C.6 |
| B01 | Voice/barge-in; voiceprint/shared phone; toàn bộ local; tối ưu prompt/ablation; playbook; cảnh báo/drift/dự đoán callback; MCP dịch vụ thật | G, tối đa +5% sau M1 |

## Câu hỏi mở và quy tắc diễn giải

1. Đề không cung cấp schema production, protocol endpoint, ngân sách token, TTL hoặc công thức xử lý mẫu số bằng 0: các tài liệu thiết kế phải ghi rõ lựa chọn đề xuất.
2. M1 nhận diện qua SĐT là yêu cầu trực tiếp; identity nhiều kênh xuất hiện ở bối cảnh và dataset. Thiết kế nên hợp nhất theo customer ID, không tự khẳng định OAuth/nền tảng thật là bắt buộc.
3. Ví dụ A.3/B đặt đúng giá đã cam kết khi thành công; khi giá/KM thay đổi, cần assertion tách lịch sử với báo giá hiện tại. Không biến ví dụ thành quyền áp KM hết hạn.
4. Không có yêu cầu bắt buộc dùng `reference_eval.py`, `run_eval.py`, schema BTC, lịch nghỉ, COD limit, `call_date` cố định hay 0 mọi guardrail violation trong đề Markdown. Chúng có thể là contract bổ sung của repo, không phải nội dung của đề gốc.
5. Một tập 25 scenario gồm ≥20 đa phiên và ≥5 ca khó tách riêng là cách thiết kế bảo thủ để chứng minh R21; không khẳng định đề cấm ca khó cũng là đa phiên.


## Kết quả đối chiếu Markdown chính thức (2026-11-08)

Các quota dataset, ba tầng memory, continuity, tool, MCP/A2A, ngưỡng latency/metric, feedback vòng 0/1 và artifact nộp giữ nguyên nội dung đã đặc tả. Tham chiếu số trang PDF được thay bằng mục trong Markdown. Trọng số G được đưa vào [bảng theo dõi tiến độ](../btc-progress.md): 12/22/15/15/13/13/5/5%, tổng 100%; bonus tối đa +5% chỉ sau M1.

| Mã | Điểm trong nguồn chính thức | Cách xử lý trong docs và nghiệm thu |
|---|---|---|
| S01 | C.1: tiêu đề dataset là `a1` và `a2`, không ghi M1/M2 | Diễn giải theo thứ tự hai mức ở đầu C và đối chiếu bảng PDF cùng tên: cột trái M1, phải M2. Ghi rõ diễn giải, không sửa nguồn |
| S02 | C.1/Pipeline/Voice: đoạn “chuẩn hóa số bắt buộc” nằm lẫn trong ô M2 cùng câu xử lý nhiễu/streaming | Nội dung chuẩn hóa tồn tại, nhưng vị trí phân cấp trong Markdown bị mơ hồ. PDF trước đó đặt ở M1; chưa dùng nó ghi đè nguồn chính thức. R08 theo dõi riêng việc xác nhận phân cấp. A.5 vẫn yêu cầu công bố chuẩn hóa và exact match tiền/SĐT khi đánh giá M1. Thiết kế giữ hỗ trợ chuẩn hóa để đáp ứng bài toán, nhưng không coi phân cấp ITN đã được BTC xác nhận |
| S03 | Phụ lục B có comment `//` trong code fence `json` | Đây là mẫu định dạng gợi ý, không phải JSON chạy nguyên văn; fixture thực phải parse được, không sao chép comment vào JSON chuẩn |
| S04 | A.1/A.2 có lỗi Markdown `must*not_ask`, `must*carry_over`; B viết `must_not_ask`, `must_carry_over` rõ trong field | Dùng identifier ở ví dụ B; không thay công thức RQR/CCR và không sửa file nguồn |

R08 là dependency thiết kế/kiểm chứng được theo dõi, không là kết luận rằng mọi yêu cầu ITN đã được nguồn chính thức phân cấp M1 rõ ràng. Không có thay đổi code hoặc dữ liệu BTC trong lần đối chiếu này.
