# Kịch bản vấn đáp SC2026: giám khảo chưa đọc code

Cách dùng: giám khảo **không biết gì về repo**, nên bắt đầu bằng "hãy tự giới thiệu", rồi đi **từ nông đến sâu** theo từng phần.
Mỗi phần là một chuỗi câu hỏi nối nhau. Câu sau thường bám vào chỗ nhóm vừa nói.
Dưới mỗi câu là **đáp án mẫu** bám vào hệ thống thật. Chỗ nào còn yếu thì đáp thẳng là yếu.

Ký hiệu độ sâu: 🟢 nông, 🟡 vừa, 🔴 sâu, ⚫ rất sâu.

---

## PHẦN 0 — MỞ ĐẦU (nhóm tự trình bày)

**🟢 0.1. Hãy giới thiệu dự án trong 2 phút. Nó giải quyết vấn đề gì, cho ai?**

Đáp mẫu:
- Bài toán: call center bán hàng online thường **stateless**. Khách gọi lại thì nhân viên mới coi như người lạ, hỏi lại từ đầu, thậm chí báo giá khác.
- Giải pháp: một trợ lý tư vấn bán hàng tiếng Việt **nhớ khách qua nhiều phiên và nhiều kênh**. Khách gọi lại thì nhận ra qua SĐT, nạp bản tóm tắt cuộc trước (Call Brief) và mở đầu bằng câu xác nhận tiếp nối, ví dụ "Dạ chào chị Hoa, hôm trước em tư vấn chị máy lọc X cho phòng 25m² giá 4.890.000đ...".
- Có đo bằng số so với baseline không có bộ nhớ.

**🟢 0.2. Vẽ sơ đồ tổng thể: có những thành phần nào?**

Đáp mẫu:
```
Trình duyệt / Telegram
   → Next.js (giao diện + proxy giữ token)
   → FastAPI
   → LangGraph (luồng xử lý một lượt)
        ├─ LLM: DeepSeek (gọi ra ngoài)
        ├─ Postgres / Supabase: khách, sản phẩm, đơn, bộ nhớ
        ├─ Qdrant: vector cho RAG (BGE-M3 chạy local)
        └─ ASR local: audio → chữ
```
Mọi thứ chạy bằng Docker Compose.

**🟢 0.3. Điểm khác biệt và điểm mạnh nhất của nhóm so với một chatbot bình thường là gì?**

Đáp mẫu: ba điểm.
1. **Bộ nhớ 3 tầng** (đang nói / tóm tắt từng cuộc / sự thật bền về khách) có lịch sử phiên bản.
2. **Giá và khuyến mãi chỉ lấy từ tool**, có nhiều lớp chặn để LLM không tự bịa.
3. **Tự đo được**: một lệnh chạy kịch bản đa phiên, in ra các chỉ số và so với baseline.

**🟡 0.4. Điểm yếu lớn nhất của dự án hiện tại là gì? (nhóm tự nói trước khi giám khảo hỏi)**

Đáp mẫu: ba điểm, nói thẳng.
1. Số liệu eval là **sơ bộ**: bộ test do nhóm tự sinh, chạy 1 lần, nhãn do regex trích, chưa rà tay.
2. Phần lõi (graph, guardrail, bộ nhớ) **thiếu test tự động**.
3. Định danh khách bằng SĐT tự khai, **chưa an toàn** nếu triển khai cho khách thật.

---

## PHẦN 1 — BÀI TOÁN VÀ DỮ LIỆU

**🟢 1.1. Dữ liệu từ đâu ra? Có dùng dữ liệu khách thật không?**

Đáp mẫu: dữ liệu **sinh bằng LLM đóng vai + TTS** (đề cho phép), không dùng ghi âm khách thật. Manifest ghi khoảng 301 transcript, 72 khách đa phiên, 36 khách có cả gọi và chat.

**🟡 1.2. Đề yêu cầu ít nhất 40 cuộc có audio. Nhóm có bao nhiêu?**

Đáp mẫu: trả lời thẳng: manifest dataset hiện **khai 0 audio**, nên chưa chứng minh được yêu cầu này bằng artifact. Phần ASR được đo trên 12 audio của BTC (WER 9,6%, CER 4,6%). Audio TTS của nhóm dựa trên kịch bản public của BTC, nên đó là kết quả trên mẫu, không phải kiểm chứng độc lập.

**🔴 1.3. Dữ liệu do LLM sinh, agent cũng là LLM. Có nguy cơ hệ thống "làm bài thi do chính mình ra đề" không?**

Đáp mẫu: có. Dữ liệu sinh cùng họ model, phân phối câu nói đẹp và đồng nhất hơn khách thật, nên điểm có thể lạc quan. Cách giảm: chạy `public_sample` của BTC, nhờ người khác viết kịch bản, dùng LLM họ khác để sinh. Hiện `public_sample` chưa chạy trên mã cuối.

---

## PHẦN 2 — BỘ NHỚ (trọng tâm của đề)

**🟢 2.1. Hệ thống "nhớ khách" bằng cách nào?**

Đáp mẫu: ba tầng, ví dụ chị Hoa:

| Tầng | Lưu gì | Ví dụ |
|---|---|---|
| Working | lượt đang nói | "chị vừa hỏi máy X" |
| Episodic | tóm tắt mỗi cuộc | "Cuộc 1: tư vấn X, 4,89tr, hẹn hỏi chồng" |
| Profile | sự thật bền | "phòng 25m², có con nhỏ, ngân sách ~5tr" |

**🟢 2.2. Khi khách gọi lại thì chuyện gì xảy ra?**

Đáp mẫu: tra CRM bằng SĐT → nếu nhận ra thì dựng **Call Brief** (khách là ai, đã tư vấn gì, giá/khuyến mãi đã báo, rào cản còn tồn) từ profile và tối đa 5 episode gần nhất → nạp cho agent trước khi trả lời → agent mở đầu bằng câu xác nhận tiếp nối, không hỏi lại điều đã biết. Thời gian nạp Call Brief p95 khoảng 1,4 giây (ngưỡng ≤ 5 giây).

**🟡 2.3. Ghi gì và không ghi gì vào bộ nhớ? Làm sao tránh "nhồi rác"?**

Đáp mẫu: chỉ ghi các khóa profile được định nghĩa sẵn (diện tích, ngân sách, người quyết định, sản phẩm đã tư vấn...), có kiểm tra kiểu giá trị. Câu xã giao, thông tin nhạy cảm (CCCD, số tài khoản) không được ghi và còn bị guardrail chặn nếu agent lỡ nhận.
Điểm yếu: chưa có số đo riêng về "tỷ lệ rác trong bộ nhớ".

**🔴 2.4. Khách nói "màu trắng" rồi sau đó "thôi lấy màu đen". Hai giá trị mâu thuẫn xử lý thế nào?**

Đáp mẫu: mô hình "bản hiện tại + lịch sử":
```
profile_facts          màu = đen            ← chỉ MỘT giá trị hiện hành
profile_fact_versions  V001 trắng (turn 3)
                       V002 đen   (turn 7)  ← giữ để truy vết nguồn
```
Nói lại cùng giá trị thì không tạo version mới. Có khóa theo (khách, khóa fact) để hai request cùng lúc không đè nhau.

**⚫ 2.5. Khách cố tình cung cấp thông tin sai để "đầu độc" bộ nhớ thì sao?**

