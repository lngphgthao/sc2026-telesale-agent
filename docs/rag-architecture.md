# Kiến trúc RAG trên Qdrant local

Tài liệu mô tả pipeline RAG chạy trên Qdrant trong Docker, cách bật nó và các quy tắc an toàn đi kèm. Số liệu chất lượng của cấu hình `combo-x1` nằm ở [rag-combo-x1.md](rag-combo-x1.md).

## 1. Tổng quan

```
policy/*.md ─┐                                   ┌─ policy.lookup  (retrieved + facts theo ngày)
Supabase:    ├─► ingest CLI ─► Qdrant (docker) ─►│
 products ───┘   (versioned,    kb_<name>_vN     └─ catalog.search (shortlist SKU, hydrate giá/tồn kho từ Supabase)
                  alias swap)    + alias
```

- Qdrant chỉ giữ nội dung để tìm kiếm. Giá, tồn kho và số tiền khuyến mãi luôn đọc live từ Supabase (`pricing.get_quote`, `inventory.check`). Khuyến mãi không có collection riêng.
- Bật bằng `RAG_RETRIEVER=combo`. Mặc định là `legacy` (hành vi cũ) cho đến khi index đã được build.
- `docker compose up` đặt `RAG_RETRIEVER=combo` và trỏ backend vào Qdrant trong compose.

## 2. Collections

Mỗi điểm có vector `dense` (OpenAI `text-embedding-3-small`, mặc định 1536 chiều) và `sparse` (BM25S). `RAG_EMBEDDER=bge` hoặc `RAG_BGE_FALLBACK=1` thêm vector `dense_bge` (BGE-M3, 1024 chiều) và chỉ tìm được nếu ingest đã ghi vector đó.

| Alias | Nội dung | Ai truy vấn |
|---|---|---|
| `policies` | Section chính sách `customer` và `expired` | `policy.lookup` |
| `products` | Một thẻ sản phẩm / SKU, không có giá, không có tồn kho | `catalog.search` |
| `internal` | Section `internal` và `agent` (NB-*, nội quy, changelog, playbook) | Chỉ phía server; đường khách không truy vấn |

Tên thật là `kb_<alias>_v<N>`; alias chuyển sang bản mới sau khi bản mới qua kiểm tra, bản trước được giữ để quay lại. Manifest `data/rag_index/manifest.json` ghi collection đang chạy, hash corpus, nguồn dữ liệu, thư mục BM25 và việc mỗi embedder đã đủ vector hay chưa.

## 3. Chunking

