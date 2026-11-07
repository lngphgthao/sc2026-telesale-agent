# Pipeline dataset M1 hiện hành

Nguồn thao tác: [README](../data_gen/README.md), [hướng dẫn con người](../data_gen/docs/HUMAN_WORKFLOW.md), [31 case](../data_gen/docs/CASE_CATALOG.md).

## Thiết kế đã chốt

- Brief JSON trong Git là nguồn duy nhất; chọn case → điền → check → generate → review.
- Code lấy facts từ BTC, LLM viết lời thoại, người duyệt nội dung. Không tự accepted hoặc sửa scenario output bằng tay.
- Manifest generation/review/freeze còn hiệu lực phải giữ; cache, lịch sử migration và code cũ không nằm trong đường chạy.
- Hai version dataset cũ mỗi loại được giữ tại `generated/scenario-dataset/archive/legacy-datasets/`; không tính vào corpus mới.

## Việc cần hoàn tất

1. Người thật review design/oracle của pilot và các brief trước khi sinh production.
2. Khi quota Gemini khả dụng, sinh tiếp pilot text, validate và review từng transcript.
3. SC-102 đã có thiết kế hai call và replay mock biệt lập: mua → nhận fixture → đổi hoàn chênh. Cần người duyệt thiết kế trước khi sinh text; runtime vẫn blocked tới khi có môi trường biệt lập và runner bind ID/sự kiện nhận.
4. Runtime bốn case chỉ chạy sau khi có môi trường DB/tools riêng. Người dùng đã xác nhận hiện chưa có.
5. Chặng sau: C.1 đủ transcript/audio/ASR; C.4 đa phiên/ca khó, freeze manifest, chạy full/baseline cùng điều kiện và evaluator BTC, báo cáo M1 tái lập.

## Trạng thái bằng chứng

Pilot đã thử Gemini thật theo phép người dùng: một scenario sinh được, request sau hết quota ngày. Candidate đang stale sau thay đổi code và chưa có quyết định người duyệt; không báo M1 hoàn tất. Các số liệu kiểm kê lịch sử không thay trạng thái `python -m data_gen status` hiện hành.

Cleanup đã kiểm tra: 89 test pass; không còn dependency entry point cũ hoặc nhánh matrix. Brief, fixture, BTC, payload pilot và bốn gói dataset lịch sử giữ nguyên hash.
