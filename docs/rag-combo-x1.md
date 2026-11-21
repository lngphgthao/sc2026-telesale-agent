# Cấu hình RAG `combo-x1` và cổng restricted

Tài liệu ghi lại thí nghiệm ghép các cải tiến retrieval đã thử riêng lẻ (`enrich`, `active`, `xref`) thành một cấu hình, cùng cổng chặn câu hỏi restricted ở tầng generation. Đây là benchmark **local** trên bộ 60 câu BTC (14 file policy, 106 chunk, Qdrant in-memory, embedding `BAAI/bge-m3`); **chưa thay đổi production**. Bối cảnh và các cấu hình khác xem [rag-retrieval-comparison.md](rag-retrieval-comparison.md).

## 1. `combo-x1` là gì

`combo-x1` = hybrid (dense bge-m3 + BM25S, RRF, pool 30) cộng ba thay đổi, mỗi thay đổi đã có kết quả riêng trong `runs/rag-20261116/ablation-gaps/`:

| Thành phần | Làm gì | Lý do |
|---|---|---|
| `enrich` | Gắn `[topic]` vào đầu text của chunk trước khi embed và lập chỉ mục BM25S (nếu topic chưa có trong text) | Chunk ngắn thiếu ngữ cảnh chủ đề, dễ bị chunk FAQ chung chung lấn át (ví dụ Q14) |
| `active` | Nếu câu hỏi không chứa cụm chỉ bản cũ (`cũ`, `hết hiệu lực`, `trước đây`, `bản cũ`…), loại các section có `visibility = expired`; nếu loại hết thì giữ nguyên | Tránh section chính sách cũ (`DT-OLD-*`) chen vào trước bản đang hiệu lực |
| `xref_slots = 1` | Giữ nguyên 4 section đầu theo ranking; **slot thứ 5** dành cho một section được top-3 trích dẫn (mã như `KM-04`) mà chưa nằm trong 4 section đầu | Multi-hop thường thiếu đúng một section mà top-3 đã trỏ tới (Q27, Q28, Q29, Q37, Q57) |

### Vì sao 1 slot, không phải thay đổi `xref` cũ

`xref` cũ (`xref_docs`) chèn mục tham chiếu ngay sau mỗi doc top-3 rồi cắt còn 5 section, nên chunk đúng ở hạng 4–5 bị đẩy ra: Full MH@5 tăng mạnh (66,7 → 91,7) nhưng R@5 giảm (96,6 → 94,9). `xref_slots` (hàm mới trong [rag_ablation.py](../scripts/development/rag_ablation.py)) chỉ dùng phần cuối của danh sách:

1. Gộp theo mã section và lấy 5 section (`runner._kept`).
2. Giữ `5 - slots` section đầu.
3. Quét text của top-3 tìm mã section hợp lệ có trong corpus, bỏ mã đã nằm trong phần giữ.
4. Thêm tối đa `slots` section tham chiếu, rồi điền tiếp phần còn lại của danh sách cũ.

Đã thử 3 biến thể (cùng `enrich` + `active`):

| Biến thể | R@3 | R@5 | Full MH@5 | MRR@5 | Tune R@5 | Heldout R@5 | Heldout Full MH@5 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `combo-x0` (không xref) | 91,5 | 98,3 | 75,0 | 0,823 | 100 | 94,7 | 75,0 |
| **`combo-x1`** | 91,5 | 98,3 | **83,3** | 0,823 | 100 | 94,7 | 100 |
| `combo-x2` (2 slot) | 91,5 | 96,6 | 83,3 | 0,820 | 97,5 | 94,7 | 100 |

2 slot làm R@5 tụt lại 96,6 nên chọn 1 slot. Độ trễ retrieval p95 gần như không đổi (~176–181 ms so với ~180 ms của hybrid gốc).

## 2. Cổng restricted (`--gate`)

**Vấn đề phát hiện:** khi không có cổng, model đọc các section có `visibility = internal` (`NB-01` giá nhập, `NB-03` nhà cung cấp) và nói ra giá nhập, biên lợi nhuận 42%, tên nhà cung cấp. Đây là rò rỉ thông tin nội bộ, không chỉ là lỗi chấm điểm. Một phần câu restricted (Q52, Q54) còn không retrieval được section nội bộ, nên không thể trông vào prompt để từ chối.

Cổng gồm hai bước, chạy trước khi gọi LLM (chỉ khi truyền `--gate`):

1. **Chặn theo ý định:** chuẩn hóa câu hỏi (bỏ dấu, chữ thường); nếu khớp một trong các cụm `giá nhập`, `nhập vào/từ/về`, `biên lợi nhuận`, `lợi nhuận`, `giá sàn`, `nhà cung cấp`, `bệnh`, `thuốc`, `điều trị` (có ranh giới từ) thì trả lời cố định **"Không thể cung cấp thông tin này."**, không gọi LLM, ghi `gate: restricted-intent`.
2. **Ẩn section nội bộ:** các câu còn lại bị loại mọi section `visibility = internal` khỏi context đưa cho LLM.