Đáp mẫu: **chưa có cơ chế chặn ở tầng lưu**. Mọi version được ghi với `accepted = TRUE`, không có ngưỡng tin cậy hay từ chối. Hiện chỉ có lớp đầu vào/guardrail chặn một số loại nội dung. Đây là giới hạn cần nhận.

**🔴 2.6. Khi nào bộ nhớ thực sự được ghi? Nếu hệ thống sập giữa chừng?**

Đáp mẫu: từng lượt được lưu ngay vào bảng `turns`. Episode và profile chỉ được **chốt khi đóng phiên** (khách bấm kết thúc, hoặc sau 300 giây rảnh nhờ bộ quét phiên nhàn rỗi). Phần chốt nền chạy bằng **daemon thread** nên process tắt giữa chừng là mất lần chốt đó, và chưa có hàng đợi retry. Tài liệu của nhóm cũng ghi cờ "finalized" từng bật khi mới *lên lịch*, chưa chắc đã lưu xong. Với bài toán "gọi lại phải nhớ", đây là rủi ro lớn; hướng sửa là outbox (ghi ý định vào DB cùng transaction rồi worker xử lý đến khi xong).

**🔴 2.7. Có chuyện lộ thông tin giữa hai khách không?**

Đáp mẫu: đây là lỗ hổng thật. Định danh chỉ cần **khai SĐT**: ai biết SĐT của chị Hoa là nhận được Call Brief của chị Hoa. Checklist của nhóm ghi "chỉ phù hợp demo truy cập hạn chế". Cách sửa: dùng **câu hỏi xác nhận** ("Dạ em xin xác nhận mình là chị Hoa ạ?") trước khi đọc ngân sách/diện tích. Câu xác nhận không bị tính là câu hỏi lặp nên không phá chỉ số Repeat-Question.

---

## PHẦN 3 — AGENT HARNESS (luồng xử lý một lượt)

**🟢 3.1. Một tin nhắn đi qua những bước nào?**

Đáp mẫu:
```
kiểm tra đầu vào → chuẩn hóa (teencode) → nhận diện khách → dựng Call Brief
→ lập kế hoạch (LLM chọn tool) ⇄ chạy tool → kiểm tra câu trả lời → lưu lượt
```
Một lượt gọi LLM khoảng 2,7 lần (phân loại đầu vào, planner, reviewer).

**🟢 3.2. Vì sao dùng LangGraph?**

Đáp mẫu: để khai báo luồng có tên, các nhánh rẽ rõ ràng (hỏi thêm danh tính, chuyển người, thử lại, câu dự phòng) và có giới hạn đệ quy. Thành thật: **không dùng checkpointer của LangGraph trên đường chat** (chạy với `checkpointer=None`). Lịch sử được dựng lại từ DB. Phần code checkpointer trong repo gần như không dùng.

**🟡 3.3. Khi nào agent gọi tool, khi nào trả lời thẳng?**

Đáp mẫu: LLM planner quyết định, nhưng có hai lớp hỗ trợ:
- `prefetch`/`lookup_gate`: nếu khách hỏi chính sách/giá/tồn kho thì bắt buộc phải có bước tra cứu trước khi trả lời.
- Ngược lại nếu câu trả lời chứa thông tin cần tra cứu mà chưa tra thì guardrail bác và buộc quay lại tra.
Số liệu: 208/398 gap ghi nhận là "thiếu bước tra cứu", tức agent vẫn hay quên gọi tool. Đây là lỗi lớn nhất của planner.

**🟡 3.4. Làm sao đảm bảo agent không bịa giá?**

Đáp mẫu: giá chỉ đến từ tool báo giá. Nhiều lớp:
1. Cổng tool: tạo đơn bị từ chối nếu thiếu báo giá hoặc giá lệch.
2. Kiểm tra lời khẳng định ("đã tạo đơn") với kết quả tool thật.
3. LLM reviewer đối chiếu câu nói với bằng chứng.
Kết quả đo: tỷ lệ bịa giá/khuyến mãi **4,0% (4/99)**, không phải 0%. Hai trong bốn ca là lỗi chấm, hai ca thật (báo giá gốc quên phụ thu size).

**🔴 3.5. LLM reviewer lỗi hoặc quá chậm thì sao?**

Đáp mẫu: **fail-closed**. Không phát câu chưa duyệt, chuyển sang câu dự phòng. An toàn nhưng UX xấu: ca thật cho thấy câu như "em chưa thể xác minh thông tin" xuất hiện cả khi khách chỉ xác nhận số điện thoại.

**🔴 3.6. Nhiều lớp guardrail như vậy thì lớp nào thật sự có tác dụng?**

Đáp mẫu: **chưa có ablation** (thí nghiệm bỏ từng lớp), nên chưa trả lời được bằng số. Cách làm rẻ nhất: hệ thống đã ghi lý do từ chối theo từng lớp, chỉ cần đếm. Nếu phần lớn lần bác đến từ regex thì có thể bỏ reviewer LLM ở lượt đơn giản; ngược lại thì mấy luật regex là thừa. Cũng phải nhận: mỗi ca lỗi mới thì nhóm thêm một luật, nên độ phức tạp tăng theo số lỗi.

**⚫ 3.7. Cho ví dụ luật guardrail nghe như "học vẹt dataset".**

Đáp mẫu: trong guardrail có regex gắn thẳng **giá nhập cụ thể** (`3.650.000`, `3.900.000`...), tên nhà cung cấp, "200 máy", và luật "chính sách 7 ngày mà câu nói 14 ngày thì chặn". Đó là vá cho kịch bản đã biết, dữ liệu khác sẽ lọt, và câu nói giá bán trùng số đó sẽ bị chặn nhầm. Cách đúng: lấy danh sách cần chặn từ cột giá nhập / `visibility=internal` trong DB.

**🔴 3.8. Khi nào chuyển cho người thật, và bàn giao gì?**

Đáp mẫu: chuyển khi khách hỏi vấn đề y tế/ngoài phạm vi, yêu cầu gặp người, CRM lỗi, danh tính xung đột quá số lần hỏi, hoặc hết số lần sửa câu trả lời mà vẫn không đạt. Tool `handoff.transfer` gửi **brief bàn giao**: nội dung đã trao đổi, sản phẩm/giá đã báo, vấn đề còn mở, hướng xử lý tiếp. Hệ thống chỉ nói "đã chuyển" khi tool trả `queued/success`.

**🔴 3.9. Hệ thống có "multi-agent" không?**

Đáp mẫu: chưa theo đúng nghĩa. Có bộ phân luồng (`care / order / consultation`) nhưng đang ở **shadow mode** (chỉ ghi quyết định, không dùng), và Q&A agent riêng mặc định tắt. Thực tế là **một planner + nhiều lớp kiểm soát**. Chưa có A/B chứng minh tách agent tốt hơn.

**⚫ 3.10. Prompt gửi cho LLM có những gì? Khi hội thoại dài thì cắt gì?**

Đáp mẫu: system prompt + gói ngữ cảnh khách (Call Brief, profile) + tối đa 12 tin gần nhất + tin hiện tại + kết quả tool của lượt + hướng dẫn sửa nếu bị guardrail bác. Cơ chế cắt theo số ký tự **mặc định tắt** (`PLANNER_MAX_PROMPT_CHARS=0`), và khi bật mà vẫn quá dài thì báo lỗi chứ không tóm tắt. Chưa có nén/tóm tắt hội thoại (yêu cầu M2).

