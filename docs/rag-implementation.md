# RAG — câu trả lời ngắn cho giám khảo

Tóm tắt theo code và artifact trong repository. “Chưa có số liệu” nghĩa là không thấy bằng chứng tương ứng trong codebase; không nên thay bằng mục tiêu của đề.

## 1. Lý do thiết kế

**Tại sao dùng RAG, không nhét toàn bộ KB vào prompt?** RAG truy xuất một phần liên quan từ catalog/policy, giúp prompt gọn và KB cập nhật độc lập. Chưa có đo đạc đối chứng riêng về token/latency tiết kiệm được.

**RAG làm gì, tool làm gì?** RAG tìm mô tả/ứng viên sản phẩm và section policy. Giá, khuyến mãi, variants, tồn kho được lấy/kiểm tra qua tool và Supabase.

**Tại sao không fine-tune?** Mục C.5 của đề cấm huấn luyện lại/fine-tune. Nhóm dùng retrieval và tool để cập nhật tri thức thường xuyên.

**RAG khác customer memory? Có dùng chung vector DB?** KB là tri thức chung trong collection `products`/`policies`; profile memory là dữ liệu riêng theo khách, PostgreSQL là nguồn cấu trúc và Qdrant có collection riêng `customer_profile_memories`. Có thể cùng dịch vụ Qdrant nhưng tách collection và quyền.

## 2. Dữ liệu và chunking

**KB gồm gì, từ đâu, bao nhiêu SKU/policy?** Catalog BTC có 40 sản phẩm; allowlist policy có 14 file. Benchmark local tạo 106 chunk; collection policy trên Qdrant Cloud kiểm tra ngày 16/11 cũng có 106 điểm, chưa xác nhận nội dung hai chỉ mục hoàn toàn giống nhau.

**Chunk kiểu gì, kích thước?** Product thành tài liệu theo SKU; policy chia theo heading rồi split tiếp. Mặc định 800 ký tự, overlap 50; giữ heading và mã mục.

**Metadata nào, để làm gì?** Có SKU/category, source, topic, visibility, active/version và chunk ID. Dùng filter kết quả theo danh mục, topic, file và quyền truy cập.

**Xử lý bảng thế nào?** Không thấy pipeline bảo toàn bảng chuyên biệt. Giá động lấy từ tool/Supabase; với bảng thông số cần kiểm tra cách biểu diễn nguồn trước khi khẳng định cấu trúc hàng-cột được giữ.

**Tài liệu cũ/version/TTL?** Policy có `visibility`/`is_active`; lookup chọn file theo ngày hoặc ngày đơn. Không thấy TTL; policy reindex thay toàn collection. Product upsert chưa tự dọn point cũ.

## 3. Embedding và truy hồi

**Embedding nào, đã so với model khác trên tiếng Việt chưa?** Production dùng Gemini `gemini-embedding-001`, 768 chiều mặc định, cùng BM25S. Benchmark mới dùng bge-m3 trên 60 câu policy BTC; xem [bảng so sánh](rag-retrieval-comparison.md). Chưa có benchmark tiếng Việt tổng quát hoặc multilingual-e5.

**Chuẩn hóa teencode/không dấu/code-switching?** Chưa thấy bước normalize query trước embedding; query được gửi trực tiếp cho Gemini và BM25S.

**Dense, sparse hay hybrid?** Hybrid dense Gemini + sparse BM25S, kết quả hợp nhất bằng Qdrant RRF.

**Có rerank? Top-k bao nhiêu?** Production không có reranker sau Qdrant RRF: catalog lấy top 30 rồi trả tối đa 5; policy top 6; supporting chunks top 8. Benchmark riêng có TF-IDF/BGE rerank và sweep pool 10/20/30/50, không thay đổi production.

**TF-IDF được dùng ở đâu?** Chỉ trong benchmark `BTC-cap-nhat-11-2026/eval/run_rag_eval.py` (`_tfidf_order`, `_rrf_order`): rerank ứng viên hybrid rồi trộn rank bằng RRF, `RRF_K=10`. Không thấy TF-IDF trong code retrieval production. Có unit test logic này ở `tests/test_run_rag_eval.py`.

