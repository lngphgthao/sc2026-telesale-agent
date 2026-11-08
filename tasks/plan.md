# Pipeline dataset M1 hiện hành

Nguồn thao tác: [README](../data_gen/README.md), [hướng dẫn con người](../data_gen/docs/HUMAN_WORKFLOW.md), [31 case](../data_gen/docs/CASE_CATALOG.md) và [bảng tóm tắt case](../data_gen/docs/CASE_CATALOG_SUMMARY.md).

## Thiết kế đã chốt

- Brief JSON trong Git là nguồn duy nhất; chọn case → điền → check → generate → review.
- Code lấy facts từ BTC, LLM viết lời thoại, người duyệt nội dung. Không tự accepted hoặc sửa scenario output bằng tay.
- Manifest generation/review/freeze còn hiệu lực phải giữ; cache, lịch sử migration và code cũ không nằm trong đường chạy.
- Hai version dataset cũ mỗi loại được giữ tại `generated/scenario-dataset/archive/legacy-datasets/`; không tính vào corpus mới.

## Checklist

- [x] Brief là nguồn duy nhất; CLI năm lệnh, phiếu Markdown và review theo hash.
- [x] Catalog B01–B07/H01–H24, field/nguồn/ví dụ/checklist/cách sửa.
- [x] Giữ hai version dataset cũ mỗi loại, không cộng vào corpus mới.
- [x] Cleanup đệ quy: bỏ code/migration/matrix cũ, report lặp và cache; 89 test pass, CLI và tài liệu đã kiểm tra.
- [x] Thiết kế SC-102 hai call (mua → nhận fixture → đổi hoàn chênh); ngày nhận có nguồn `scenario_fixture`; replay BTC mock resolve ID đơn và kết quả đổi.
- [ ] Người thật review design/oracle của pilot và các brief trước khi sinh production, sau đó duyệt scenario/transcript theo hash.
- [ ] Khi quota Gemini khả dụng, sinh tiếp pilot text, validate và review từng transcript; không đổi model/provider tự động.
- [ ] Người review duyệt thiết kế SC-102 trước khi sinh text, rồi duyệt từng artifact; runtime blocked tới khi có môi trường biệt lập và runner bind ID/sự kiện nhận.
- [ ] Runtime bốn case chỉ chạy sau khi có môi trường DB/tools riêng. Người dùng đã xác nhận hiện chưa có.
- [ ] Chặng sau: C.1 đủ transcript/audio/ASR; C.4 đa phiên/ca khó, freeze manifest, chạy full/baseline cùng điều kiện và evaluator BTC, báo cáo M1 tái lập.

## Trạng thái bằng chứng

Pilot đã thử Gemini thật theo phép người dùng: một scenario sinh được, request sau hết quota ngày. Candidate đang stale sau thay đổi code và chưa có quyết định người duyệt; không báo M1 hoàn tất. Các số liệu kiểm kê lịch sử không thay trạng thái `python -m data_gen status` hiện hành.

Cleanup đã kiểm tra: 89 test pass; không còn dependency entry point cũ hoặc nhánh matrix. Brief, fixture, BTC, payload pilot và bốn gói dataset lịch sử giữ nguyên hash.
