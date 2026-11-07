# Việc còn lại cho pipeline dataset M1

- [x] Brief là nguồn duy nhất; CLI năm lệnh, phiếu Markdown và review theo hash.
- [x] Catalog B01–B07/H01–H24, field/nguồn/ví dụ/checklist/cách sửa.
- [x] Giữ hai version dataset cũ mỗi loại, không cộng vào corpus mới.
- [x] Cleanup đệ quy: bỏ code/migration/matrix cũ, report lặp và cache; 89 test pass, CLI và tài liệu đã kiểm tra.
- [ ] Người thật duyệt design/oracle, sau đó scenario/transcript theo hash.
- [ ] Sinh tiếp pilot khi quota Gemini khả dụng; không đổi model/provider tự động.
- [x] Thiết kế SC-102 hai call; ngày nhận có nguồn scenario_fixture; replay BTC mock resolve ID đơn và kết quả đổi.
- [ ] Người review duyệt SC-102, sinh lại text và duyệt từng artifact; runtime chờ môi trường biệt lập và runner lifecycle.
- [ ] Có môi trường riêng rồi chạy bốn case runtime; hiện blocked theo xác nhận người dùng.
- [ ] Chặng sau: đủ corpus C.1/audio/ASR, C.4 freeze, evaluator BTC và báo cáo M1.