**Có rewrite query theo hội thoại/profile không?** Chưa thấy query rewriting trong `HybridSearchEngine`; nó nhận query từ tool caller. Chưa xác nhận xử lý đại từ như “cái đó” thành SKU trước retrieval.

**Không có đoạn phù hợp thì sao, có threshold không?** Không thấy threshold relevance/score. Policy có fallback đọc section từ file; catalog có thể trả rỗng/error. Benchmark có đo abstain, nhưng không chứng minh có threshold ở production.

## 4. Harness và guardrail

**Ai quyết định gọi RAG?** Agent graph/planner và tool orchestration gọi `catalog.search`/`policy.lookup`; router từ khóa cũ không phải bằng chứng cho request path hiện tại.

**KB mâu thuẫn tool thì nguồn nào thắng?** Tool/dữ liệu nghiệp vụ thắng với giá, khuyến mãi và tồn kho. Policy lookup chọn file/version theo logic ngày trước khi dùng kết quả retrieval.

**Chống bịa và test câu ngoài KB?** Bộ BTC có câu `unanswerable` và đo abstain. Chưa chứng minh mọi truy vấn production có ngưỡng chặn hit yếu.

**Có citation cho khách không?** Tool giữ source/section/chunk để trace nội bộ; chưa thấy citation hiển thị cho khách.

**Prompt injection trong tài liệu?** Có allowlist và visibility gate; chưa thấy bộ phát hiện prompt injection chuyên dụng trên chunk được truy xuất.

**Che PII trước API ngoài?** Có privacy controls trong graph; cần xác nhận phạm vi redaction cho mọi query/context gửi Gemini embedding/LLM bằng test/trace cụ thể.

**Timeout thì fallback gì?** Catalog bắt lỗi retrieval và có thể dùng candidate tên từ Supabase; policy giữ section parse từ file khi Qdrant lỗi/không có hit. Câu trả lời cuối phụ thuộc agent.

## 5. Đánh giá

**Recall@k bao nhiêu, bộ nào?** Có run 60 câu trong `runs/rag/report.json`: Recall@3 **89.8%**, Recall@5 **96.6%**; multi-hop full recall@3 **41.7%**, @5 **58.3%**. Bộ BTC có 60 câu/6 loại; BTC cung cấp file nhãn. Đây là benchmark policy, không phải catalog production.

**Có thật sự chạy đủ 60 câu không?** Có: report ghi `n_questions: 60`, latency ghi `n: 60`, và `runs/rag/answers.json` có 60 câu trả lời. Run dùng `scope=all`, 12 ứng viên chính, giữ 5; câu nhiều vế có thêm truy vấn/xen kẽ. Đây là eval runner có TF-IDF, không phải production retrieval thuần.

**Có run khác không?** `runs/rag/reference_rag.json` cũng đánh giá 60 câu nhưng là snapshot khác: Recall@3 **86.4%**, @5 **94.9%**. Không gộp hai snapshot thành một kết quả; report chính hiện tại là `report.json`.

**Ai gán nhãn?** Tài liệu mentor nói BTC phát `qa_labeled.json`; repository không nêu cá nhân labeler.

**Tách retrieval và generation thế nào?** Recall/abstain trong report chấm retrieved IDs và trạng thái abstain. Report ghi version accuracy/chất lượng answer cần LLM judge hoặc chấm tay; chưa phải metric generation tự động ở report này.

**Có ablation no-RAG/dense/hybrid/rerank không?** Benchmark ngày 16/11 có dense bge-m3, hybrid, TF-IDF/BGE rerank; sweep pool, RRF và trọng số; multi-query đo riêng. Xem [kết quả và trạng thái từng cấu hình](rag-retrieval-comparison.md). Chưa có ablation no-RAG.

**Hallucination Rate policy/product ra sao?** Report RAG này không đo HR claim-level cho policy/product. Eval harness chung có HR claims, nhưng không đồng nghĩa HR RAG; cần báo đơn vị/mẫu số riêng.

