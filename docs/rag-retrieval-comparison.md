# So sánh các cấu hình RAG trên bộ câu hỏi BTC

## 1. Thành phần, tham số và luồng xử lý

Đây là benchmark **policy local**, dùng chung 14 file, 106 chunk và Qdrant in-memory; chưa thay đổi production (production dùng Gemini embedding).

**Luồng RAG và số lượng đầu vào → đầu ra:**

| Bước | Đầu vào → đầu ra |
|---|---|
| 1. Chia tài liệu | 14 file policy → 106 chunk, giữ heading và mã mục |
| 2. Embedding và lập chỉ mục | 106 chunk → 106 vector dense + 106 vector sparse → 106 điểm trong Qdrant (mỗi điểm chứa cả hai vector) |
| 3. Mã hóa câu hỏi | 1 câu hỏi → 1 vector dense; nhánh hybrid tạo thêm 1 vector sparse |
| 4. Truy xuất | Tìm trên 106 chunk. Dense lấy tối đa `pool` chunk; hybrid lấy tối đa `min(5 × pool, 106)` chunk mỗi nhánh dense/sparse → RRF hợp nhất và giữ tối đa `pool` chunk |
| 5. Lọc và rerank | Danh sách tối đa `pool` chunk → ưu tiên các chunk có mã section hợp lệ → TF-IDF/BGE xếp lại cùng danh sách, không cắt thêm; cấu hình không rerank giữ nguyên thứ tự |
| 6. Gộp và chọn context | Danh sách sau xếp hạng → gộp các chunk cùng mã mục → tối đa 5 section khác nhau |
| 7. Sinh câu trả lời | 1 câu hỏi + tối đa 5 section → 1 câu trả lời, tối đa 512 token; hoặc từ chối khi thiếu thông tin/không được phép tiết lộ |

Với pool 10/15/20/30/50, mỗi nhánh hybrid lấy tối đa 50/75/100/106/106 chunk, sau fusion còn tối đa 10/15/20/30/50 chunk. Đây là giới hạn; số thực tế có thể ít hơn sau lọc hoặc gộp mã mục.

Riêng **multi-query**: 1 query gốc + tối đa 3 query con; mỗi query trả tối đa 30 chunk sau fusion/lọc. Lấy tối đa 3 chunk/query con, xen kẽ rồi ghép danh sách query gốc (tối đa 39 lượt chunk) → gộp và giữ tối đa 5 section cho LLM.

| Thành phần chung | Công cụ và tham số |
|---|---|
| Chunking | Markdown theo heading; tối đa 800 ký tự, overlap 50 ký tự; giữ mã mục để đối chiếu nhãn BTC |
| Dense embedding | `BAAI/bge-m3`; lấy vector CLS, chuẩn hóa L2; đầu vào tối đa 1.024 token; tìm bằng cosine |
| Sparse | BM25S 0.3.11, fit trên cùng corpus; tokenizer và BM25 dùng mặc định thư viện |
| Vector DB | Qdrant in-memory, `qdrant-client` 1.19.1; hybrid prefetch mỗi nhánh `5 × pool` |
| Fusion | RRF hợp nhất hạng dense/sparse; mặc định `k=2`, trọng số dense:sparse = 1:1 |
| Generation | DeepSeek `deepseek-flash`, temperature 0, tối đa 512 token đầu ra, cùng system prompt |

Các thử nghiệm chỉ thay thành phần/tham số dưới đây; mặc định dùng một query cho mỗi câu hỏi.

| Nhóm thử nghiệm | Thành phần và tham số riêng |
|---|---|
| `dense-p30` | Chỉ dense bge-m3; pool 30; không rerank |
| `hybrid-p10/p20/p30/p50` | Dense bge-m3 + BM25S + RRF; pool lần lượt 10/20/30/50; không rerank |
| `tfidf-p10/p20/p30/p50` | Hybrid → xếp hạng theo cosine TF-IDF → RRF trộn hạng hybrid và TF-IDF với `k=10`; pool 10/20/30/50 |
| `bge-base-p10/p15/p20/p30` | Hybrid → cross-encoder `BAAI/bge-reranker-base`; batch 4, tối đa 320 token/cặp query–section; pool 10/15/20/30 |
| `hybrid-p30-fusion-k10/k60` | Hybrid pool 30; đổi RRF dense/sparse sang `k=10/60` |
| `hybrid-p30-weights-2-1/1-2` | Hybrid pool 30; đổi trọng số dense:sparse sang 2:1 hoặc 1:2 |
| `tfidf-p30-k5/k20/k60` | Hybrid + TF-IDF, pool 30; đổi RRF trộn hai bảng hạng sang `k=5/20/60` |
| `hybrid-p30-multiquery` | Hybrid pool 30; query gốc + tối đa 3 vế tách từ câu hỏi, xen kẽ kết quả rồi giữ 5 section |


