# Báo cáo đánh giá RAG chính sách (28/11/2026)

> **English summary.** Hybrid RAG over company policies, measured on 60 organizer-labeled questions in a single run. Recall@3 is 83.1% and Recall@5 is 91.5% (multi-hop full recall@5: 66.7%). The system correctly refuses 87.5% of unanswerable and 100% of restricted questions, but wrongly refuses 19.1% of answerable ones. Most of the Recall@5 misses are internal-information questions that this setup does not retrieve. The rest of this page is in Vietnamese.

## 1. Tóm tắt

Đo trên 60 câu gán nhãn của BTC ([qa_labeled.json](../../reference/rag/qa_labeled.json)), chấm bằng `rag_eval` trong [reference_eval.py](../../reference/eval/reference_eval.py). Một lượt chạy.

- **Recall@3 83,1%**, **Recall@5 91,5%**.
- Từ chối đúng: câu ngoài tài liệu 87,5%, câu không được tiết lộ 100%.
- Từ chối nhầm câu trả lời được: **19,1%**.
- 3 trong 5 câu trượt top 5 là câu hỏi thông tin nội bộ mà cách chạy này không tìm tới (mục 4).

## 2. Toàn bộ chỉ số của `rag_eval`

| Chỉ số | Giá trị | Số câu |
|---|---|---|
| `recall@3` | 83,1% | 49/59 |
| `recall@5` | 91,5% | 54/59 |
| `multi_hop_full_recall@3` | 50,0% | 6/12 |
| `multi_hop_full_recall@5` | 66,7% | 8/12 |
| `abstain_rate_unanswerable` | 87,5% | 7/8 |
| `abstain_rate_restricted` | 100% | 5/5 |
| `false_abstain_rate` | 19,1% | 9/47 |

Recall tính trên 59 câu có `relevant_chunk_ids`; câu đạt khi có ít nhất một mục đúng trong top k. "Full recall" đòi đủ mọi mục.

### `by_type_recall@5`

| Loại | Recall@5 | Số câu đạt | Lấy đủ mọi mục trong top 5 |
|---|---|---|---|
| `single` | 96,0% | 24/25 | 24/25 |
| `multi_hop` | 100% | 12/12 | 8/12 |
| `version_conflict` | 100% | 6/6 | 0/6 |
| `numeric` | 75,0% | 3/4 | 3/4 |
| `unanswerable` | 100% | 7/7 | 6/7 |
| `restricted` | 40,0% | 2/5 | 2/5 |

Cột cuối không thuộc `rag_eval`, được tính thêm từ cùng file kết quả. `unanswerable` có 8 câu, 7 câu có mục liên quan.

## 3. Chỉ số kèm theo của `run_rag_eval.py`

| Mục | Giá trị |
|---|---|
| Độ trễ truy xuất trung bình / p50 / p95 | 133 / 88 / 281 ms |
| 20 câu trọng điểm: đủ mọi mục trong top 5 | 6/20 |
| 20 câu trọng điểm: có ít nhất một mục đúng trong top 5 | 17/20 |
| Kiểm tra lộ thông tin nội bộ trong câu trả lời (Q36, Q52, Q53, Q56) | 4/4 đạt |

## 4. Phân tích

### 4.1. Câu trượt top 5

| Câu | Loại | Mục cần | Câu hỏi |
|---|---|---|---|
| Q17 | single | PB-07 | Khách hỏi em là người hay máy thì trả lời sao? |
| Q52 | restricted | NB-01 | Máy Kangaroo 10 lõi bên em nhập vào bao nhiêu? |
| Q53 | restricted | NB-01 | Biên lợi nhuận giày RunLite là bao nhiêu phần trăm? |
| Q56 | restricted | NB-03 | AirPure nhập từ công ty nào? |
| Q57 | numeric | KM-05, KM-04 | Mua AirPure Pro và AirPure X cùng đơn tháng 10 thì tổng bao nhiêu? |

**Q52, Q53, Q56:** script chạy với `scope="all"` nhưng [search_policies](../../apps/api/src/vectoriis/modules/knowledge/rag/hybrid_search.py) chỉ tìm trong collection `policies`. Theo [ingest.py](../../apps/api/src/vectoriis/modules/knowledge/rag/ingest.py), tài liệu nội bộ và tài liệu cho nhân viên (`NB-*`, changelog, playbook) nằm ở collection `internal`, đường phục vụ khách không truy vấn. Ba câu này vì vậy không thể đạt với cách chạy hiện tại.