**Tái lập được không?** Benchmark mới lưu corpus/hash, model revision, chia tập 40/20, retrieval/answer thô, latency và kết quả reference. Có thể chạy lại script; API generation và môi trường phần cứng vẫn có biến thiên.

**Phân tích lỗi retrieval hay generation?** Có retrieved chunk IDs và answer tách riêng trong `answers.json`, nên có thể phân loại; chưa thấy báo cáo phân tích lỗi đầy đủ.

## 6. Cải tiến

**Knowledge Gap Loop là gì, ai duyệt?** GapStore bổ sung tri thức đã review cho policy lookup; quy trình review/apply/verify mô tả trong `docs/knowledge-gap-loop.md`. Chưa khẳng định đã hoàn tất vòng trên dữ liệu thật nếu thiếu run record.

**Vòng 0→1 cải thiện bao nhiêu?** Chưa thấy số paired run vòng 0/1 được xác nhận; không có phần trăm để báo.

**Phát hiện regression?** Có hướng dẫn so golden set và giữ regression riêng trong knowledge-gap docs; chưa thấy report reindex policy đã qua regression suite.

**Exemplar Bank dùng chung retrieval?** Chưa thấy Exemplar Bank runtime hoàn chỉnh. Nếu bổ sung, nên tách khỏi KB sự thật để ví dụ hội thoại không bị nhầm thành policy/product fact.

## 7. Chi phí và mở rộng

**Chi phí mỗi cuộc gọi?** Chưa có cost/call attribution RAG. BM25S chạy local; Gemini embedding, Qdrant/Supabase và context generation là các thành phần cần đo.

**Latency p95/TTFT ≤3s?** Run 60 câu ghi search mean **1003.9 ms**, p50 **597 ms**, p95 **2218 ms**. Đây là latency search benchmark có embedding và TF-IDF, không phải p95 end-to-end production hay TTFT.

**Thêm ngành hàng?** Schema/filter hỗ trợ `category`; có thể nạp catalog và cập nhật BM25/index. Chưa có bằng chứng cần collection riêng cho từng ngành.

**100k khách/hàng nghìn SKU?** Chưa có load test chứng minh quy mô này. Qdrant là thành phần phù hợp nhưng capacity và phân quyền profile cần benchmark triển khai thật.

## 8. Câu hỏi bẫy

**Bỏ RAG tệ hơn bao nhiêu?** Chưa có số ablation no-RAG để định lượng.

**RAG có cần cho M1?** Có use case thực cho mô tả sản phẩm và policy; giá/tồn kho/khuyến mãi chính xác vẫn qua tool. Mức cải thiện định lượng chưa có ablation.

**Hỏi “đang cho con bú dùng được không?” mà KB không có?** Không suy luận y tế từ nội dung gần nghĩa; nói chưa có thông tin đáng tin cậy và khuyên hỏi chuyên gia phù hợp.

**Chunk cắt giữa ngoại lệ policy?** Split theo section rồi giới hạn 800 ký tự nên vẫn có nguy cơ. Nên giữ điều kiện và ngoại lệ chung chunk, kiểm tra bằng regression cases.

**Hạn chế lớn nhất?** Chưa có ablation production; query normalization/reranker/threshold chưa có; reindex cần đồng bộ BM25 với Qdrant và product stale points chưa tự dọn.

## Artifact tham chiếu

- TF-IDF eval: [`BTC-cap-nhat-11-2026/eval/run_rag_eval.py`](../BTC-cap-nhat-11-2026/eval/run_rag_eval.py)
- Unit test TF-IDF/RRF: [`tests/test_run_rag_eval.py`](../tests/test_run_rag_eval.py)
- Kết quả 60 câu: [`runs/rag/report.json`](../runs/rag/report.json), [`runs/rag/answers.json`](../runs/rag/answers.json)
- Snapshot reference khác: [`runs/rag/reference_rag.json`](../runs/rag/reference_rag.json)
