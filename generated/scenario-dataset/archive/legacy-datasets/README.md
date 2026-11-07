# Dataset cũ được giữ để tham khảo

Chỉ giữ hai version khác nội dung mới nhất cho mỗi loại. Không tính archive vào coverage/accepted của pipeline hiện hành.

| Loại | Version (giờ Việt Nam) | Mẫu |
|---|---|---|
| scenarios | [20261103-234827](scenarios/20261103-234827/) | 99 |
| scenarios | [20261104-000658](scenarios/20261104-000658/) | 99 |
| transcripts | [20261103-200601](transcripts/20261103-200601/) | 26 |
| transcripts | [20261103-201549](transcripts/20261103-201549/) | 77 |

`RETENTION_MANIFEST.json` ghi hash cây file để kiểm tra nguyên vẹn. Raw, fact pack, brief, source scenario và provenance bên trong là thành phần của bản dataset giữ lại.

`source_scenarios/` trong gói transcript chỉ là dependency, không tính thêm version. Các snapshot code, source-fragments, cache và nhật ký migration ngoài các gói trên đã bỏ.

Không dùng các bản lịch sử như dataset đã được chấp nhận; chất lượng/review giữ nguyên trạng thái gốc.
