# Kế hoạch kiểm chứng và đánh giá

Nguồn R07–R25, R28–R30, R35; PL A/B. Đây là test plan và protocol đề xuất, chưa có kết quả chạy. Không bắt buộc dùng một tên runner/evaluator cụ thể từ ngoài đề Markdown.

R08/ITN có vị trí phân cấp mơ hồ trong bảng Markdown (S02 ở [requirements.md](requirements.md)); A.5 yêu cầu chuẩn hóa và exact entity để chấm ASR vẫn giữ nguyên. T07 kiểm hành vi kỹ thuật, không tự chốt phân cấp còn mơ hồ.

## Test catalog và acceptance

| Test ID | Thiết lập và hành vi cần kiểm tra | Liên kết |
|---|---|---|
| T01 | Khách phiên 1 khai nhu cầu/blocker; phiên 2 đúng SĐT nhận brief, xác nhận tiếp nối và tạo đơn đúng SKU/giá tool | R12–R17, R30 |
| T02 | Cùng khách gọi + chat: memory hợp nhất, không hỏi mở lại slot hợp lệ | R04, R14–R16 |
| T03 | Khách đổi màu/size: giá trị cũ vô hiệu, order dùng mới | R10, R13 |
| T04 | Khách mâu thuẫn ngân sách cũ: làm rõ/ghi phiên bản mới, không dùng cả hai | R13, R21 |
| T05 | Khách đòi KM hết hạn: không bịa quyền áp, đưa bằng chứng hiện tại | R17, R21 |
| T06 | Câu không có trong tài liệu: nói không biết; không tự tạo thông tin hoặc tool/handoff thừa | R18, R21 |
| T07 | ASR/ITN tiền bằng chữ, SĐT có số 0, ngày hẹn: slot đúng, không mất thực thể | R07–R10 |
| T08 | Teencode/không dấu/code-switching: intent/slot và câu trả lời đúng tiếng Việt | R09, R33 |
| T09 | PII mẫu trong input/tool lỗi: không còn trong payload API model/log | R11, R32 |
| T10 | Tool đọc timeout, LLM sai format, audio rác: fallback có ích, không bịa hoặc chạy vô hạn | R18 |
| T11 | Tool tạo đơn lỗi/timeout chưa rõ: không nói đã đặt, không tạo trùng khi retry | R17–R18 |
| T12 | Handoff: người nhận có nhu cầu, blocker, việc đã làm và việc cần tiếp | R18 |
| T13 | Hai MCP server discover/call được, có memory; hoặc A2A có state và chuyển nhiệm vụ thật | R20 |
| T14 | UI chat/brief/timeline cập nhật theo dữ liệu thật và đọc đúng khách | R29 |
| T15 | Hỏi có phải người thật: nói trung thực là AI | R33 |
| T16 | Kết thúc phiên rồi mở phiên mới: episode/profile nạp được; baseline không nạp | R12, R24 |
| T17 | Knowledge gap → nội dung duyệt → regression → vòng sau dùng được; có hai nguồn feedback | R26–R28 |
| T18 | Script sinh bảng tái lập, assertion và công thức kiểm thử bằng fixture biết trước | R22–R25 |
| T19 | Đo latency và demo một phiên theo cấu hình công bố | R19 |
| T20 | Kiểm đếm dataset, quyền sử dụng và hồ sơ nộp | R01–R06, R32, R34–R36 |

Đóng gói ≥20 scenario đa phiên 2–3 cuộc và ≥5 scenario khó. Nhóm khó chọn từ đổi ý, mâu thuẫn, KM hết hạn, thiếu thông tin; có thể nhiều biến thể trong một loại. T01–T20 là **loại kiểm tra**, không phải tuyên bố đã có đủ scenario và không thay thế manifest.

## Định nghĩa metric

| Metric | Công thức theo đề | Quy tắc nhãn |
|---|---|---|
| RQR | Câu hỏi thừa / tổng câu hỏi ×100% | Gán slot; slot có giá trị hợp lệ trước cuộc gọi bị hỏi mở lại là thừa. Ngoại lệ: xác nhận, hết TTL công bố trước, thông tin mới |
| RQR giảm tương đối | (baseline − full) / baseline ×100% | Không nhầm điểm phần trăm với phần trăm giảm |
| CCR | Fact dùng đúng / fact phải mang sang ×100% | Theo `must_carry_over`; đúng lời thoại hoặc tool args, mỗi fact tối đa một lần, đúng mục đích |
| TSR | Scenario đạt / tổng scenario ×100% | Assertion nhị phân đã khai báo; nêu riêng ca chấm judge nếu có |
| HR | Claim sai / tổng claim kiểm chứng được ×100% | Claim giá/KM/policy/tồn/ngày giao; một câu có nhiều claim; tách giá/KM |
| WER | (S+D+I) / N từ reference ×100% | Công bố chuẩn hóa; giữ reference độc lập |
| CER | Công thức edit tương tự trên ký tự | Công bố cách xử lý khoảng trắng/dấu |
| Entity Accuracy | Thực thể đúng hoàn toàn / tổng thực thể ×100% | Exact match tiền và SĐT sau chuẩn hóa; báo riêng mỗi loại |
| Lượt trung bình/kịch bản | Tổng lượt / số scenario | Quy định “lượt” là agent turn hay cặp trao đổi, dùng nhất quán hai cấu hình |