`MarkdownChunker(keep_markup=True)`:
- Ranh giới là section `## [ID]`; section dài hơn 800 ký tự được tách (overlap 50), các mảnh giữ `parent_id`.
- Giữ nguyên dấu `` ` * _ `` để tên như `child_safe_lock` không bị đổi.
- Văn bản dùng để embed và fit BM25 là dạng `enrich`: `[topic] heading\nnội dung`. Payload giữ nguyên văn gốc.
- Payload policy có `section_id`, `xrefs[]` (các mã được section này trích dẫn), `eff_from_n/eff_to_n` (ngày hiệu lực dạng YYYYMMDD; bản đổi trả cũ đến 2026-10-01, bản mới từ ngày đó).
- `bo-sung.md` (bổ sung do knowledge gap) chưa được index; supplements vẫn đi qua `GapStore` như cũ.

## 4. Embedding

Mặc định là OpenAI `text-embedding-3-small` cho cả ingest và truy vấn. `GuardedEmbedder` ([embedding_guard.py](../backend/src/services/embedding_guard.py)) bọc lời gọi:
1. Trong một lượt hội thoại chỉ một lần thử, để lỗi quota không tiêu hết ngân sách.
2. Lỗi 429/quota, timeout, 403 hoặc lỗi mạng mở circuit breaker (mặc định 300 giây, `RAG_EMBEDDING_COOLDOWN_SECONDS`). Trong thời gian đó truy xuất trả `degraded`, trừ khi `RAG_BGE_FALLBACK=1`: lúc đó BGE-M3 local trả lời câu truy vấn.

`RAG_EMBEDDER=bge` dùng BGE-M3 cho cả ingest và truy vấn, không gọi OpenAI. Index phải được build với cùng embedder. Các số đo Gemini ở mục 9 là phép đo lịch sử, không còn là đường mặc định.

Ingest dừng và không đổi alias khi embedding lỗi. BM25 luôn nạp ở chế độ nghiêm ngặt: thiếu hoặc hỏng artifact thì truy xuất trả `degraded`, không tự rơi về dense-only.

## 5. Truy xuất `combo-x1`

`RagRetriever.retrieve_policies(query, on=None)`:
1. Embed (OpenAI qua `GuardedEmbedder`, hoặc BGE khi được chọn) và mã hoá sparse.
2. Hybrid RRF, pool 30, prefetch 5×pool mỗi nhánh.
3. Bộ lọc: `visibility=customer` và `is_active`; nếu câu hỏi nhắc "cũ/hết hiệu lực/trước đây" thì thêm `expired`; nếu có ngày đặt đơn thì chỉ lấy bản có hiệu lực ngày đó.
4. Bỏ section hết hiệu lực nếu câu hỏi không nhắc bản cũ; gộp theo section; giữ 4 section đầu theo hạng.
5. Slot thứ 5 dành cho một section được top-3 trích dẫn (chỉ section `customer` và còn hiệu lực).

Kết quả: `{status: ok|no_evidence|degraded, embedder, degraded, retrieved: [{id, rank, score, topic, text}]}`.

## 6. Nối vào graph

`policy.lookup`:
- Giữ nguyên chọn file theo ngày và `facts` (phiên bản đổi trả, bảo hành, vận chuyển).
- Thêm `retrieved` và `retrieval.status`. `sections` cũ vẫn có để so sánh. `status` của tool vẫn là `success` để `lookup_gate` không đổi; `retrieval.status = no_evidence` báo không có nguồn.
- Ghi chú nội bộ (`visibility=internal`, NB-*) bị loại khỏi `supporting_chunks`; ngày hàng về lấy từ `inventory.check`.

`catalog.search`: nếu tìm vector lỗi, kết quả có `degraded: true` thay vì im lặng trả rỗng.

## 7. Quy tắc an toàn

- **Restricted trước LLM**: `deterministic_intake` ([input_nodes.py](../backend/src/graph/nodes/input_nodes.py)) từ chối ngay các câu về giá nhập, giá vốn, biên lợi nhuận, giá sàn, nhà cung cấp, và chuyển người cho các câu y tế (`bệnh`, `thuốc`, `điều trị`…). Từ y tế khớp theo dấu vì khi bỏ dấu "thước" (kích thước) và "thuốc" trùng nhau.
- **Căn cứ ẩn**: planner kết thúc câu trả lời bằng `<cite>ID,ID</cite>`. `_checked_reply` ([planner.py](../backend/src/graph/nodes/planner.py)) tách thẻ này khỏi câu gửi cho khách và ghi id vào `runtime.citations`.
- **Kiểm tra căn cứ**: `output_guardrail_node` ([safety_nodes.py](../backend/src/graph/nodes/safety_nodes.py)) yêu cầu viết lại nếu id trích dẫn không nằm trong kết quả `policy.lookup` của lượt đó.
- **Không đọc mã ra lời**: nếu câu trả lời chứa mã section (KM-04, DT-01…) hoặc `SKU-…`, guardrail yêu cầu viết lại bằng tên sản phẩm/nội dung chính sách. SKU vẫn được dùng trong tham số tool. Mã khuyến mãi như `GIFT-FILTER` không bị chặn.

## 8. Vận hành

Build index (từ `backend/`, `PYTHONPATH=backend`, `QDRANT_URL=http://localhost:6333`):

```
docker compose up -d qdrant
python -m src.memory.semantic_rag.ingest --target all --dry-run
python -m src.memory.semantic_rag.ingest --target all
```