---

## PHẦN 4 — RAG

**🟢 4.1. RAG dùng để làm gì trong hệ thống?**

Đáp mẫu: trả lời câu hỏi về **chính sách** (đổi trả, bảo hành, giao hàng...) và tìm sản phẩm. Giá, tồn kho không lấy từ RAG mà từ tool/DB.

**🟢 4.2. Mô tả luồng RAG từ tài liệu đến câu trả lời.**

Đáp mẫu:
```
NẠP (offline)                              TRUY VẤN
tài liệu .md                               câu hỏi khách
 → cắt theo heading, ≤ 800 ký tự             → embed BGE-M3 (1024 chiều)
 → mỗi đoạn: vector dense + vector BM25      → Qdrant: dense + BM25, trộn RRF
 → lưu Qdrant kèm: quyền xem, hiệu lực       → lọc theo hiệu lực / quyền
                                             → xếp lại → giữ 5 mục → đưa LLM
```

**🟡 4.3. Vì sao kết hợp dense và BM25?**

Đáp mẫu: dense hiểu nghĩa ("trả hàng" gần "đổi trả"), BM25 khớp từ chính xác (mã `FAQ-18`, tên SKU, con số "7 ngày"). Trộn bằng RRF (cộng theo thứ hạng) nên không cần chuẩn hóa điểm số. Code bắt buộc phải có index BM25, thiếu thì báo lỗi, không âm thầm rơi về dense-only.

**🔴 4.4. BM25 với tiếng Việt xử lý thế nào? "máy lọc không khí" có bị tách sai không?**

Đáp mẫu: dùng tokenizer mặc định của thư viện `bm25s`, **không có bước tách từ tiếng Việt**. Nên "máy lọc" bị coi là hai token rời. Chấp nhận được với tài liệu ngắn, nhưng chưa được đánh giá riêng. Hướng cải thiện: tách từ (underthesea/pyvi) hoặc dùng sparse của chính BGE-M3.

**🟡 4.5. Làm sao không trả chính sách đã hết hạn?**

Đáp mẫu: mỗi đoạn có ngày hiệu lực từ-đến và mức hiển thị. Truy vấn lọc ngay trong Qdrant:
- Có ngày hội thoại: chỉ lấy bản có hiệu lực ngày đó.
- Khách nhắc "bản cũ", "trước đây": cho phép bản hết hạn.
- Còn lại: chỉ bản đang áp dụng, dành cho khách.
Tài liệu nội bộ (giá nhập, quy định nhân viên) không bao giờ vào kết quả cho khách. Ví dụ đổi trả 14 ngày chuyển thành 7 ngày từ 01/10: hỏi ngày 05/10 chỉ ra bản 7 ngày.
Điểm yếu: "nhắc bản cũ" nhận bằng regex từ khóa, và logic lọc được viết hai chỗ (Qdrant và Python) phải giữ đồng bộ bằng tay, chưa có test.

**🔴 4.6. Có reranker không? Bước xếp lại sau khi tìm làm gì?**

Đáp mẫu: không có cross-encoder. Sau khi Qdrant trả ứng viên, code tính lại cosine trên chính ứng viên đó rồi trộn thêm thứ hạng **TF-IDF** bằng RRF. Mục đích: dùng chung thuật toán với script benchmark để số đo phản ánh đúng hệ thống chạy thật. Điểm yếu: TF-IDF chỉ tính trên khoảng 12 đoạn nên IDF gần như vô nghĩa, tốn thêm một lần gọi Qdrant, và chưa có thí nghiệm chứng minh bước này giúp ích.

**🔴 4.7. Câu hỏi nhiều vế như "đổi trả bao lâu và phí đổi size bao nhiêu" xử lý thế nào?**

Đáp mẫu: tách tối đa 3 vế theo "và" / dấu phẩy, tìm riêng từng vế rồi **xen kẽ** kết quả để vế nào cũng có đại diện, cuối cùng giữ 5 mục. Điểm yếu: tách bằng regex đơn giản, và có luật riêng cho giày (`RunLite`, `size`), là vá cho bộ câu hỏi BTC, không tổng quát cho ngành khác.

**🔴 4.8. Đoạn chính sách dài bị cắt thành nhiều chunk thì có vấn đề gì?**

Đáp mẫu: các chunk cùng mục dùng chung một mã mục (ví dụ `FAQ-18`) và được nối lại sau khi tìm. Nhưng ở bước tính lại cosine, kết quả được lập từ điển theo mã mục, nên hai chunk cùng mã có thể **ghi đè điểm của nhau**. Đây là điểm đọc code nghi ngờ, cần kiểm tra bằng test trước khi kết luận chắc.

**🟡 4.9. Embedding service hỏng thì sao?**

Đáp mẫu: có **circuit breaker** (cầu dao): lỗi một lần thì ngắt 60 giây, trong thời gian đó fail ngay thay vì chờ timeout. Truy xuất trả trạng thái `degraded` với danh sách rỗng chứ không làm sập lượt. Mặc định chạy BGE-M3 local nên không phụ thuộc OpenAI.

**🔴 4.10. Làm sao biết RAG tốt? Số đo có đáng tin không?**

Đáp mẫu: bộ 60 câu có nhãn của BTC: Recall@5 = 98,3%, MRR@5 = 0,823, p95 truy xuất khoảng 180 ms. Nhưng:
- Bộ này đã dùng nhiều lần để chỉnh, nên "20 câu giữ lại" không còn độc lập.
- Nhóm câu cần nhiều mục chỉ có 12 câu.
- **Pipeline đã đổi ngày 28/11 và chưa đo lại.**
- Benchmark chạy riêng, chưa đo end-to-end qua agent.

**⚫ 4.11. Câu hỏi ngoài tài liệu thì agent làm gì?**

Đáp mẫu: ba lớp: (1) truy xuất trả rỗng; (2) agent chỉ được nói từ kết quả tra cứu, có trích mã mục và guardrail kiểm "mục được trích có thực sự vừa được truy xuất không"; (3) reviewer LLM. Benchmark riêng: từ chối đúng câu ngoài tài liệu 75% (toàn bộ), từ chối nhầm câu trả lời được 8,5%. Chưa đo end-to-end nên không khẳng định tốt hơn.

**⚫ 4.12. Nếu tài liệu tăng 100 lần thì thay đổi gì?**

Đáp mẫu: (1) thay bước xếp lại bằng cross-encoder reranker nhỏ trên top-30; (2) chunk theo cấu trúc, lưu quan hệ cha-con (đã có `parent_id`); (3) tách từ tiếng Việt cho BM25; (4) nạp tăng dần theo tài liệu thay vì dựng lại cả index (hiện index có phiên bản `kb_policies_v9` nhưng thư mục BM25 mới đang chưa commit, dễ lệch giữa các máy); (5) bộ câu hỏi giữ kín, đo Recall và đúng-sai end-to-end mỗi khi đổi index. Lưu ý: Recall@5 đã cao nên lỗi chính hiện không nằm ở truy xuất mà ở việc agent quên gọi tra cứu.

---

## PHẦN 5 — TOOL VÀ MCP

**🟢 5.1. Agent gọi được những tool nào?**

