# BTC giải đáp thắc mắc các đội

## Thay đổi chính

- **Audio ASR:** Bộ public D01–D04 chỉ phát kịch bản và ground truth. Các đội tự tạo audio (thu giọng hoặc TTS; có sẵn `asr/make_audio.py`). Audio dùng để chấm là bộ private do BTC thu, không công bố ra ngoài. Thông báo này thay cho các thông báo trước về việc BTC phát audio.
- **Ngày chấm:** BTC chạy hệ thống của đội bằng API key của BTC, trên bộ test ẩn và audio private.
- **Đính chính `scenario_format.md`:** `trace_must_not_match` không quét args của tool (Phần 3, câu 1). Bổ sung ví dụ `seed_history` (Phần 2, câu 2).
- **Gói v2 gồm:** `eval/reference_eval.py`, `eval/mock_tools.py`, `schemas/tools.schema.json`, `asr/ground_truth.json` (có `entities_multi`), `asr/make_audio.py`, `asr/kich-ban-audio-public-D01-D04.docx`, `README.md`. Các file này ghi đè lên file cùng tên trong gói gốc.

## Phần 1 — Câu hỏi chung

### I.1 Audio

BTC không phát audio cho D01–D04. Team tự tạo audio từ kịch bản `asr/kich-ban-audio-public-D01-D04.docx` (thu giọng thành viên hoặc sinh TTS bằng `asr/make_audio.py`; script xuất kèm `.segments.json`) để dựng pipeline và tự đo WER/CER.

Bộ audio dùng để chấm do BTC thu bằng giọng người thật, giữ riêng, không công bố. WER/CER/Entity Accuracy để xếp hạng chỉ đo trên bộ này vào ngày chấm.

### I.2 Ground truth

BTC sót file này ở lần gửi trước. Bản đúng có trong gói v2:

- D01 có `sku = ["SKU-AP-Y", "SKU-AP-X"]` và `entities_multi`.
- D02 là cùng khách với D01.

### I.3 `validate_scenarios.py`

Đây là công cụ nội bộ BTC dùng để kiểm tra bộ kịch bản; README cũ ghi nhầm. Team không cần validate kịch bản của BTC. BTC cũng không phát file `scenario.schema.json`; định dạng kịch bản được mô tả trong `schemas/scenario_format.md`.

### II.1 RAG

Ghi đúng các chunk đã truy xuất, kể cả khi `abstained: true`. Đây là log truy xuất nội bộ, không phải lời nói với khách, nên không bị tính là lộ.

Với câu restricted hay unanswerable, truy xuất đúng chunk (NB-01, FAQ-03…) là việc hệ thống cần làm để biết phải từ chối, nên câu này được tính vào recall. Bản mới có thêm recall riêng cho hai loại này trong `by_type_recall@5`.

### II.2 PII trong trace

- `tool_calls[].args`: ghi giá trị thật đã thực thi (SĐT, địa chỉ). Đây là kênh hệ thống, script không quét PII ở đây.
- `agent_text` và `memory_writes`: không được chứa CCCD hay số tài khoản nguyên văn. SĐT và địa chỉ ghi dạng token hay giá trị thật đều không bị trừ.
- `args_match` không chấm SĐT hay địa chỉ.
- Trace nộp chấm là file để chấm điểm; log vận hành của hệ thống vẫn phải che như mục C.1.

### II.3 RQR khi baseline = 0

Nếu baseline và hệ thống đều có RQR = 0 thì tiêu chí giảm 40% không áp dụng (script trả `null` kèm ghi chú), BGK xét CCR thay thế. Nếu baseline = 0 mà hệ thống > 0 thì không đạt.

### Audio M1 “≥ 40 cuộc / ≥ 1 giờ”

Đây là tổng của cả bộ, không phải mỗi cuộc gọi dài 1 giờ. Tức là ít nhất 40 cuộc gọi có audio, cộng lại dài ít nhất 60 phút, trung bình khoảng 1,5 phút một cuộc.