- Mỗi lần chạy tạo collection phiên bản mới, kiểm tra, rồi đổi alias. Với `policies`, kiểm tra là chạy 60 câu BTC và yêu cầu Recall@5 ≥ `--min-recall5` (mặc định 95); không đạt thì alias giữ nguyên bản cũ và lệnh thoát mã 1.
- Corpus không đổi thì bỏ qua (`unchanged`); `--force` ép build lại.
- Sản phẩm đọc từ Supabase nếu có `SUPABASE_URL`/`SUPABASE_KEY`, nếu không thì `catalog/products.json`; manifest ghi nguồn đã dùng.
- Kiểm tra sức khoẻ: `GET /health/ready` (503 nếu thiếu index/BM25 hoặc không có embedder nào dùng được; chỉ kiểm tra khi `RAG_RETRIEVER=combo`).
- Eval cách ly production bằng `RAG_COLLECTION_PREFIX=eval_`.

## 9. Kết quả đo trên pipeline này

Đo trên Qdrant 1.19 trong Docker, cùng index (79 chunk policy), 59 câu BTC có nhãn section. Bảng dùng hai tập:
- **Tập khách** (46 câu): nhãn nằm trong nội dung khách được nghe (`policies`).
- **Cả 59 câu**: thêm 13 câu có nhãn ở file nội bộ/agent (NB-*, changelog, playbook: Q17, Q32, Q36, Q38–Q43, Q49, Q52, Q53, Q56). Đường khách cố ý không trả về các section này nên nhóm này không đo được retrieval của đường khách.

| Cấu hình | Tập | R@3 | R@5 | Full MH@5 | MRR@5 |
|---|---|---:|---:|---:|---:|
| Benchmark `combo-x1` (bge-m3, corpus gồm cả nội bộ) | khách (46) | 91,3 | 97,8 | 80,0 (10 câu) | 0,805 |
| Pipeline mới, bge-m3 | khách (46) | 93,5 | 100,0 | 80,0 | 0,856 |
| Pipeline mới, Gemini | khách (46) | 89,1 | 100,0 | 80,0 | 0,825 |
| Benchmark `combo-x1` | cả 59 | 91,5 | 98,3 | 83,3 (12 câu) | 0,823 |
| Pipeline mới, bge-m3 | cả 59 | 86,4 | 91,5 | 66,7 | 0,794 |
| Pipeline mới, Gemini | cả 59 | 81,4 | 91,5 | 66,7 | 0,757 |

Cách đọc: hàng "cả 59" của pipeline mới thấp hơn benchmark vì 13 câu có nhãn nội bộ bị loại có chủ đích, không phải do retrieval kém đi. Trên tập khách, hai embedder cho cùng R@5 = 100% và bge-m3 xếp hạng sớm hơn một chút (R@3, MRR).

Hạn chế của phép đo này:
- Tập khách là tập con được chọn sau khi biết kết quả của pipeline; benchmark `combo-x1` không đổi dòng, nhưng so sánh hai bên chỉ mang tính tương đối (khác corpus, khác chunker `keep_markup`, khác Qdrant).
- 46 câu, Full MH chỉ 10 câu: một câu lệch là 10 điểm.
- Cổng kiểm tra của ingest dùng đúng tập khách, ngưỡng Recall@5 ≥ 95%.

## 10. Giới hạn đã biết

- Chưa chạy scenario runner đầy đủ trên đường mới. `sections` cũ được giữ để so sánh trước khi bỏ.
- Hàng Gemini và bge-m3 trong bảng mục 9 là phép đo lịch sử. Code hiện tại embed bằng OpenAI, và chỉ thêm BGE khi `RAG_EMBEDDER=bge` hoặc `RAG_BGE_FALLBACK=1`.
- Qdrant 1.15.5 bị panic khi dựng payload index trên dữ liệu đã có (bind mount Windows). Image đã đổi sang 1.19.0 (khớp client 1.19), dữ liệu dùng named volume, và index được tạo trước khi upsert.
- Khối `<cite>` phụ thuộc planner tuân thủ định dạng; thiếu thẻ chỉ có nghĩa là không có căn cứ để kiểm tra, còn việc cấm đọc mã vẫn được kiểm bằng regex ở đầu ra.
- Đường đọc products từ Supabase chưa được kiểm thử tự động (chỉ nhánh JSON có test).
- Một số test ngoài phạm vi RAG đang lỗi trong working tree (xem ghi chú bàn giao), không do các thay đổi này.