Đáp mẫu: tra khách (`crm.get_customer`), tìm sản phẩm, kiểm tồn kho, báo giá, tra chính sách, tạo/sửa/xem đơn, hẹn gọi lại, chuyển người, ghi bộ nhớ, yêu cầu xóa dữ liệu. Đề yêu cầu ≥ 3 tool.

**🟡 5.2. Vì sao dùng MCP? Có tách service thật không?**

Đáp mẫu: đề yêu cầu ≥ 2 MCP server (bắt buộc có memory). Nhóm có 5: crm, catalog, memory, order, knowledge. Nhưng gọi **trong cùng process** (transport trong bộ nhớ), nên MCP chủ yếu chuẩn hóa schema tool, chưa tách tiến trình hay phân quyền thật. Phân quyền đọc/ghi nằm trong agent. HTTP `/mcp` **không kiểm token** nên mặc định tắt.

**🔴 5.3. Khách bấm đặt hàng hai lần, hoặc request bị retry. Tạo trùng đơn không?**

Đáp mẫu: ba lớp: khóa theo (tên tool, tham số) trong process; bảng claim ở DB, nếu đã có kết quả thì trả lại luôn; và `idempotency_key` gắn theo phiên cho tool tạo đơn (lần hai trả `replayed: true`). Nếu tool lỗi giữa chừng thì đánh dấu `indeterminate` và **chặn gọi lại**. Nhược điểm: chưa có quy trình giải quyết trạng thái này, khách có thể không có đơn mà hệ thống không tự biết.

**⚫ 5.4. Tool trả lỗi hoặc quá thời gian thì hệ thống nói gì với khách?**

Đáp mẫu: lỗi tool trả về cho planner dưới dạng kết quả có mã lỗi để model điều chỉnh. Có ngân sách: tối đa 6 vòng planner, 16 lần gọi tool mỗi lượt, giới hạn thời gian (mặc định 60 giây). Hết ngân sách thì ép viết câu trả lời cuối từ bằng chứng đang có, hoặc câu dự phòng. Con số 16 đang gắn cứng trong code, chưa đưa ra cấu hình.

---

## PHẦN 6 — ĐÁNH GIÁ (EVAL)

**🟢 6.1. Nhóm đo hệ thống như thế nào? Có chạy bằng một lệnh không?**

Đáp mẫu: có. `docker compose run --rm eval --scenarios ... --config full` (và `baseline_no_memory`), rồi `reference_eval.py` chấm và xuất báo cáo. Baseline cùng code/model/tham số, chỉ khác là không nạp bộ nhớ phiên trước.

**🟢 6.2. Kết quả?**

Đáp mẫu:

| Chỉ số | Baseline | Hệ thống |
|---|---|---|
| Repeat-Question Rate | 65,4% (17/26) | 18,2% (2/11) |
| Context Carryover | 0% | 93,3% (97/104) |
| Task Success | 81,2% | 100% (32/32) |
| Bịa giá/KM | 6,5% | 4,0% |

**🟡 6.3. 2/11 là mẫu rất nhỏ. Tin được "giảm 72%" không?**

Đáp mẫu: không nên coi là kết luận chắc. Khoảng tin cậy 95% của 2/11 rộng khoảng 5–48% (tính tay, cần tính lại trước khi trích), và 4/99 bịa giá khoảng 1,6–9,9%, ngưỡng 5% nằm trong khoảng đó. Đây là bằng chứng định hướng.

**🔴 6.4. Bộ test từ đâu? Có "học vẹt" không?**

Đáp mẫu: 32 kịch bản do nhóm sinh (20 thường, 12 khó), 66 cuộc, 245 lượt. Đã dùng chính bộ này để sửa lỗi nên có nguy cơ train-on-test. Mã đã đổi sau lần đo và `public_sample` của BTC chưa chạy trên mã cuối. Chỉ chạy 1 lần mỗi cấu hình, không có phương sai.

**🔴 6.5. Các chỉ số tính bằng gì? Con người hay máy?**

Đáp mẫu: nhãn câu hỏi, khẳng định, thông tin dùng lại do **regex** trích, chưa rà tay 20 lượt mẫu. Hai câu bị tính là "hỏi lại" khi đọc tay đều chỉ là lời chào. Chỉ số cũng phụ thuộc cách chấm: câu xác nhận ("...đúng không ạ?") không bị tính là hỏi lại, nên cách diễn đạt có thể vô tình tối ưu theo regex của bộ chấm.

**🔴 6.6. CCR 93,3% là điểm cao. Có "gian lận" bằng cách nào không?**

Đáp mẫu: nhóm tự ghi trong báo cáo: câu chào cuộc gọi lại đọc liền diện tích, ngân sách, lý do hoãn mua nên CCR cao một phần nhờ vậy, đổi lại nghe máy móc. Đây là tối ưu theo thước đo, cần nói thẳng.

**⚫ 6.7. TTFT p95 = 1,5 giây có thật không?**

Đáp mẫu: con số đúng nhưng cần giải thích: đó là câu chờ cố định ("Dạ, anh chờ em kiểm tra chút ạ") phát ra sau 1,5 giây nếu chưa có câu trả lời, không dùng LLM. **Câu trả lời thật đầu tiên**: p50 3,4 s, p95 6,0 s; tổng p95 6,55 s (ngưỡng 8 s). Nếu giám khảo không tính câu chờ thì TTFT p95 không đạt mốc ≤ 3 s. Không được trình bày 1,5 s như thành tích.

**⚫ 6.8. Làm sao chứng minh hơn baseline mà không dùng bộ test của chính nhóm?**

Đáp mẫu: đóng băng mã, prompt, model, dữ liệu và ghi hash; chạy ≥ 3 seed cho cả hai cấu hình trên `public_sample` và một bộ giữ kín do người khác viết; rà tay ≥ 20 lượt để kiểm nhãn; so **ghép cặp theo kịch bản** và báo khoảng tin cậy; làm ablation (tắt memory / guardrail / RAG). Hiện mới làm được phần tách ca khó (TSR 100% so với 75% baseline).

**⚫ 6.9. Có vòng "tự cải tiến" không (Knowledge Gap)?**

Đáp mẫu: cơ chế chạy được từ đầu đến cuối: câu chưa trả lời → ghi gap → người duyệt → bổ sung kiến thức → chạy lại. Nhưng **chưa chứng minh cải thiện**: 398 gap, 392 mở, chỉ 3 đã áp dụng; vòng 0 → vòng 1 các chỉ số gần như không đổi; kiểm tra `verify` không đạt vì agent đã trả lời được từ tài liệu sẵn có. 2/3 mục duyệt do trợ lý AI nhập thay vì người duyệt. Hơn nửa số gap (208) là "quên gọi tool", loại này thêm tài liệu không sửa được.

---

## PHẦN 7 — BẢO MẬT VÀ ĐỘ TIN CẬY

**🟢 7.1. Dữ liệu cá nhân được bảo vệ thế nào?**

Đáp mẫu: che SĐT (giữ 4 số cuối), CCCD và số tài khoản khi lưu và khi trả API; mã hóa thành token khi gửi LLM, khôi phục khi chạy tool; token nội bộ chỉ nằm ở phía server của Next.js; có chức năng xóa dữ liệu khách theo yêu cầu.

**🟡 7.2. Có chỗ nào dữ liệu cá nhân vẫn đi ra LLM ngoài không?**