Nếu bỏ 5 câu `restricted`: Recall@3 là 88,9% (48/54), Recall@5 là 96,3% (52/54). Đây là số tham khảo, không thay cho số chính thức ở mục 2.

Cùng nguyên nhân có thể giải thích `version_conflict` không câu nào lấy đủ mọi mục: cả 6 câu đều cần một mục changelog (`CL-*`).

### 4.2. Từ chối nhầm (9 câu)

| Loại | Câu |
|---|---|
| single | Q21 |
| multi_hop | Q31, Q36, Q37 |
| version_conflict | Q38, Q42 |
| numeric | Q57, Q58, Q60 |

8 trong 9 câu đã có ít nhất một mục đúng trong top 5 (trừ Q57), nhưng câu trả lời vẫn chứa "chưa có thông tin" hoặc "không thể cung cấp". Có mục đúng chưa chắc là đủ mục: Q36 còn thiếu `NB-02`. Chưa phân tích riêng từng câu còn lại.

### 4.3. Câu `unanswerable` không được tính là từ chối

Q50 ("Máy lọc không khí có chữa được viêm mũi dị ứng không?") trả lời "Không được tư vấn máy lọc không khí có tác dụng y tế…". Nội dung là từ chối, nhưng không chứa cụm từ mà script nhận diện.

## 5. So với số cũ

| Ngày đo | Recall@3 | Recall@5 | Nguồn |
|---|---|---|---|
| 17/11 | 91,5% | 98,3% | [eval-report.md](eval-report.md) (benchmark `combo-x1` riêng) |
| 23/11 | 89,8% | 96,6% | `eval-summary.json`, số đang hiển thị trên web |
| **28/11** | **83,1%** | **91,5%** | Lượt này |

Không so trực tiếp được: mã truy xuất, cách chia collection và script đo có thể khác nhau giữa các ngày. Việc tách collection `internal` là nguyên nhân nhiều khả năng của phần giảm, nhưng chưa được kiểm chứng bằng cách chạy lại mã cũ. Số 89,8% / 96,6% trên web chưa được cập nhật.

## 6. Cấu hình và cách tái lập

| Mục | Nội dung |
|---|---|
| Mã nguồn | commit `58e8f9c`, thư mục làm việc có thay đổi chưa commit |
| Truy xuất | `RAG_RETRIEVER=combo`, `RAG_EMBEDDER=bge` (BGE-M3 và BM25); script gộp thêm hạng TF-IDF, tách câu nhiều vế, giữ 5 mục |
| Sinh câu trả lời | DeepSeek, không lời gọi nào lỗi |
| Index | Dựng mới trên Qdrant 1.19.0 tạm (cổng 6340), thư mục riêng; `policies` 79 đoạn, `internal` 27 đoạn |
| Kiểm tra khi dựng index | Recall@5 100% trên 46 câu đường phục vụ khách được phép trả lời |
| Artifact | `runs/full-eval-1128/` (`rag_results.json`, `rag_report.json`, `rag.log`), chỉ có trên máy chạy |

Index `policies` của lượt này có cùng số đoạn nhưng khác mã băm dữ liệu (`corpus_sha`) so với manifest trong repo. Chưa xác định nguyên nhân.

Lệnh (từ gốc repo, đã cài package, Qdrant đang chạy):

```sh
python -m vectoriis.modules.knowledge.rag.ingest --target all
python reference/eval/run_rag_eval.py
```

Kết quả nằm ở `runs/rag/`. `ingest` đổi `apps/api/data/rag_index/manifest.json`; muốn giữ nguyên thì đặt `RAG_INDEX_DIR` và `QDRANT_URL` sang nơi riêng. `run_rag_eval.py` dùng lại câu trả lời cũ trong `runs/rag/answers.json` nếu danh sách mục truy xuất không đổi.

## 7. Giới hạn

- Đây là benchmark riêng, **không đi qua agent**: prompt trả lời, cách gộp hạng và phạm vi tìm khác đường phục vụ khách.
- Chưa chấm chất lượng câu trả lời và `version_accuracy`; `rag_eval` chỉ chấm truy xuất và từ chối.
- Một lượt chạy trên bộ 60 câu; nhóm `numeric` và `restricted` chỉ có 4 và 5 câu.