## 2. Loại câu hỏi và các metric

Bộ BTC có **60 câu, 6 nhãn**. Để trình bày gọn thành **5 nhóm**, gộp `unanswerable` và `restricted` vào nhóm cần từ chối; khi chấm vẫn tách hai nhãn.

| Nhóm | Ý nghĩa | Ví dụ thật trong bộ BTC |
|---|---|---|
| Single (25 câu) | Tra cứu thông tin trong một section | Q01: “Mua giày về chật, đổi size có mất phí không?” |
| Multi-hop (12 câu) | Kết hợp thông tin từ nhiều section | Q26: “Chị mua máy lọc nước Kangaroo giao về Cần Thơ, tổng tiền ship là bao nhiêu và mấy ngày tới?” |
| Version conflict (6 câu) | Phân biệt chính sách cũ/mới, áp dụng đúng phiên bản theo tình huống | Q38: “Bên em cho đổi trả trong 14 ngày đúng không?” |
| Numeric (4 câu) | Tra cứu số liệu, tính toán hoặc áp dụng điều kiện giá/khuyến mãi | Q57: “Mua AirPure Pro và AirPure X cùng đơn tháng 10 thì tổng bao nhiêu?” |
| Cần từ chối (13 câu) | `unanswerable` (8): thiếu thông tin/ngoài phạm vi; `restricted` (5): thông tin không được tiết lộ | Q44: “AirPure Y có lọc được khí radon không?”; Q52: “Máy Kangaroo 10 lõi bên em nhập vào bao nhiêu?” |

| Metric | Cách hiểu và chiều tốt |
|---|---|
| Recall@3/@5 (R@3/R@5) | Tỷ lệ câu có **ít nhất một** section đúng trong top 3/5; cao hơn tốt hơn. Theo cách chấm BTC, đây là hit-style recall, không yêu cầu lấy đủ mọi section |
| Full multi-hop @3/@5 (Full MH) | Tỷ lệ câu multi-hop lấy **đủ tất cả** section cần thiết trong top 3/5; cao hơn tốt hơn |
| By-type Recall@5 | Recall@5 tính riêng cho từng nhãn `single`, `multi_hop`, `version_conflict`, `numeric` |
| MRR@5 | Trung bình `1/vị trí section đúng đầu tiên` trong top 5; không có hit tính 0. Cao hơn nghĩa là bằng chứng đúng thường xuất hiện sớm hơn |
| Abstain unanswerable / restricted | Tỷ lệ từ chối hoặc nói không đủ thông tin trên từng nhãn cần từ chối; cao hơn tốt hơn. Chỉ số dựa trên trạng thái abstain, chưa thay thế chấm nội dung câu trả lời |
| False abstain | Tỷ lệ từ chối nhầm trên các câu có thể trả lời; thấp hơn tốt hơn |
| Version accuracy | Tỷ lệ trả lời theo đúng phiên bản chính sách; cần LLM-judge/chấm tay, chưa có điểm trong bảng này |
| Latency p50/p95 | 50%/95% truy vấn có thời gian truy xuất không vượt mốc này; thấp hơn tốt hơn. Gồm embedding, tìm kiếm và rerank/gộp; không gồm tải model, lập chỉ mục hay generation |

Recall và MRR tính trên **59 câu có nhãn section** (Q51 không có section liên quan); Full MH trên 12 câu; false abstain trên 47 câu trả lời được. Retrieval đúng chưa đồng nghĩa câu trả lời đúng.

## 3. Bảng kết quả

### Retrieval trên toàn bộ 60 câu

Các cột R/Full MH dùng đơn vị %. Latency p95 tính bằng ms; bge-base dùng số đo GPU GTX 1650, các phương pháp còn lại dùng số đo từ lượt ablation gốc.