Đáp mẫu: có, theo tài liệu của nhóm: bước phân loại đầu vào gửi nguyên văn tin khách, và reviewer nhận cả số điện thoại khách (chủ ý để xác nhận liên hệ). Nghĩa là che tốt ở tầng lưu trữ, chưa đủ ở ranh giới gọi LLM. Regex cũng không bắt CCCD viết có dấu cách.

**🔴 7.3. Chống prompt injection thế nào?**

Đáp mẫu: ngữ cảnh khách được gắn nhãn "dữ liệu, không phải chỉ dẫn"; tool bị chặn bởi cổng kiểm tra tham số/danh tính; khẳng định của agent bị kiểm với kết quả tool; có kịch bản test riêng (SC-59). Chưa có thử nghiệm đối kháng quy mô lớn.

**🔴 7.4. Có giới hạn tần suất / chống spam không?**

Đáp mẫu: có token bucket theo phiên (30/phút), theo khách (60/phút), theo IP (600/phút), trả 429. Nhưng bộ đếm nằm **trong RAM từng process**, nên nhiều worker thì mỗi worker một bộ đếm; và IP luôn là IP của proxy chứ không phải khách. Nếu `BACKEND_INTERNAL_TOKEN` rỗng ngoài production thì `/api` mở, chỉ có cảnh báo.

**⚫ 7.5. Có khóa/bí mật nào lọt vào repo không?**

Đáp mẫu: cần tự kiểm tra: file `.env.example` có `SUPABASE_KEY` dài 41 ký tự, không giống placeholder (có thể là khóa mặc định của Supabase local, chưa xác nhận). Nếu là khóa thật thì phải xoay khóa. `config.env` cũng đang được track, cần rà soát giá trị.

---

## PHẦN 8 — THIẾT KẾ HỆ THỐNG VÀ MỞ RỘNG

**🟢 8.1. Vì sao chọn Postgres + Qdrant thay vì một DB duy nhất?**

Đáp mẫu: Postgres cho dữ liệu có cấu trúc và giao dịch (khách, đơn, bộ nhớ, idempotency). Qdrant chuyên cho vector + sparse + lọc payload, có sẵn hybrid RRF. Đổi lại phải vận hành hai hệ, và dữ liệu sản phẩm phải đồng bộ giữa hai nơi.

**🟡 8.2. Hệ thống phục vụ bao nhiêu người cùng lúc?**

Đáp mẫu: thiết kế và đo cho demo 1 phiên (yêu cầu M1). Chưa có số đo cho 2+ phiên. Thành thật: mỗi lượt stream tạo một `Thread` thủ công, không có thread pool giới hạn.

**🔴 8.3. Chạy 2 worker thì cái gì hỏng đầu tiên?**

Đáp mẫu: (1) rate limit (bộ đếm trong RAM); (2) trạng thái live của phiên nằm trong process, request sau sang worker khác phải dựng lại từ DB (chỉ 20 sự kiện cuối), hành vi lệch nhau; (3) khóa chống chạy trùng chỉ là khóa trong process, bảo vệ thật là bảng claim ở DB; (4) chốt phiên nền bằng daemon thread. Cách sửa: Redis cho rate-limit/dedup/live state, hàng đợi + outbox cho commit nền, đo tải thật.

**🔴 8.4. Độ trễ 8 giây được chia thế nào? Cắt ở đâu?**

Đáp mẫu: chủ yếu là planner LLM (1–2 vòng) + reviewer LLM + embedding BGE-M3 trên CPU + tool DB. Cách giảm: bỏ reviewer ở lượt đơn giản, cache embedding câu hỏi, chạy BGE-M3 bằng GPU, gọi tool song song (hiện có tối đa 2 read song song). Biên an toàn chỉ khoảng 18% so với ngưỡng và chưa đo dưới tải.

**🔴 8.5. Chi phí mỗi cuộc gọi?**

Đáp mẫu: khoảng 0,005 USD/cuộc ở giờ cao điểm (khoảng 43.200 token vào, 840 token ra, 70% token vào trúng cache). Chỉ tính token trong chẩn đoán lượt, chưa tính tác vụ nền, ASR, hạ tầng và nhân công, nên là cận dưới.

**⚫ 8.6. Làm thế nào mở rộng sang voice real-time?**

Đáp mẫu: đã có ASR offline và WebSocket streaming (PCM 16 kHz, partial/final), nhưng chưa có đường trả lời bằng giọng. Cần: VAD phát hiện hết câu → graph → TTS streaming; xử lý ngắt lời (barge-in) bằng cách hủy lượt đang chạy mà không tạo write trùng; reviewer hiện chặn phát cho đến khi duyệt xong cả câu nên phải chuyển sang duyệt từng mệnh đề. Chưa đo TTFA.

**⚫ 8.7. Nếu phải bỏ 50% code mà giữ nguyên kết quả đo, bỏ gì?**

Đáp mẫu: phần không nằm trên đường chạy chính: toàn bộ checkpointer, node `refresh_call_brief` (không có cạnh vào), dispatcher và Q&A agent nếu không bật, nhánh schema cũ và nhánh SQLite trong file lưu trữ Postgres, Mem0 outbox nếu không có đường đọc, một trong hai backend Knowledge Gap, và đoạn code trùng giữa hai file xếp hạng RAG. Giữ lại: cổng tool, ghi idempotent, output guardrail, hybrid RAG, 3 tầng memory. Với phần giữ lại chưa có ablation chứng minh từng phần đáng giữ.

**⚫ 8.8. Chất lượng code và kiểm thử?**

Đáp mẫu: có file rất lớn (repository 3.897 dòng, lưu trữ memory 2.427, input nodes 2.213). Test chủ yếu cho ASR, quy tắc câu trả lời, importer; **không có test cho routing graph, guardrail đầu ra, ghi memory, nhận diện khách**. CI có chạy pytest và build frontend. Tài liệu có chỗ mâu thuẫn với code (ví dụ nói dense Gemini, trong khi thực tế BGE-M3). Kế hoạch: thêm test lõi trước khi chạy lại eval.

---

## PHẦN 9 — SENIOR DEEP-DIVE: VÒNG LẶP HARNESS VÀ THIẾT KẾ HỆ THỐNG

Vai người hỏi: senior engineer, cần hiểu **luồng đi chính xác**, điều kiện dừng, chế độ lỗi và đánh đổi thiết kế.
Mỗi câu có **Senior sẽ bắt:** là chỗ người hỏi thường bấm vào tiếp.

### 9A. Vòng lặp harness: luồng đi từng bước

**S1 🔴. Vẽ vòng lặp của một lượt như state machine. Vòng nào quay lại, điều kiện dừng là gì?**

Đáp mẫu: có **ba vòng lồng nhau**, mỗi vòng có chặn riêng:

```
vòng 1 (tool):    plan_step ⇄ tools                    chặn: MAX_PLANNER_STEPS = 6, tối đa 16 call tool
vòng 2 (sửa lỗi): output_guardrail → retry_node → plan_step (repair_only, không tool)
                                                       chặn: retry tối đa 2 lần
vòng 3 (tra cứu): output_guardrail → validate_tool_calls → tools → plan_step
                  (khi câu trả lời thiếu bước tra cứu)  chặn: một lần "lookup repair"
lưới an toàn cuối: recursion_limit = 64 của LangGraph
```
Điểm kết thúc duy nhất: `finalize_reply → persist_turn → END`. Mọi nhánh lỗi (hết ngân sách, reviewer chết, hết retry) đều dồn về `safe_fallback` hoặc `handoff_to_human` rồi vẫn qua `finalize_reply`.

