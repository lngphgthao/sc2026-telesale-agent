# Mẫu báo cáo đánh giá và bàn giao

**Chưa có số liệu — không dùng file này làm báo cáo đã chạy.** Dùng cho R23–R28/R35–R36; thay `chưa đo` bằng giá trị lấy từ artifact thực và dẫn đường dẫn run. Không sửa số bằng tay để khớp ngưỡng.

Theo dõi trạng thái và người phụ trách tại [bảng tiêu chí BTC](../btc-progress.md); nguồn yêu cầu là Markdown chính thức theo [quy ước nguồn](README.md).

## 1. Cấu hình và khả năng tái lập

| Mục | Nội dung cần điền |
|---|---|
| Run/code/config/dataset version | Chưa có |
| Model/provider/tham số/seed nếu hỗ trợ | Chưa có |
| CPU/GPU/RAM và môi trường | Chưa có |
| Full/baseline khác gì | Chỉ nạp memory phiên trước; cần kiểm chứng |
| Lệnh chạy và vị trí trace/report | Chưa có |
| Scenario/cuộc/lượt đã chạy, thiếu/lỗi | Chưa có |
| Cách sinh nhãn questions/claims/facts_used và audit | Chưa có |
| Cách chuẩn hóa ASR/entity, percentile/warm-up | Chưa có |

## 2. Bảng A.6 bắt buộc

| Chỉ số | Baseline không memory | Hệ thống | Chênh lệch |
|---|---|---|---|
| Repeat-Question Rate | Chưa đo | Chưa đo | Giảm tương đối chưa tính |
| Context Carryover Rate | Chưa đo | Chưa đo | Chưa tính |
| Task Success Rate | Chưa đo | Chưa đo | Chưa tính |
| Hallucination Rate giá & KM | Chưa đo | Chưa đo | Chưa tính |
| Lượt thoại trung bình/kịch bản | Chưa đo | Chưa đo | Chưa tính |

Kèm tử số/mẫu số và coverage. Đối chiếu kỳ vọng: RQR giảm ≥40% tương đối, TSR ≥70%, HR giá/KM ≤5%. Baseline RQR=0 → không xác định mức giảm, phải giải thích.

## 3. ASR và latency

| Nhóm | Mẫu | Kết quả |
|---|---|---|
| WER, CER | ≥20 file, engine local thực dùng | Chưa đo |
| Entity Accuracy tiền/SĐT | Số thực thể reference mỗi loại | Chưa đo |
| Call Brief | Từ nhận diện tới sẵn sàng | Chưa đo; M1 ≤5s |
| TTFT p95 | Mốc/cỡ mẫu/công thức công bố | Chưa đo; M1 ≤3s |
| Total p95 | Cùng protocol | Chưa đo; M1 ≤8s |
| ASR offline time | Duration audio, thời gian xử lý riêng | Chưa đo |

Không gộp một engine ASR dùng cho benchmark với engine khác đang phục vụ API. Không có ngưỡng WER/CER bắt buộc để tự điền “pass”.

## 4. Cải tiến vòng 0 → vòng 1

Ghi hai nguồn feedback đã thu, cơ chế đã hiện thực, change record/người duyệt, nội dung trước/sau, regression mới và phiên bản KB/prompt. Giữ golden test/model/tham số như nhau. Báo cả ca cải thiện và ca bị ảnh hưởng.

| Chỉ số | Vòng 0 | Vòng 1 | Chênh lệch/giải thích |
|---|---|---|---|
| RQR/CCR | Chưa đo | Chưa đo | Chưa có |
| TSR/HR giá & KM | Chưa đo | Chưa đo | Chưa có |
| Latency/coverage | Chưa đo | Chưa đo | Chưa có |

## 5. Phân tích ít nhất 10 lỗi thực tế

| # | Scenario/turn và artifact | Expected → actual | Nguyên nhân | Ảnh hưởng/cách sửa/kiểm chứng |
|---|---|---|---|---|
| 1 | Chưa thu | — | — | — |
| 2 | Chưa thu | — | — | — |
| 3 | Chưa thu | — | — | — |
| 4 | Chưa thu | — | — | — |
| 5 | Chưa thu | — | — | — |
| 6 | Chưa thu | — | — | — |
| 7 | Chưa thu | — | — | — |
| 8 | Chưa thu | — | — | — |
| 9 | Chưa thu | — | — | — |
| 10 | Chưa thu | — | — | — |

Không thay “lỗi thực tế” bằng mười rủi ro giả định. Tách lỗi agent, dữ liệu, extractor và hạ tầng.

## 6. Dataset, chi phí, hạn chế và tài liệu nộp

Đính kèm manifest phân bố R01–R06, provenance/consent, audio duration và normalization. Điền chi phí/cuộc theo token/compute/storage và ngày đơn giá; tác động kinh doanh là ước tính có giả định. Dẫn website/video 5–8 phút/slide ≤15 trang và lệnh setup. Liệt kê yêu cầu chưa đạt, metric chưa đủ bằng chứng, phụ thuộc dịch vụ và phần M2 chưa làm.
