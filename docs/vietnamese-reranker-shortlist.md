# Danh sách reranker open-source chạy local cho RAG tiếng Việt

Cập nhật: 23/11/2026. Mục đích: chọn reranker cho pipeline RAG (hybrid search + RRF → top-50 → rerank → top-5 → LLM), dùng cho môn học (nên model giấy phép non-commercial vẫn dùng được).

**Tiêu chí lọc:** chạy local được (≤ ~0.6B là lý tưởng), dùng cho tiếng Việt tổng quát (bỏ bản chuyên pháp luật/y tế/an ninh mạng/FAQ), tải được trọng số.

> **Lưu ý về số liệu:** mọi con số bên dưới đều do tác giả model tự công bố, trên các tập dữ liệu khác nhau và **không phải benchmark tiếng Việt độc lập**, nên không dùng để xếp hạng chéo. Hãy tự đo trên dữ liệu của bạn (mục 4).

---

## 1. Bảng tổng hợp: thứ tự nên thử

| # | Model (Hugging Face) | Cỡ | License | Loại | Tiếng Việt |
|---|---|---|---|---|---|
| 1 | `BAAI/bge-reranker-v2-m3` | 568M | Apache 2.0 | Cross-encoder | Đa ngôn ngữ, có trong benchmark tiếng Việt của PhoRanker |
| 2 | `AITeamVN/Vietnamese_Reranker` | 568M | Apache 2.0 (*) | Cross-encoder | Fine-tune từ #1 cho tiếng Việt |
| 3 | `Qwen/Qwen3-Reranker-0.6B` | 0.6B | Apache 2.0 | Generative (yes/no) | 100+ ngôn ngữ |
| 4 | `jinaai/jina-reranker-v3.5` | 0.6B | CC BY-NC 4.0 | Listwise | 93 ngôn ngữ |
| 5 | `Alibaba-NLP/gte-multilingual-reranker-base` | 305M | Apache 2.0 | Cross-encoder | Đa ngôn ngữ, nhẹ |
| 6 | `namdp-ptit/ViRanker` | ~568M | Apache 2.0 | Cross-encoder | Chuyên tiếng Việt |
| 7 | `jinaai/jina-reranker-v3` | 0.6B | CC BY-NC 4.0 (**) | Listwise | 93 ngôn ngữ |
| 8 | `itdainb/PhoRanker` | ~135M | Apache 2.0 | Cross-encoder (PhoBERT) | Chuyên tiếng Việt, **cần pyvi** |
| 9 | `jinaai/jina-reranker-v2-base-multilingual` | 278M | CC BY-NC 4.0 | Cross-encoder | 100+ ngôn ngữ |
| 10 | `nlpai-lab/LAMAR-600m` | 600M | Cần kiểm tra (***) | Cross-encoder | Chưa xác minh `vi` |
| 11 | `mixedbread-ai/mxbai-rerank-base-v2` | ~0.5B | Apache 2.0 | Generative | Chưa có số liệu tiếng Việt |
| Tham chiếu | `Qwen/Qwen3-Reranker-4B` | 4B | Apache 2.0 | Generative | Cần GPU ≥ ~12GB |

(\*) Tài liệu bạn tổng hợp ghi Apache 2.0; mình chưa tự xác minh trên trang model.
(\*\*) Jina v3 cùng họ với v3.5 và v2; kiểm tra lại trên trang model trước khi dùng.
(\*\*\*) Một nguồn ghi MIT, model card chưa nêu rõ trong kết quả mình đọc.

---

## 2. Thông tin chi tiết từng model

### 1. BAAI/bge-reranker-v2-m3 — baseline bắt buộc
- Cỡ 568M, Apache 2.0, nền XLM-RoBERTa, cross-encoder đa ngôn ngữ phổ biến nhất để tự host.
- Dùng làm "teacher" lọc hard negative trong nhiều bộ dữ liệu tiếng Việt (vd. HUIT-Embedding, 10/2026).
- Trong bảng của PhoRanker (tập tiếng Việt tác giả tự đo): NDCG@3 0.6087, ~3.5 docs/giây trên A100 fp16.
- Cách dùng: `CrossEncoder("BAAI/bge-reranker-v2-m3")`, không cần tách từ.

### 2. AITeamVN/Vietnamese_Reranker — ứng viên tiếng Việt mạnh nhất
- Fine-tune từ bge-reranker-v2-m3 trên ~1,1 triệu bộ ba (query, positive, negative) tiếng Việt.
- Độ dài tối đa 2304 token (256 cho query, 2048 cho passage).
- Tác giả báo cáo MRR@10 0.8672 trên Legal Zalo 2021 (dữ liệu pháp lý, không so trực tiếp với model khác).
- Cách dùng: `AutoModelForSequenceClassification` + `AutoTokenizer`, `MAX_LENGTH = 2304`.
- Có các bản GGUF do cộng đồng đóng gói lại (chỉ là bản lượng tử hóa, không phải model mới).

