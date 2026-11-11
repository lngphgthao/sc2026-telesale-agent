# Hồ sơ dự án từ đề bài SUDO CODE 2026

Ngày lập: 2026-11-08. Phạm vi: phân tích và tài liệu; không thay đổi implementation.

## Nguồn và cách đọc

Nguồn yêu cầu chính thức là [SUDO CODE 2026 - Đề Bài Dự Án Cuối Kì.md](../../SUDO%20CODE%202026%20-%20Đề%20Bài%20Dự%20Án%20Cuối%20Kì.md), theo xác nhận của người dùng ngày 2026-11-08. File hiện tại đã thay bản trích xuất PDF dùng ở lần viết đầu; không còn mô tả nó là bản trích xuất hoặc dùng số trang PDF làm tham chiếu chuẩn. PDF cùng tên chỉ là bản đối chiếu bố cục phụ, không tự động ghi đè Markdown chính thức.

SHA-256 bản Markdown được rà soát: `7856db4f14101afa65412a6582e1383ed4d18d384913b62970cf070f59501922`. Nguồn được giữ nguyên. Tham chiếu theo mục C.1–C.6, D–G và phụ lục; các lỗi bố cục/cú pháp nguồn cùng cách xử lý được ghi trong [requirements.md](requirements.md).

Không dùng `AGENTS.md` cũ, tài liệu mentor, điều chỉnh đề, schema BTC hay implementation để suy ra yêu cầu trong `docs/spec/`. Nếu cần chấm theo các tài liệu bổ sung đó, lập một baseline yêu cầu riêng và ghi rõ khác biệt; không âm thầm nhập vào baseline này.

Ba loại phát biểu:

- **Yêu cầu đề**: có tham chiếu mục trong Markdown chính thức trong [requirements.md](requirements.md).
- **Thiết kế đề xuất**: cách hiện thực hợp lý từ yêu cầu; chưa phải lựa chọn được nhóm phê duyệt, chưa phải hiện trạng repo.
- **Bằng chứng hiện trạng**: nằm trong [đối chiếu repo](../repo-assessment.md) và [bảng tiến độ BTC](../btc-progress.md); có code không đồng nghĩa đã đạt chất lượng hay latency.

## Danh mục tài liệu và artifact

| Tài liệu | Nội dung và người dùng |
|---|---|
| [Yêu cầu](requirements.md) | Phạm vi, M1/M2/bonus, tiêu chí nghiệm thu và truy vết cho cả nhóm |
| [System design](system-design.md) | Context, component, deployment, luồng harness và lỗi cho người triển khai |
| [Bộ nhớ và dữ liệu](memory-and-data-design.md) | Mô hình logic, lifecycle, đổi ý, Call Brief và cắt ngữ cảnh |
| [Contract và tích hợp](interfaces-and-tools.md) | Tool, giao diện logic, MCP/A2A, lỗi và state bàn giao |
| [An toàn và riêng tư](security-and-privacy.md) | Trust boundary, PII, guardrail, fallback và ma trận rủi ro |
| [Dataset card](dataset-card.md) | Quy mô, phân bố, nguồn gốc, quy trình sinh/review và manifest mẫu |
| [Kiểm thử và đánh giá](verification-and-evaluation.md) | Test catalog, công thức, baseline, latency, báo cáo A.6 |
| [Feedback và cải tiến](feedback-and-improvement.md) | Hai nguồn feedback, một loop M1, duyệt và so sánh vòng 0/1 |
| [Quyết định thiết kế](design-decisions.md) | Các ADR đề xuất và lý do, không áp đặt stack |
| [Vận hành và bàn giao](delivery-and-operations.md) | Setup, runbook, kế hoạch, demo/video/slide và checklist nộp |
| [Mẫu báo cáo](report-template.md) | A.6, ASR, latency, 10 lỗi, chi phí và trước/sau; chưa có số liệu |
| [Theo dõi tiêu chí BTC](../btc-progress.md) | Bảng tiến độ theo 8 tiêu chí/trọng số, yêu cầu, bằng chứng và điều kiện hoàn tất |
| [Đối chiếu repo](../repo-assessment.md) | Hiện trạng đọc tĩnh, khoảng cách và ưu tiên xử lý |

Mọi artifact kết quả thực nghiệm, dataset hoàn chỉnh, video, website chạy và slide xuất bản phải được tạo từ lần chạy/thực hiện thật. Các mẫu dưới đây là cấu trúc bàn giao, không thay thế chúng. Không có metric thực nghiệm nào được tạo trong lần viết tài liệu này.

## Những điểm cần phân biệt với hướng dẫn cũ

- M1 dataset là **120** transcript, **40 cuộc audio và 1 giờ**, **30 khách đa phiên**, **10 khách đa kênh**, **3 persona**, **30 SKU**; không phải 150 cuộc/12 persona.
- Nhóm chỉ số thứ năm là **WER/CER kèm Entity Accuracy**; A.6 còn có số lượt trung bình/kịch bản.
- C.3 là yêu cầu M1: chọn MCP (≥2 server, có memory) hoặc A2A (ba vai trò phối hợp thực).
- M1 cần ít nhất hai nguồn feedback và ít nhất một cơ chế cải tiến; **hai vòng là vòng 0 và vòng 1**, không bắt buộc hai lần sửa liên tiếp.
- Xóa toàn bộ dữ liệu, TTL, RAG và nhiều tool nâng cao được xếp M2 trong đề này. Bảo vệ PII và giá có nguồn là M1.
- Đề không quy định ngày giả lập 2026-10-15, COD 10 triệu, schema trace cụ thể, evaluator BTC cụ thể, 100 lượt hay bỏ ba warm-up. Đó không phải yêu cầu của baseline chỉ dựa trên đề này.