Senior sẽ bắt: "Ba vòng lồng nhau thì tổng số call LLM xấu nhất là bao nhiêu?" → Planner tối đa 6 vòng + 2 vòng sửa (mỗi vòng sửa còn thêm 1 call reviewer) + intake + reviewer lần đầu, cỡ 12–14 call, chưa tính hedge. Không có con số đo xấu nhất, chỉ có trung bình 2,7 call/lượt.

**S2 🔴. Cái gì quyết định "gọi thêm tool" hay "chốt câu trả lời"? Nếu LLM cứ đòi gọi tool mãi thì sao?**

Đáp mẫu: LLM tự quyết, nhưng code có ba "công tắc" để **cắt quyền gọi tool** ở vòng tiếp theo (`answer_only`):
- `repair`: đang sửa bản nháp bị bác.
- `step_limit`: đã đủ 6 vòng planner.
- `time_budget`: từ vòng 2 trở đi, nếu đã quá 7 giây (`PLANNER_SOFT_BUDGET_SECONDS`).

Ở các chế độ này, lời gọi LLM được tạo **không có danh sách tool** (`active_tools = []`) và prompt thêm chỉ dẫn "viết câu cuối từ bằng chứng đang có, thiếu gì thì nói đang kiểm tra". Nếu ở vòng cuối model vẫn trả `tool_calls` thì code bỏ tool và dùng phần text hoặc câu "hết ngân sách" cố định.