### 3. Qwen/Qwen3-Reranker-0.6B
- 0.6B, Apache 2.0, 100+ ngôn ngữ, context 32K.
- Điểm do Qwen công bố (so cùng bảng): MMTEB-R 66.36 (bge-reranker-v2-m3: 58.36), MLDR 67.28 (bge: 59.51).
- **Kiểu generative:** chấm điểm bằng xác suất "yes/no" theo prompt, nên phải dùng đúng prompt và cách tính score trong model card, không gọi `predict()` mặc định.
- Có bản 4B và 8B cùng họ (xem "Tham chiếu").

### 4. jinaai/jina-reranker-v3.5 (ra ngày 27/7/2026)
- 0.6B (597M), nền Qwen3-0.6B, 93 ngôn ngữ, context 131K.
- **Listwise:** đưa query và toàn bộ ứng viên vào cùng một context, nên số ứng viên mỗi lần bị giới hạn bởi độ dài context.
- Số tác giả công bố: BEIR 63.20, MIRACL 74.11 (v3: 62.10 / 72.20); nhanh hơn v3 tới 1.56 lần.
- License **CC BY-NC 4.0**: tải, nghiên cứu, học tập được; dùng thương mại phải liên hệ Jina.
- Drop-in thay cho v3, cách dùng tương tự v3.

### 5. Alibaba-NLP/gte-multilingual-reranker-base
- ~305M, Apache 2.0, đa ngôn ngữ, context 8192. Nhẹ khoảng một nửa bge-reranker-v2-m3.
- Là base của nhiều bản fine-tune. Nên so với #1 để xem mất bao nhiêu chất lượng khi giảm RAM.

### 6. namdp-ptit/ViRanker
- Cross-encoder chuyên tiếng Việt, backbone BGE-M3 (kiến trúc xlm-roberta trên Hugging Face), Apache 2.0.
- Có bài báo Springer (4/2026); tác giả báo cáo vượt các baseline đa ngôn ngữ và cạnh tranh sát PhoRanker trên MMARCO-VI.

### 7. jinaai/jina-reranker-v3
- 0.6B, nền Qwen3-0.6B, listwise, 93 ngôn ngữ, context 131K; BEIR 61.94 theo Jina.
- Cách dùng: `AutoModel.from_pretrained('jinaai/jina-reranker-v3', trust_remote_code=True)` rồi `model.rerank(query, documents)`.
- Là phiên bản trước của v3.5; chỉ nên thử nếu v3.5 gặp vấn đề tương thích.

### 8. itdainb/PhoRanker
- ~135M (file ~540MB), nền PhoBERT/RoBERTa, Apache 2.0. Nhẹ nhất danh sách, hợp CPU hoặc RAM hạn chế.
- **Bắt buộc tách từ bằng `pyvi`** (`ViTokenizer.tokenize`) cho cả query lẫn document trước khi chấm điểm.
- `max_length = 256`, chunk dài sẽ bị cắt.
- Tác giả tự đo: NDCG@3 0.6625 (bge-reranker-v2-m3: 0.6087), ~15 docs/giây trên A100 fp16.

### 9. jinaai/jina-reranker-v2-base-multilingual
- 278M, CC BY-NC 4.0, cross-encoder, 100+ ngôn ngữ.
- Cách dùng: `CrossEncoder("jinaai/jina-reranker-v2-base-multilingual", trust_remote_code=True)`.
- Lựa chọn Jina nhẹ nhất, dễ ghép vào pipeline cross-encoder sẵn có.

### 10. nlpai-lab/LAMAR-600m
- 600M, cross-encoder khởi tạo từ bge-m3-retromae, huấn luyện trên 51 ngôn ngữ; thiết kế để vừa đúng ngữ nghĩa vừa nhất quán ngôn ngữ giữa query và document.
- Model card công bố điểm rất cao, nhưng đó là số tác giả tự đo và bài báo "sắp ra". Chưa xác minh `vi` trong 51 ngôn ngữ và license.
- Cách dùng: `CrossEncoder("nlpai-lab/LAMAR-600m")`.

### 11. mixedbread-ai/mxbai-rerank-base-v2
- ~0.5B, Apache 2.0, nền họ Qwen, công bố 100+ ngôn ngữ. Thế mạnh chủ yếu là tiếng Anh, Trung, code; tiếng Việt cần tự đo.
- Bản `mxbai-rerank-large-v2` (~1.5B) nặng hơn, chỉ thử khi còn tài nguyên.