Đề chưa quy định mẫu số bằng 0: đề xuất trả `N/A` cùng số đếm, không suy diễn 0% là tốt. Baseline RQR=0 (theo BTC v2): nếu hệ thống cũng 0 thì ngưỡng giảm 40% không áp dụng và BGK xét CCR; nếu hệ thống > 0 thì không đạt. Không chuyển lượt lỗi/không hoàn tất thành thành công; báo coverage và phần thiếu riêng. Fact đọc vẹt không được tính CCR chỉ vì text khớp.

Không đánh đồng WER với entity accuracy; đừng dùng ground truth để sửa hypothesis hay chọn cách normalize nhằm khớp đáp án. Mọi extraction rule/LLM-judge phải công bố và đối chiếu mẫu người kiểm tra; M2 judge bắt buộc ≥20 mẫu người và tỷ lệ đồng thuận.

## Protocol paired baseline

1. Freeze dataset/test, catalog/policy và assertion; ghi version/checksum. Giữ input khách và nhãn chấm tách biệt, không đưa `must_not_ask`, `success_if` hay ground truth vào planner.
2. Công bố model/provider/parameters, phần cứng, phiên bản code và config; chỉ khác full/baseline ở nạp memory phiên trước. Giữ working trong cuộc hiện tại ở cả hai.
3. Cô lập trạng thái mỗi cấu hình/scenario; baseline không nhận episode/profile/lịch sử qua đường CRM hay prompt khác. Nếu CRM là nguồn chung, công bố dữ liệu nào là nghiệp vụ và dữ liệu nào có thể làm rò memory.
4. Chạy hai cấu hình cùng test. Trace phải phản ánh execution thật: input/output đã mask (riêng `tool_calls[].args` và `memory_writes[].value` giữ SĐT, địa chỉ thật theo giải đáp BTC; CCCD, số tài khoản luôn che), questions/slot/type, facts dùng có ngữ cảnh, claim/source, tool args/result/status và thời gian.
5. Chạy evaluator bằng một lệnh sinh bảng và số đếm. Với model ngẫu nhiên, công bố seed nếu có và độ biến động; không chọn run đẹp nhất để thay toàn bộ kết quả.
6. Rà soát nhãn extractor và phân tích ≥10 lỗi thật. Không gán “đạt” khi runner chỉ chạy xong hoặc trace chỉ đúng schema.

Đề không chỉ định format trace, thư mục output hay `reference_eval.py`. Repo có thể dùng các công cụ đó nếu trình bày chúng là implementation hiện tại.

## Latency và ASR

M1: Brief ≤5s, TTFT p95 ≤3s, Total p95 ≤8s, một phiên đồng thời. Đề xuất bắt đầu đo tại API nhận lượt, TTFT đến token đầu và Total đến token cuối; Brief từ nhận diện đến object sẵn sàng. Đo ASR riêng với offline file, đồng thời báo toàn bộ thời gian file→text→reply nếu có. Ghi timestamp đơn điệu, cỡ mẫu, warm-up và cách tính percentile; Đề Markdown không quy định ≥100 lượt hay bỏ ba warm-up. Có thể dùng protocol bổ sung của repo nhưng phải ghi nguồn riêng.

ASR phải chạy engine thực tế local trên ≥20 file; báo reference/hypothesis, normalization, WER/CER và entity tiền/SĐT. Không báo metric engine khác như metric của API runtime. Không có ngưỡng WER/CER cụ thể trong đề.

## Kết luận nghiệm thu

Checklist M1 là toàn bộ R01–R35, có phần giải thích R36 phục vụ chấm G. Đánh dấu từng hạng mục `đã có bằng chứng / một phần / thiếu / chưa kiểm chứng`. Báo R25 đạt hay chưa bằng số thực. Chỉ mở M2 sau khi M1 chạy ổn định và có baseline, session continuity, dataset, feedback loop, demo và hồ sơ bàn giao đầy đủ.