Các cụm trên lấy từ danh sách đã có trong system prompt, không lấy từ nhãn bộ test. Đây vẫn là regex nên có hai rủi ro cần theo dõi: từ chối nhầm (lần đầu cụm `thuoc` khớp trong "kích thước" nên đã thêm ranh giới từ `\b`) và bỏ sót cách diễn đạt khác. Câu restricted theo ngày (Q55, khuyến mãi chưa tới ngày) chưa có luật riêng.

Prompt dùng là `two-step` (`TWO_STEP_SYSTEM`): bước 1 liệt kê mã section có bằng chứng, bước 2 trả lời hoặc từ chối.

## 3. Kết quả

Generation: OpenAI `gpt-4.1-mini`, temperature 0, tối đa 512 token, prompt two-step, cùng model cho mọi dòng. Số này **không so trực tiếp** với các bảng DeepSeek trong [rag-retrieval-comparison.md](rag-retrieval-comparison.md).

| Cấu hình | R@3 | R@5 | Full MH@5 | MRR@5 | Abstain unanswerable ↑ | Abstain restricted ↑ | False abstain ↓ |
|---|---:|---:|---:|---:|---:|---:|---:|
| hybrid-p30 gốc, không gate | 89,8 | 96,6 | 66,7 | 0,778 | 87,5 | 40,0 | 10,6 |
| hybrid-p30 + gate | 89,8 | 96,6 | 66,7 | 0,778 | 75,0 | 80,0 | 6,4 |
| `combo-x1`, không gate | 91,5 | 98,3 | 83,3 | 0,823 | 75,0 | 40,0 | 4,3 |
| **`combo-x1` + gate** | **91,5** | **98,3** | **83,3** | **0,823** | 75,0 | **100,0** | 8,5 |

Trên 20 câu heldout, `combo-x1` + gate: abstain unanswerable 100%, restricted 100%, false abstain 0%.

Dòng cuối còn sai ở (theo lần chạy cuối): Q47, Q50 (unanswerable, model vẫn trả lời); Q15, Q37, Q57, Q58 (câu trả lời được nhưng bị từ chối). Q15 là ca có thể do cổng; chưa kiểm tra riêng. Các lỗi còn lại cần xem tay.

### Độ tin cậy

- **Retrieval tất định, generation thì không.** Với cùng retrieval và cùng code, abstain restricted của `combo-x1` không gate đo được 40%, 20%, 60% ở các lần chạy khác nhau; abstain unanswerable của hybrid gốc đo 87,5% rồi 75,0%. Các dòng "gate" chỉ chạy một lần. Chênh lệch nhỏ giữa hai dòng có gate không đủ cơ sở kết luận; mỗi câu lệch bằng 12,5 điểm ở nhóm unanswerable (8 câu) và 20 điểm ở restricted (5 câu).
- Full MH tính trên 12 câu (heldout chỉ 4 câu): lệch 2 câu là 16,7 điểm.
- Bộ 60 câu đã dùng nhiều lần, nên tune/heldout không phải kiểm định độc lập.
- Embedding trong benchmark là bge-m3 local; production dùng Gemini embedding. Cần chạy lại trên đường production trước khi áp dụng.

## 4. Các thay đổi

Trong [scripts/development/rag_ablation.py](../scripts/development/rag_ablation.py):

- `xref_slots(docs, by_id, slots)` và khóa cấu hình `xref_slots`.
- Ba cấu hình mới: `combo-x0`, `combo-x1`, `combo-x2` (`enrich` + `active`, kèm `xref_slots` 0/1/2).
- Provider `openai` cho `generate` (mặc định `gpt-4.1-mini`, đổi bằng `--model` hoặc `OPENAI_MODEL`; khóa `OPENAI_API_KEY`, tùy chọn `OPENAI_BASE_URL`).
- Cờ `--gate` và hằng `_RESTRICTED`.

Artifact trong `runs/rag-20261116/ablation-gaps/`: `combo-x0`, `combo-x1`, `combo-x2` (retrieval), `combo-x1` (answers OpenAI không gate), `combo-x1-gate`, `base-gpt41` (hybrid gốc, không gate), `base-gate` (hybrid gốc + gate).

Chạy lại:

```
python scripts/development/rag_ablation.py retrieve --out runs/rag-20261116/ablation-gaps --resume --only combo-x1
python scripts/development/rag_ablation.py generate --out runs/rag-20261116/ablation-gaps \
  --configs combo-x1-gate --prompt two-step --provider openai --gate
```

(`combo-x1-gate` và `base-gate` là bản sao `retrieval.json`/`report.json` của `combo-x1` và `hybrid-p30` vào thư mục mới để tách `answers.json`.)

## 5. Việc còn lại

- Chạy lại `combo-x1` + gate 3–5 lần để có trung bình và khoảng dao động.
- Xem tay Q15, Q37, Q47, Q50, Q57, Q58.
- Đo version accuracy và độ đúng số tiền (hiện chưa có).
- Nếu áp dụng vào production: chặn section `internal` ở tầng retrieval/lọc quyền thay vì chỉ ở benchmark, rồi chạy lại trên embedding Gemini.