### Tham chiếu: Qwen/Qwen3-Reranker-4B
- 4B, Apache 2.0, context 32K. Dùng làm "trần chất lượng" để biết các model nhỏ thua bao nhiêu; không phù hợp nếu RAM/VRAM hạn chế.

---

## 3. Ứng viên mới tìm thấy (chưa đưa vào danh sách chính)

| Model | Cỡ | Vì sao đáng chú ý | Vì sao chưa đưa vào |
|---|---|---|---|
| `Querit-Reranker-A0.4B` và `Querit-Reranker-4B` (bài báo arXiv 2606.19037, 6/2026) | 0.4B activated (MoE) / 4B | Bản 4B được bài báo ghi là điểm cao nhất trong các model công khai trên MTEB Multilingual v2 Reranking (71.08, tính đến 29/8/2026); bản A0.4B cạnh tranh tốt ở cỡ nhỏ | Model card bản 4B chỉ liệt kê 8 ngôn ngữ (Trung, Anh, Tây Ban Nha, Pháp, Đức, Nga, Hàn, Nhật), **không có tiếng Việt**; chưa rõ license |
| `nvidia/Nemotron-3.5-Rerank-8B-BF16` (10/2026) | 8.38B | Có `vi` trong danh sách ngôn ngữ; license OpenMDW 1.1, cho phép dùng thương mại | Quá nặng để chạy local, đa phương thức (text + ảnh trang) |

Mình **không tìm thấy** model open-source mới nào vừa nhỏ (≤ 0.6B), vừa có tiếng Việt được xác nhận, vừa rõ ràng tốt hơn danh sách ở mục 1. Một số model mới ra cũng bị loại vì không hỗ trợ tiếng Việt, ví dụ `hindsight-ai/hs-rerank-1` (114M, MIT, nhưng chỉ ghi 8 ngôn ngữ không có tiếng Việt).

---

## 4. Đề xuất cách thử

1. Giữ nguyên retriever (hybrid + RRF), lấy top 30-50 ứng viên.
2. Chạy lần lượt các model #1-#9 trên cùng bộ câu hỏi có đáp án đúng (tự soạn ~30-50 câu về sản phẩm).
3. Đo: Recall@5, MRR@10, nDCG@5, độ trễ (P50/P95), RAM/VRAM.
4. Xử lý riêng từng nhóm:
   - PhoRanker: tách từ bằng `pyvi` trước khi chấm điểm.
   - Qwen3-Reranker, mxbai v2: dùng đúng prompt và cách tính score trong model card.
   - Jina v3/v3.5: gọi qua `model.rerank(query, documents)`, kiểm tra giới hạn số ứng viên mỗi lần.
   - Jina v2: cần `trust_remote_code=True`.
5. Thử thêm: đưa top 5 vào cùng LLM (Gemini) và so sánh chất lượng câu trả lời cuối cùng, vì chỉ số truy xuất tốt chưa chắc cho câu trả lời tốt hơn.

---

## 5. Tóm tắt license

| License | Model | Ghi chú |
|---|---|---|
| Apache 2.0 | bge-reranker-v2-m3, Vietnamese_Reranker (*), ViRanker, PhoRanker, gte-multilingual-reranker-base, Qwen3-Reranker, mxbai-rerank-v2 | Dùng thương mại được |
| CC BY-NC 4.0 | jina-reranker-v2, v3, v3.5 | Tải, học tập, nghiên cứu được; **cấm thương mại** |
| Chưa rõ | LAMAR-600m | Kiểm tra trên trang model |

## 6. Đã loại, và lý do

- **Chuyên ngành:** các bản fine-tune cho pháp luật (VLSP Legal LoRA, vi-law-*, luatvn), FAQ da liễu, hành chính Điện Biên, an ninh mạng (`sec-rerank`), ViFactCheck, ViNum, ViWiki.
- **Quá nặng:** Qwen3-Reranker-8B, bge-reranker-v2-gemma, Nemotron 8B, họ Prism-Qwen3.5 (4B-9B), KaLM-Large.
- **Đa phương thức (text + ảnh):** Qwen3-VL-Reranker, Nemotron-VL; dữ liệu của bạn chỉ là text.
- **Chỉ là bản đóng gói lại:** các repo GGUF/quantized của model đã liệt kê.
- **Chưa xác minh được tiếng Việt:** Horizon-Labs multilingual-reranker, KaLM-Reranker, zerank-2, hs-rerank-1.
