# Feedback và vòng cải tiến

Thiết kế đề xuất cho R26–R28, C.5. Không fine-tune. Đề yêu cầu M1 thu ≥2 nguồn feedback, hiện thực ≥1 cơ chế, so sánh **vòng 0 và vòng 1** trên cùng test giữ nguyên.

Knowledge Gap Loop đã có cơ chế thu gap, duyệt/apply bằng CLI, index phần bổ sung,
sinh regression và so hai vòng. Xem [hướng dẫn triển khai và chạy](../knowledge-gap-loop.md).
Các kiểm thử cục bộ xác minh cơ chế; số liệu cải thiện M1 cần chạy agent thật,
duyệt gap có nguồn thật rồi đối chiếu hai vòng theo hướng dẫn.

## Lựa chọn tối thiểu

Chọn hai nguồn: **outcome cuộc gọi** và **kết quả evaluator**. Chọn **Knowledge Gap Loop** vì trực tiếp xử lý Case 4 và có regression rõ; không cần làm cả Exemplar Bank để đạt M1. Có thể dùng lượt khách nhắc lại hoặc thumbs khi nhóm chọn, nhưng guardrail retry trong một lượt không tự là feedback loop theo thời gian.

```mermaid
flowchart LR
    R[Vòng 0 + outcome + điểm eval] --> G[Nhóm lỗi / knowledge gaps]
    G --> P[Đề xuất bổ sung tài liệu]
    P --> H[Người duyệt kiểm tra nguồn]
    H --> K[KB hoặc playbook phiên bản mới]
    H --> T[Tự thêm regression từ gap]
    K --> R1[Vòng 1 cùng golden test]
    R1 --> C[So sánh trước/sau và tác hại]
```

## Lifecycle và artifact

| Bước | Dữ liệu/đầu ra | Điều kiện hoàn tất |
|---|---|---|
| Ghi gap | Câu hỏi đã mask, session/turn ref, tool/source đã thử, lý do chưa trả lời | Được lưu tự động từ execution thật |
| Triaging | Loại lỗi, độ lặp, ảnh hưởng và nguồn feedback | Không chỉ ghi log rồi bỏ |
| Đề xuất | Nội dung bổ sung + nguồn kiểm chứng + phạm vi | Không bịa policy để tăng TSR |
| Duyệt | Người duyệt, thời điểm, quyết định, version | Chỉ version duyệt mới được dùng |
| Regression | Ca tái hiện gap, expected behavior và assertion | Tự thêm test sau xử lý gap như C.5 |
| Áp dụng | KB/playbook/memory rule mới | Có đường sử dụng ở cuộc sau |
| Đo lại | Cặp full/baseline và so vòng 0/1 | Cùng golden test và model/tham số |

Golden test vòng 0/1 phải giữ nguyên; regression phát sinh được giữ **thành tập bổ sung riêng**, không đổi mẫu số của so sánh trước/sau. Báo kết quả cả golden set lẫn regression mới nếu cần. Feedback từ test có thể chỉ ra lỗi, nhưng không đưa đáp án `success_if` trực tiếp vào prompt.

Thay đổi giá/KM/chính sách, dữ kiện cá nhân, quyền tool, luật an toàn và exemplars có cam kết cần người có thẩm quyền duyệt trước áp dụng. Đề yêu cầu nhóm nêu rõ thay đổi cần duyệt; quy tắc chi tiết ở đây là đề xuất. Không tự gọi policy mới là đúng chỉ vì nó giúp chốt đơn.

## Hồ sơ change tối thiểu

Mỗi change record đề xuất có `change_ref`, nguồn feedback, phiên bản cũ/mới, vấn đề và nguồn sự thật, người duyệt, thời điểm, regression refs, run vòng 0/1, số liệu và hạn chế. Chưa có record thực tế thì chưa tuyên bố loop hoạt động.

Nếu chọn Exemplar Bank thay thế: lưu cuộc chốt thành công đã mask và được kiểm tra không cam kết sai, lấy few-shot theo tình huống tương tự; không lấy đúng bài golden test làm exemplar. Reflection/A-B, ≥2 cơ chế, ≥3 vòng, chống học sai và rollback tự động thuộc M2. Có thể giữ version cũ để khôi phục an toàn nhưng không cần xây platform A/B trước M1.