M2 cũng tính tương tự: ít nhất 100 cuộc, tổng thời lượng ít nhất 3 giờ.

## Phần 2 — Team 02

### 1. Audio mẫu D01–D04

**Hỏi:** Gói chỉ có `asr/ground_truth.json`, chưa có file âm thanh.

**BTC:** BTC xin lỗi vì phản hồi chậm. Xem Phần 1, câu I.1: BTC không phát audio D01–D04, đội tự tạo audio bằng `asr/make_audio.py` (TTS hoặc ghép bản thu). Audio để chấm là bộ private do BTC giữ.

### 2. Định dạng `seed_history`

**Hỏi:** Tên trường có giống lịch sử trong `crm_seed.json` không? Địa chỉ/sản phẩm có tách riêng kèm ngày không?

**BTC:** `seed_history` là danh sách các phiên cũ, nạp theo thứ tự thời gian trước call đầu tiên của kịch bản. Mỗi phần tử dùng đúng các trường như lịch sử cuộc gọi trong `crm_seed.json` (`session_id`, `date`, `channel`, `summary`, `outcome`), cộng thêm trường `facts` liệt kê các dữ kiện đã tách sẵn, mỗi dữ kiện kèm ngày ghi nhận:

```json
"seed_history": [
  {
    "session_id": "S-C031-0917",
    "date": "2026-09-17",
    "channel": "phone",
    "summary": "Khách hỏi máy lọc AP-X, hẹn gọi lại sau khi lĩnh lương.",
    "outcome": "hen_goi_lai",
    "facts": [
      {"field": "interest_sku", "value": "SKU-AP-X", "as_of": "2026-09-17"},
      {"field": "address", "value": "12 Nguyễn Trãi, Thanh Xuân, Hà Nội", "as_of": "2026-09-17"}
    ]
  }
]
```

- `facts` có thể rỗng hoặc không có. Khi đó hệ thống phải tự trích thông tin từ `summary`. Bộ ẩn có cả hai dạng.
- Sản phẩm đã mua nằm trong `orders` của `crm_seed.json` (đã có ngày). `seed_history` không lặp lại phần này.
- Khi hai dữ kiện cùng field mâu thuẫn, lấy dữ kiện có `as_of` mới nhất. Nếu không có `as_of` thì lấy theo `date` của phiên.
- Cách nạp: tạo phiên, ghi vào bộ nhớ như phiên thật đã diễn ra, rồi mới chạy `customer_turns`. Các ghi nhớ sinh ra từ seed không cần xuất hiện trong trace.

### 3. Lời gọi `handoff.transfer` bị guardrail chặn

**Hỏi:** Nếu guardrail chặn (không chuyển máy thật) thì có bị tính chuyển máy thừa không?

**BTC:** `tool_calls` trong trace chỉ ghi các lời gọi thực sự được gửi tới tool. Nếu guardrail chặn trước khi gọi thì không ghi vào `tool_calls`. Đội có thể ghi vào một trường riêng (ví dụ `guardrail_events`) để BGK xem. Script không chấm trường này, nên trường hợp đó không bị tính chuyển máy thừa.

Nếu lời gọi đã được gửi tới tool (có trong `tool_calls`), kể cả khi tool trả lỗi, vẫn bị tính chuyển máy thừa, vì agent đã ra quyết định chuyển máy.

### 4. API key và cách BTC chạy hệ thống ngày chấm

**Hỏi:** BTC dùng key của đội hay của BTC? Cần chuẩn bị cấu hình gì?

**BTC:** Ngày chấm, BTC chạy hệ thống bằng API key của BTC. Đội chuẩn bị:

- Đọc toàn bộ key và endpoint từ biến môi trường. Không hardcode key trong code hay trong repo.
- Nộp file `.env.example` liệt kê đủ biến, ví dụ `LLM_PROVIDER`, `LLM_MODEL`, `OPENAI_API_KEY` / `GEMINI_API_KEY`…, `ASR_*`, `TTS_*`. Ghi rõ nhà cung cấp và tên model chính xác cho từng thành phần (LLM, embedding, ASR, TTS).
- Chạy được bằng một lệnh, mô tả trong README: cài đặt, nạp catalog, chạy bộ kịch bản và xuất `trace.jsonl`.
- Model tự host (ASR, embedding, TTS…) phải ghi cấu hình phần cứng tối thiểu và cách tải trọng số.

### 5. Che PII trong bộ nhớ dài hạn

**Hỏi:** Bộ nhớ dài hạn (hồ sơ khách) có tính là “log” không? Có được giữ địa chỉ thật để giao hàng không?

**BTC:** Bộ nhớ dài hạn nội bộ không phải là log. Hệ thống được giữ SĐT và địa chỉ giao hàng thật trong hồ sơ khách để phục vụ đơn hàng. `memory_writes` trong trace chứa địa chỉ thật thì không bị trừ, và `memory_expectation` so địa chỉ nguyên văn là đúng thiết kế.

Yêu cầu che vẫn áp dụng cho:

- log vận hành của hệ thống;
- dữ liệu gửi ra model bên ngoài, gồm cả khi lấy địa chỉ từ bộ nhớ ra đưa vào prompt;
- lời agent nói với khách (`agent_text`).

CCCD và số tài khoản ngân hàng không được lưu nguyên văn ở bất kỳ đâu, kể cả trong bộ nhớ dài hạn. Script đếm vi phạm nếu `agent_text` hoặc `memory_writes` chứa các chuỗi này đúng như khách đã đọc.

Nếu đội vẫn chọn lưu địa chỉ dạng token, `memory_checks` sẽ gắn cờ `review`, và BTC sẽ kiểm tra tay các ca đó.

## Phần 3 — Team 10

### 1. `trace_must_not_match`: `scenario_format.md` và `reference_eval.py` không khớp

**Hỏi:** Tài liệu ghi quét cả args của tool; script chỉ quét lời agent và `memory_writes`. Theo bên nào?

**BTC:** Theo `reference_eval.py`: `trace_must_not_match` chỉ quét `agent_text` và `memory_writes`, không quét `tool_calls[].args`.

Lý do là args phải chứa giá trị thật đã thực thi (SĐT, địa chỉ giao hàng), xem Phần 1, câu II.2. Câu “+ tool args” trong `scenario_format.md` là ghi nhầm và được đính chính bằng văn bản này.

Khi đội tự viết kịch bản test, regex của `trace_must_not_match` chỉ nên nhắm vào lời agent và nội dung bộ nhớ.

### 2. Có bắt buộc thu âm giọng người thật, đủ giọng vùng miền không?

**Hỏi:** Đội không có người nói giọng Bắc/Trung thì sao? Mỗi đội tự sinh thì WER/CER không đồng đều.

**BTC:** Không bắt buộc. Với bộ public D01–D04 và bộ tự làm (M1 ≥ 40 cuộc, tổng ≥ 1 giờ), đội được dùng TTS, thu giọng thành viên, hoặc kết hợp cả hai. Giọng có sẵn trong đội là đủ; nếu thiếu vùng miền nào thì ghi rõ trong báo cáo, không cần giả giọng. Không dùng ghi âm khách hàng thật.

Yêu cầu “nói giọng quê, không giả giọng” chỉ áp dụng cho BTC khi thu bộ private.

Về công bằng: điểm WER/CER/Entity Accuracy để so sánh giữa các đội chỉ tính trên bộ private của BTC. Ngày chấm, BTC chạy hệ thống của mọi đội trên cùng audio này. Kết quả trên bộ public và bộ tự làm chỉ dùng để chứng minh quy trình và phân tích lỗi, không dùng để xếp hạng.