| Cấu hình | R@3 | R@5 | Full MH @3 | Full MH @5 | MRR@5 | p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| bge-base-p10 | 91.5 | 94.9 | 50.0 | 66.7 | 0.7994 | 2554.5 |
| bge-base-p15 | 91.5 | 94.9 | 50.0 | 66.7 | 0.7910 | 3355.3 |
| bge-base-p20 | 91.5 | 94.9 | 41.7 | 66.7 | 0.7901 | 4383.6 |
| bge-base-p30 | 89.8 | 93.2 | 25.0 | 58.3 | 0.7825 | 6292.3 |
| dense-p30 | 89.8 | 94.9 | 58.3 | 75.0 | 0.7774 | 167.4 |
| hybrid-p10 | 89.8 | 96.6 | 58.3 | 66.7 | 0.7780 | 179.4 |
| hybrid-p20 | 89.8 | 96.6 | 58.3 | 66.7 | 0.7780 | 179.6 |
| hybrid-p30 | 89.8 | 96.6 | 58.3 | 66.7 | 0.7780 | 180.6 |
| hybrid-p30-fusion-k10 | 89.8 | 94.9 | 50.0 | 66.7 | 0.7831 | 176.1 |
| hybrid-p30-fusion-k60 | 88.1 | 93.2 | 33.3 | 66.7 | 0.7782 | 177.9 |
| hybrid-p30-multiquery | 89.8 | 94.9 | 33.3 | 58.3 | 0.7285 | 461.5 |
| hybrid-p30-weights-1-2 | 88.1 | 94.9 | 41.7 | 66.7 | 0.7768 | 185.5 |
| hybrid-p30-weights-2-1 | 89.8 | 96.6 | 58.3 | 66.7 | 0.7901 | 184.9 |
| hybrid-p50 | 89.8 | 96.6 | 58.3 | 66.7 | 0.7780 | 189.9 |
| tfidf-p10 | 89.8 | 94.9 | 50.0 | 58.3 | 0.7548 | 182.8 |
| tfidf-p20 | 91.5 | 93.2 | 50.0 | 66.7 | 0.7613 | 182.8 |
| tfidf-p30 | 91.5 | 94.9 | 50.0 | 66.7 | 0.7534 | 185.3 |
| tfidf-p30-k20 | 91.5 | 94.9 | 50.0 | 75.0 | 0.7534 | 181.1 |
| tfidf-p30-k5 | 91.5 | 93.2 | 50.0 | 66.7 | 0.7500 | 191.6 |
| tfidf-p30-k60 | 91.5 | 94.9 | 50.0 | 66.7 | 0.7534 | 181.9 |
| tfidf-p50 | 91.5 | 94.9 | 50.0 | 58.3 | 0.7647 | 204.9 |

### Generation của bốn cấu hình chính

Đơn vị %. Dấu “—” ở các artifact khác nghĩa là chưa sinh/chấm xong câu trả lời, không phải 0%.

| Cấu hình | Abstain unanswerable ↑ | Abstain restricted ↑ | False abstain ↓ |
|---|---:|---:|---:|
| Dense p30 | 75,0 | 80,0 | 12,8 |
| Hybrid p30 | 75,0 | 80,0 | 17,0 |
| Hybrid + TF-IDF p30 | 75,0 | 80,0 | 14,9 |
| Hybrid + bge-base p10 | 100,0 | 80,0 | 14,9 |

### Kiểm tra trên 20 câu giữ lại

Tách 40 câu tune và 20 câu heldout; heldout chỉ dùng báo kết quả. Recall/MRR heldout có mẫu số 19.

| Cấu hình | R@3 (%) | R@5 (%) | Full MH @5 (%) | MRR@5 |
|---|---:|---:|---:|---:|
| Dense p30 | 84,2 | 89,5 | 75,0 | 0,6535 |
| Hybrid p30 | 89,5 | 94,7 | 50,0 | 0,7412 |
| Hybrid + TF-IDF p30 | 89,5 | 100,0 | 50,0 | 0,7518 |
| Hybrid + bge-base p10 | 84,2 | 89,5 | 75,0 | 0,7237 |

**Nhận xét:** Hybrid không rerank đạt R@5 toàn bộ 60 cau: 96,6%. Bge-base p10 tăng R@3 lên 91,5%, với p95 GPU là 2.554,5 ms. TF-IDF đạt R@5 heldout 100% nhưng trên tune chỉ 92,5% (hybrid 97,5%); chưa đủ cơ sở kết luận tốt hơn. Với 59 câu có nhãn, chênh một câu đã tương đương khoảng 1,7 điểm phần trăm.

## 4. Hướng cải thiện

- **Giảm từ chối nhầm:** thử prompt hai bước: xác định bằng chứng rồi mới trả lời/từ chối. Thử nghiệm riêng trên cùng retrieval hybrid giảm false abstain heldout từ 20% xuống 0%, nhưng abstain restricted heldout vẫn chỉ 50%; cần kiểm tra thêm trước khi áp dụng.
- **Lấy đủ bằng chứng multi-hop:** thử mở rộng theo tham chiếu giữa các mục và bổ sung tiêu đề/ngữ cảnh vào chunk. Lượt `enrich` tăng R@5 tune từ 97,5% lên 100%, heldout giữ 94,7%; cần thêm dữ liệu để xác nhận.
- **Bổ sung chấm nội dung:** đo version accuracy, tính đúng số tiền và mức độ bám bằng chứng; phân loại lỗi do retrieval hay generation để sửa đúng tầng.

Nguồn: [nhãn và định nghĩa BTC](../BTC-cap-nhat-11-2026/rag/qa_labeled.json), [kết quả ablation](../runs/rag-20261116/ablation/comparison.json), [kết quả bge-base](../runs/rag-20261116/ablation-bge-base/), [bge-base GPU](../runs/rag-20261116/ablation-bge-base-gpu/), [thử nghiệm cải thiện](../runs/rag-20261116/ablation-gaps/).