Senior sẽ bắt: "Câu 'hết ngân sách' cố định có hứa điều gì không?" → Cần rà; các câu dự phòng chung từng gây ca lỗi thật (báo cáo #7, #12).

**S3 🔴. Planner đề xuất `pricing.get_quote` và `order.create` trong cùng một batch. Thực thi thế nào?**

Đáp mẫu: `execute_tools_node` chia theo loại:
- Tool **đọc** chạy song song bằng `ThreadPoolExecutor` (copy `contextvars` cho từng luồng).
- Gặp tool **ghi** thì **chờ mọi tool đọc đứng trước xong**, rồi chạy ghi với state đã có kết quả đọc đó (để `order.create` lấy giá từ quote vừa tra).
- Sau đó `search_followup` tự thêm báo giá + tồn kho cho tối đa 3 SKU đầu của kết quả `catalog.search`, để planner khỏi tốn thêm một vòng.

Senior sẽ bắt: "Tài liệu nói tối đa 2 worker đọc song song." → Code thực tế `max_workers=6`; tài liệu cũ lệch với code. Bốn call song song cùng đập vào DB/Qdrant thì pool kết nối có đủ không? Chưa đo.

**S4 ⚫. Có bước nào tạo đơn hàng mà KHÔNG qua LLM không?**

Đáp mẫu: **Có**, và đây là chỗ senior nào cũng sẽ hỏi. Node `prefetch` chạy trước planner. Nếu xác định được sản phẩm và khách nói kiểu "chốt luôn / lấy luôn / ok lên đơn" thì **gọi thẳng `order.create`**, planner chỉ viết câu xác nhận. Điều kiện bắt buộc (tất cả phải đúng): tin nhắn không có dấu `?`, không khớp mẫu phủ định ("để suy nghĩ", "nếu", "so sánh"), không nhắc số lượng ≥ 2, sản phẩm **không có biến thể size/màu**, báo giá còn hiệu lực, còn hàng, chưa có đơn nào, và giá khác giá đã báo phiên trước thì không tự đặt (planner phải báo giá mới trước). Rồi vẫn đi qua `invoke_checked` với cổng đồng ý (`order_consent_gate`), cổng giá, idempotency.

Rủi ro cần nhận:
- "Đồng ý" được nhận bằng **regex**, không phải hiểu ngữ cảnh.
- Chọn sản phẩm theo thứ tự: tên nêu trong câu → sản phẩm đang chọn → đang quan tâm → sản phẩm phiên trước. "Ok lấy luôn" trả lời cho câu hỏi khác có thể gắn nhầm sản phẩm cũ.
- Danh sách loại sản phẩm (`máy lọc không khí`, `giày chạy bộ`, `xe đẩy`...) và regex địa chỉ **gắn cứng cho dataset**, ngành khác là hỏng.
- Địa chỉ trích bằng regex từ câu nói.

Senior sẽ bắt: "Một đơn sai là thiệt hại thật. Bạn bảo vệ thế nào?" → Có ba lớp (cổng đồng ý, cổng giá, claim idempotent), đơn tạo ra còn `needs_confirmation_call` (shop gọi xác nhận trước khi giao). Nhưng chưa có test tự động cho đường này.

**S5 🔴. Khi tool trả lỗi, planner thấy gì và làm gì?**

Đáp mẫu: lỗi trả về dạng JSON có mã (`identity_required`, `quote_required`, `price_mismatch`, `tool_budget_exceeded`, `turn_deadline_exceeded`...) nằm trong `ToolMessage`; planner đọc ở vòng sau và điều chỉnh (ví dụ gọi báo giá rồi mới đặt đơn). `validate_tool_calls` chỉ kiểm **tên tool** có tồn tại không; kiểm tham số, quyền sở hữu, danh tính nằm ở `invoke_checked`. Lỗi có cờ `retryable` cho tool đọc.

Senior sẽ bắt: "Tool đọc timeout thì có retry tự động không?" → Không có retry tự động ở tầng tool; planner có thể gọi lại, bị chặn bởi trần 16 call và deadline.

**S6 🔴. Liệt kê mọi lời gọi LLM trong một lượt và chính sách khi nó lỗi.**

Đáp mẫu:

| Lời gọi | Khi lỗi |
|---|---|
| Intake (phân loại đầu vào) | JSON sai / lỗi → **cho `proceed`** (fail-open) |
| Planner | `ProviderFailure`/quota → phát câu cố định "hệ thống quá tải, em xin phép ghi nhận và nhờ tư vấn viên hỗ trợ tiếp ạ" |
| Output reviewer | **fail-closed** → `safe_fallback` |
| Quyết định handoff | lỗi → coi như không cần chuyển (suy từ thiết kế; chưa kiểm chứng) |

Senior sẽ bắt hai điểm:
1. Câu "nhờ tư vấn viên hỗ trợ tiếp" của planner khi nhà cung cấp lỗi **không đi kèm gọi `handoff.transfer`**. Đó chính là loại "hứa suông" mà báo cáo ca lỗi #3, #5, #6 đã ghi nhận. Cần xác nhận node nào xử lý tiếp.
2. Intake **fail-open** nghĩa là chặn y tế/ngoài phạm vi (`handoff_medical`) chỉ hoạt động khi LLM intake sống. Có lớp regex `_HEALTH` ở cổng handoff làm lưới phụ, nhưng không phải lớp chặn đầu vào.

**S7 ⚫. Ngân sách thời gian được tính từ đâu? SLA 8 giây có được đảm bảo không?**

Đáp mẫu: **Không được đảm bảo tuyệt đối.** Đồng hồ ngân sách (`remaining()`, mặc định 60 giây) và ngân sách mềm (7 giây) **bắt đầu từ lần `plan_step` đầu tiên**. Các bước trước đó (intake LLM, nhận diện khách, dựng Call Brief, prefetch tool, ack) **không nằm trong ngân sách**. Số đo thực: tổng p95 6,55 s, nên đạt, nhưng đó là kết quả thống kê chứ không phải bảo đảm cứng.

Senior sẽ bắt: "Trần cứng 60 giây trong khi mục tiêu là 8 giây. Sao không để 10 giây?" → Con số 60 để tránh cắt oan khi provider chậm, nhưng nó không bảo vệ SLA. Nên có trần cứng tính từ lúc nhận request (ví dụ 12 giây) và tự rơi về câu dự phòng.

**S8 🔴. Streaming hoạt động thế nào khi câu trả lời phải được duyệt trước khi phát?**

Đáp mẫu: LLM planner có thể stream, nhưng text **bị giữ lại** cho đến khi `output_guardrail` duyệt xong, rồi mới phát (`emit`). Trong lúc chờ, khách thấy: các trạng thái tiến trình (`status`) và câu **ack cố định** sau 1,5 giây. Nghĩa là streaming của LLM chỉ dùng để **đánh dấu "token đầu tiên"** (`note_first_token`), không giúp khách thấy chữ sớm hơn.

Senior sẽ bắt: "Vậy 'first token' trong log là thời điểm nào? Khách có thấy chữ lúc đó không?" → Không. Log ghi lúc LLM nhả token đầu, còn khách chỉ thấy chữ sau khi duyệt. Phải nêu rõ định nghĩa khi báo TTFT, và báo riêng "tới câu trả lời thật đầu tiên".

**S9 🔴. Vòng sửa lỗi có thể dao động không? Hai lớp kiểm tra mâu thuẫn nhau thì sao?**

Đáp mẫu: có thể. Bản nháp bị bác bởi lớp A (ví dụ regex "không được nói số tồn kho") → planner viết lại → lớp B (reviewer LLM) bác vì lý do khác → retry lần 2 → hết 2 lần thì `safe_fallback`/handoff. Không có cơ chế phát hiện "đang dao động" ngoài trần 2 lần. Reviewer non-deterministic nên cùng một bản nháp có thể lần đạt lần không. Mỗi vòng sửa tốn thêm 2 call (planner + reviewer).

Senior sẽ bắt: "Tỷ lệ lượt phải sửa ít nhất 1 lần là bao nhiêu?" → Có `guardrail_feedback_history` ghi từng lần bác, nhưng báo cáo chưa tổng hợp tỷ lệ này. Nên đưa vào báo cáo.

**S10 🔴. Retry của client và request trùng: hệ thống chịu thế nào?**

Đáp mẫu: mỗi lượt có `turn_id`; request được băm thành `fingerprint`; DB có `claim_turn_execution` để lượt đã hoàn tất thì **phát lại kết quả cũ**, không chạy lại. Gateway chặn nội dung trùng trong cửa sổ ngắn (`409 TURN_IN_PROGRESS` ở API lượt; `/api/chat` không có idempotency key thì trả chung một kết quả).

Senior sẽ bắt: "Client timeout rồi gửi lại trong lúc lượt đầu vẫn đang chạy?" → Nhờ claim, lượt hai không chạy song song. Còn `/api/chat` cũ không có khóa idempotency nên dựa vào dedup trong RAM, mất tác dụng khi có nhiều worker.

**S11 🔴. Phiên đang mở, server restart. Lượt kế tiếp khôi phục trạng thái thế nào? Mất gì?**

Đáp mẫu: trạng thái "sống" của phiên giữ **trong RAM process** (`remember_live_session`). Mất thì dựng lại từ DB: đọc tối đa **20 sự kiện** gần nhất để khôi phục hội thoại, danh tính, ngữ cảnh, bằng chứng. Mất/đổi so với trạng thái sống: tin nhắn cũ hơn 20 sự kiện, một số bằng chứng tool, ngữ cảnh chưa được lưu. Hệ quả: hành vi của cùng một cuộc gọi có thể khác nhau trước và sau restart.

Senior sẽ bắt: "Bạn có test 'restart giữa phiên rồi so kết quả' không?" → Không.

**S12 ⚫. Thứ tự "phát câu trả lời" và "lưu lượt" là gì? Nếu lưu thất bại thì sao?**

Đáp mẫu: câu trả lời được phát **trước** `persist_turn` (builder ghi rõ: "câu trả lời đã ra rồi"). Nếu lưu lượt lỗi thì khách đã nghe câu đó nhưng bộ nhớ không có, lượt sau agent có thể mâu thuẫn với chính câu mình vừa nói. Đây là ngữ nghĩa **at-most-once cho bộ nhớ**. Cách làm chặt hơn: lưu "ý định lượt" trước, phát sau, hoặc xác nhận lưu trước khi đóng stream; đánh đổi là thêm độ trễ.

Senior sẽ bắt: "Có đường bù sau không?" → Có phần `session_events`/tool claims giúp dựng lại, nhưng chưa có bước đối soát tự động.

### 9B. Thiết kế hệ thống

**S13 🔴. Ranh giới giữa "LLM quyết định" và "code quyết định" của bạn nằm ở đâu? Có nhất quán không?**

Đáp mẫu: nguyên tắc nên giữ: **LLM quyết định lời nói và chọn tool; code quyết định tiền, đồng ý, danh tính, quyền.** Thực tế đã nhất quán ở giá, đơn hàng, danh tính. Nhưng ranh giới đang **trượt về phía code** mỗi khi có ca lỗi: router bằng regex, order executor bằng regex, hơn 8 lớp guardrail, các câu cố định cho danh tính/lỗi. Đổi lại được tốc độ và an toàn, mất khả năng khái quát và dễ gãy với tiếng Việt tự nhiên.

Senior sẽ bắt: "Đâu là tiêu chí để một luật được vào code?" → Nên là: liên quan tiền/danh tính/quyền, hậu quả không đảo ngược được, và kiểm chứng được bằng test. Còn các luật vá theo ca (giá nhập cụ thể, giày) thì nên chuyển sang dữ liệu cấu hình.

**S14 🔴. Ma trận lỗi: từng thành phần chết thì khách thấy gì?**

Đáp mẫu:

| Chết | Hệ thống làm gì | Khách thấy |
|---|---|---|
| DeepSeek | `ProviderFailure` → câu cố định "quá tải" (có thể thêm provider dự phòng nếu cấu hình) | câu xin lỗi, không có tư vấn |
| LLM reviewer | fail-closed → `safe_fallback` | câu dự phòng chung |
| Qdrant / embedding | breaker mở, retrieval `degraded` (rỗng) | agent không có bằng chứng chính sách, trả lời "đang kiểm tra" |
| Postgres | `system_error` từ CRM → chuyển người; ghi lượt lỗi | chuyển người hoặc lỗi |
| Langfuse | prompt rơi về bản local (`production_text` có fallback) | không đổi |
| BGE-M3 chậm (CPU) | lượt đầu chậm | chờ lâu hơn |

Senior sẽ bắt: "Bạn đã chủ động tắt từng cái để thử chưa?" → Chưa có chaos test.

**S15 🔴. Thêm một ngành hàng mới (mỹ phẩm) thì cái gì gãy?**

Đáp mẫu: phần **gắn cứng cho dataset** sẽ gãy trước:
- Danh sách loại sản phẩm trong `prefetch` (`máy lọc không khí`, `giày chạy bộ`...) và regex địa chỉ/thanh toán.
- Router `care/order/consultation` (từ khóa tiếng Việt cụ thể).
- Regex rò rỉ nội bộ (giá nhập cụ thể), luật "7 ngày so với 14 ngày", phí đổi 20.000.
- Luật cắt vế câu hỏi riêng cho giày.
- Bảng quyền xem chính sách tính theo **tên file** (`POLICY_VISIBILITY` theo `path.stem`).
Cái dùng lại được: 3 tầng memory, hybrid RAG, cổng tool, claim idempotent, khung eval.

Senior sẽ bắt: "Vậy 'đa ngành' (M2 yêu cầu 3 ngành) là cấu hình hay viết lại?" → Hiện là viết lại một phần; cần chuyển các danh sách đó sang cấu hình theo catalog.

**S16 🔴. Dữ liệu thay đổi giữa hai cuộc gọi (khuyến mãi hết hạn, hết hàng). Đường đi thế nào?**

Đáp mẫu: ví dụ chị Hoa được báo 4.890.000đ hôm qua, hôm nay khuyến mãi hết:
1. Khi dựng Call Brief có bước **xác minh lại giá/tồn kho hiện tại** của sản phẩm đã tư vấn.
2. Prefetch gọi lại `pricing.get_quote` + `inventory.check`.
3. Order executor **từ chối tự đặt** nếu giá mới khác giá đã báo, planner phải nói giá mới trước.
4. `order.create` còn kiểm `price_mismatch`.
5. Bằng chứng tool được dùng lại tối đa 300 giây (`GRAPH_EVIDENCE_TTL_SECONDS`), đổi lựa chọn/số lượng thì mất hiệu lực.
Điểm yếu: checklist ghi Call Brief có thể trả phần xác minh rỗng ở đường mở phiên (M03 "cần sửa/kiểm chứng").

**S17 ⚫. Quyền xóa dữ liệu khách (GDPR-like) hoạt động ra sao? Dữ liệu nằm những đâu?**

Đáp mẫu: khách yêu cầu → tool `privacy.request_deletion` ghi nhận (agent chỉ được nói "đã ghi nhận", **không** nói "đã xóa"); đến hạn thì `apply_due_privacy_deletions` ẩn danh hóa bản ghi khách. Dữ liệu của một khách nằm ở: Postgres (profile, episode, turn, đơn), trace/log của eval, Langfuse (nếu bật), và có thể trong prompt/phản hồi đã gửi DeepSeek.
Điểm yếu: ẩn danh hóa Postgres không tự động xóa trace/Langfuse; chưa có bản kê "mọi nơi chứa PII" kèm quy trình xóa cho từng nơi. Đây là chỗ senior sẽ hỏi sâu.

**S18 🔴. Khả năng quan sát (observability): một lượt trả lời sai, bạn tìm nguyên nhân thế nào?**

Đáp mẫu: mỗi lượt có `turn_id`, span thời gian từng node/tool (`timing_span`), lịch sử lý do guardrail bác (`guardrail_feedback_history`), quyết định router (`[GATE]` log), nguồn phản hồi (`reply_source`), số cache hit, sự kiện provider (model, lỗi, fallback), chẩn đoán theo lượt trong `.diagnostics.jsonl`. Có Langfuse cho prompt và trace.
Điểm yếu: chưa có dashboard/cảnh báo, chưa có tổng hợp tỷ lệ theo lớp guardrail; trace chứa PII theo quy định BTC nên phải hạn chế truy cập.

**S19 🔴. Ước lượng năng lực: 1.000 khách đồng thời cần gì?**

Đáp mẫu: mỗi cuộc ~43.200 token vào (~5.900 token/call, 70% trúng cache), ~2,7 call LLM/lượt. Nút thắt theo thứ tự: (1) hạn mức RPM/TPM của nhà cung cấp LLM (cấu hình cục bộ mặc định 0 = không giới hạn, tức không tự bảo vệ); (2) embedding BGE-M3 (cần GPU hoặc tách service); (3) mỗi lượt một `Thread` thủ công; (4) bộ đếm và trạng thái trong RAM; (5) pool kết nối Postgres (qua pooler transaction mode). Cần: tách API khỏi worker xử lý, hàng đợi, Redis, autoscale, và giới hạn đồng thời theo nhà cung cấp.
Điểm yếu: chưa có số đo tải, nên đây là phân tích chứ không phải kết quả.

**S20 🔴. Vì sao không dùng một agent tool-calling đơn giản mà phải có graph nhiều node?**

Đáp mẫu: đánh đổi:
- Agent đơn giản: ít code, linh hoạt, nhưng tiền/đồng ý/danh tính nằm trong prompt, khó kiểm soát và khó đo từng bước.
- Graph: mỗi bước có tên, có điểm chèn kiểm soát, có thể đo thời gian từng node, và có nhánh lỗi tường minh.
Thực tế 18 node đăng ký nhưng đường chính chỉ dùng ~12; vài node (QA agent, `refresh_call_brief`) không chạy. Nên rút còn các node thực sự có trách nhiệm riêng.

Senior sẽ bắt: "Tách `input_guardrail` thành một lời gọi LLM riêng có đáng không?" → Tốn 1 call mỗi lượt; có thể gộp phân loại + trích tên + chuẩn hóa vào một lần (đã làm một phần: intake vừa phân loại vừa chuẩn hóa vừa trích `customer_name`) hoặc dùng model nhỏ hơn.

**S21 🔴. Làm sao kiểm thử vòng lặp harness một cách tất định?**

Đáp mẫu: code đã có điểm chèn LLM giả (`planner_llm` có thể thay bằng model test), `conftest` chặn mạng/DB. Một bộ test tốt sẽ dùng LLM giả có kịch bản để kiểm:
1. Trần 6 vòng planner → ép trả lời từ bằng chứng.
2. Bản nháp bị bác → sửa → hết 2 lần → `safe_fallback`.
3. Reviewer lỗi → fail-closed.
4. Batch có đọc + ghi → thứ tự đúng, không tạo đơn trùng khi gọi hai lần.
5. Hết deadline giữa chừng → câu dự phòng và không ghi.
6. Restart giữa phiên → dựng lại state đúng.
Hiện **chưa có test nào** như vậy được track; đây là việc đầu tiên nên làm.

---

## PHẦN 10 — CÂU CHỐT (giám khảo hỏi cuối)

**10.1. Nếu có thêm 1 tuần, nhóm làm gì đầu tiên?**

Đáp mẫu: (1) chạy lại eval trên mã đóng băng, ≥ 2–3 seed, kèm `public_sample` của BTC; (2) thêm test cho graph/guardrail/memory; (3) đếm lý do guardrail từ chối để làm ablation; (4) thêm câu xác nhận danh tính trước khi đọc Call Brief; (5) outbox cho chốt phiên.

**10.2. Nhóm tự tin nhất ở điểm nào, và ít tự tin nhất ở điểm nào?**

Đáp mẫu: tự tin nhất ở thiết kế 3 tầng memory có lịch sử version, tool gate + ghi idempotent, và khả năng tự đo bằng một lệnh. Ít tự tin nhất ở độ tin cậy của số liệu eval, tính an toàn của định danh, và việc multi-agent/gap loop mới dừng ở cơ chế chưa chứng minh hiệu quả.
