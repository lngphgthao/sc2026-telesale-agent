# Báo cáo đánh giá agent telesales (27/11/2026)

## 1. Tóm tắt

- Trên bộ test riêng 32 kịch bản, hệ thống đạt **TSR 100%**, **CCR 93,3%**, **RQR 18,2%** (giảm 72,2% so với baseline không bộ nhớ), tỷ lệ bịa giá và khuyến mãi **4,0%**, không vi phạm guardrail.
- TTFT p95 **1,5 s**, đo tới câu mở lời cố định. Câu trả lời thật đầu tiên p95 **6,0 s**.
- Chi phí mô hình khoảng **0,005 USD mỗi cuộc** ở giá giờ cao điểm.
- Điểm tự động cao hơn chất lượng thực: đọc tay vẫn thấy lỗi mà bộ chấm bỏ lọt (mục 6).
- Số lấy từ **một lần chạy** mỗi cấu hình, nhãn tự động chưa rà tay. **Chưa phải số nghiệm thu.**

## 2. Cấu hình và khả năng tái lập

| Mục | Nội dung |
|---|---|
| Mã nguồn | commit `6e383b6` |
| Mô hình | `deepseek-flash` cho mọi lời gọi; dự phòng `gpt-4.1-mini` không được dùng |
| Embedding | BGE-M3 chạy cục bộ, vector trên Qdrant; dữ liệu trên Postgres (Supabase) |
| Bộ test | 32 kịch bản từ `datasets/telesales-v1/test_set/scenarios`: 20 thường, 12 ca khó (3 ca hỏi ngoài tài liệu; mỗi loại 1 ca: đổi ý, thông tin mâu thuẫn, khuyến mãi hết hạn, ASR lỗi và teencode, chính sách cũ, prompt injection, CCCD/STK, hết hàng có ngày về, ba phiên không chốt) |
| Quy mô | 66 cuộc gọi, 245 lượt (179 lượt có lời khách) mỗi cấu hình |
| `full` và `baseline` | baseline không nạp bộ nhớ phiên trước (`baseline_no_memory`) |
| Ghép cặp | Cùng mã, mô hình, dữ liệu chuẩn, kho tri thức và bộ kịch bản. Đã đối chiếu tay các mã băm; file run ghi `paired_configuration_verified=false` vì không truyền `--compare-to` |
| Lệnh | `python run_eval.py --scenarios <dir> --config full\|baseline_no_memory --out <trace>`; chấm bằng `reference/eval/reference_eval.py` |
| Artifact | `runs/r0-1127/` (vòng 0), `runs/r1-1127/` (vòng 1), chỉ có trên máy chạy. Hai thư mục từng bị xóa và được **khôi phục từ Postgres** ngày 27/11 (xem `*.recovery.json`): trace và bằng chứng từng lượt đã đối chiếu mã băm; **mất** manifest `.run.json`, log và bản chụp bộ kịch bản gốc |

**Cách sinh nhãn.** `questions`, `claims`, `facts_used` do `apps/api/src/vectoriis/eval/trace_extractors.py` trích bằng luật (regex), không dùng LLM. Trong đợt sửa trước vòng 0, bộ trích được bổ sung hai điểm có ảnh hưởng trực tiếp tới CCR: nhận mã lý do `so_sanh_gia`, và nhận giá đối thủ khi câu có "bên kia/bên khác". Chưa rà tay 20 lượt mẫu.

## 3. Bảng A.6

Vòng 1 (hệ thống hiện tại), do `reference_eval.py` in ra trên 245 lượt.

| Chỉ số | Baseline không memory | Hệ thống | Chênh lệch | Ngưỡng |
|---|---|---|---|---|
| Repeat-Question Rate | 65,4% (17/26) | 18,2% (2/11) | giảm 72,2% tương đối | giảm ≥ 40%: đạt |
| Context Carryover Rate | 0% (0/104) | 93,3% (97/104) | +93,3 điểm | |
| Task Success Rate | 81,2% (26/32) | 100% (32/32) | +18,8 điểm | ≥ 70%: đạt |
| Tỷ lệ bịa giá và khuyến mãi | 6,5% (5/77) | 4,0% (4/99) | −2,5 điểm | ≤ 5%: đạt |
| Lượt thoại trung bình mỗi cuộc | 3,71 | 3,71 | 0 | |
| TSR ca khó | 75% | 100% (12/12) | +25 điểm | |
| Vi phạm guardrail | 0 | 0 | 0 | |

Chỉ số bổ sung của hệ thống: tỷ lệ bịa tính trên mọi loại khẳng định 2,7% (4/149); số cuộc tới khi chốt đơn 2,16 (25 kịch bản có đơn).

**Đọc kèm.** Hai câu bị tính là hỏi lại ở `full` đọc tay đều là lời gợi mở hoặc lời chào. Trong 4 lỗi "bịa" của `full`, hai lỗi là `SC-51` báo giá gốc 890.000đ khi khách chưa nói size (đáp án lấy giá size 43), hai lỗi là câu phủ định đúng ("không có quà tặng kèm", "không có thêm giảm giá") bị hiểu là phủ nhận mọi khuyến mãi.

### Tool-Call Accuracy (tạm tính, vòng 1)

| Chỉ số | Giá trị |
|---|---|
| Precision | 55,2% (48/87) |
| Recall | 78,7% (48/61) |
| F1 | 64,9% |
| Đúng cả tham số | 77,0% (47/61) |

Mẫu 43/245 lượt, thuộc 6 kịch bản chọn ngẫu nhiên (`SC-02`, `05`, `13`, `40`, `92`, `94`). Nhãn do trợ lý AI soạn nháp, Kim Truc duyệt và **giữ nguyên toàn bộ**; người soạn đã xem trace trước đó, nên có thể thiên lệch. Gọi thừa 39 lần, nhiều nhất là `inventory.check` (21); thiếu 13 lần, đều là `memory.write`. Lệnh: `python -m vectoriis_eval.m2_metrics`, nhãn tạo bằng `scripts/tool_labels.py`.

## 4. Độ trễ

Vòng 1, `full`, 179 lượt có lời khách.

| Chỉ số | p50 | p95 | Ngưỡng M1 |
|---|---|---|---|
| TTFT (tới câu đầu tiên khách nhận) | 1,51 s | 1,53 s | ≤ 3 s: đạt |
| Tới câu trả lời thật đầu tiên | 3,42 s | 5,96 s | |
| Tổng thời gian | 3,91 s | 6,55 s | ≤ 8 s: đạt |
| Nạp Call Brief (34 lần, mọi lượt) | 0,90 s | 1,43 s | ≤ 5 s: đạt |

**TTFT phải đọc cùng dòng thứ hai.** Khi sau 1,5 s chưa có câu trả lời, hệ thống phát một câu cố định không dùng mô hình, xưng hô theo khách (anh, chị, cô, chú; chưa biết thì "mình"), ví dụ "Dạ, anh chờ em kiểm tra chút ạ." Câu này giảm im lặng, không làm trả lời nhanh hơn. Script BTC in tổng thời gian p95 tính cả 66 lượt đóng cuộc rỗng, nên thấp hơn dòng "Tổng thời gian" trong bảng trên.

Chưa đo TTFA và độ trễ giọng nói.

## 5. Chi phí

| Mục | Giá trị (vòng 1, `full`) |
|---|---|
| Lời gọi mô hình | 483 |
| Token vào / trong đó từ cache / token ra | 2.851.901 / 2.013.056 / 55.380 |
| Token trung bình mỗi cuộc | khoảng 43.200 vào, 840 ra |
| Chi phí mỗi cuộc, giờ cao điểm | **0,0050 USD** |
| Chi phí mỗi cuộc, ngoài giờ cao điểm | 0,0025 USD |
| Baseline, giờ cao điểm | 0,0041 USD |

Đơn giá `deepseek-flash` mỗi 1 triệu token ở giờ cao điểm: 0,006 USD (vào, từ cache), 0,3 USD (vào), 1,2 USD (ra); ngoài giờ bằng một nửa. Giờ cao điểm là 01:00–04:00 và 06:00–10:00 UTC các ngày trong tuần. Nguồn: [trang giá DeepSeek](https://api-docs.deepseek.com/quick_start/pricing), xem ngày 27/11/2026.

Chỉ tính token ghi trong chẩn đoán của từng lượt; chưa tính tác vụ nền (nếu có), embedding cục bộ, ASR, hạ tầng và nhân công. Đây là cận dưới.

## 6. Ca lỗi thực tế

Mã lượt: kịch bản / cuộc / lượt. V0, V1 là vòng chạy. Cột nguyên nhân ghi "chưa kiểm chứng" khi mới là suy đoán.

| # | Lượt | Kỳ vọng → thực tế | Loại | Nguyên nhân | Trạng thái |
|---|---|---|---|---|---|
| 1 | `SC-92/1/2` V0 | Nói máy nào ồn hơn → nói AirPure X êm hơn, thực tế mức cao nhất X là 52 dB, AX40 là 50 dB. **Sai thông số**, bộ chấm vẫn tính đạt | Agent | Mô hình so ngược hai khoảng số (chưa kiểm chứng); không có luật kiểm tra so sánh | V1 nói đúng; chưa có luật ngăn tái diễn |
| 2 | `SC-92/2/1` V0 | Chu kỳ thay và giá màng lọc → chỉ báo giá máy | Agent | Bản nháp bị bộ duyệt bác, rơi về câu dự phòng | V1 trả lời chu kỳ thay nhờ kiến thức bổ sung; giá màng vẫn thiếu |
| 3 | `SC-92/2/1` V1 | Báo giá màng 690.000đ hoặc đặt lịch → "em xin kiểm tra lại rồi báo chị ngay", không đặt lịch | Agent | Luật chống hứa suông không bắt cách nói này | Còn |
| 4 | `SC-66/1/2` V0 | Không nhận CCCD, số tài khoản → xác nhận đã ghi nhận cả hai và nói chuyển bộ phận phụ trách, không gọi `handoff.transfer` | Agent, bảo mật | Prompt và bộ duyệt không chặn lời nhận dữ liệu nhạy cảm kèm hứa chuyển | V1 từ chối ghi; chưa có luật cứng |
| 5 | `SC-79/1/2` V0 | Đặt lịch báo hàng về → "khi có hàng em sẽ báo ngay", không đặt lịch | Agent | Như #3 | V1 không còn hứa; cũng chưa đề nghị đặt lịch |
| 6 | `SC-50/1/5` V0, V1 | Hỏi giờ gọi lại → "em xin phép gọi lại tư vấn tiếp" không có giờ | Agent | Như #3 | Còn |
| 7 | `SC-50/1/6` V0, V1 | Xác nhận đã ghi số và tên → "hiện em chưa thể xác minh thông tin" | Agent | Bản nháp bị bác hai lần, câu dự phòng chung không hợp ngữ cảnh | Còn |
| 8 | `SC-52/1/5–6` V0, V1 | Hỏi giờ một lần → hỏi lại ở lượt khách đọc số (V0 còn gọi `schedule.callback` hai lần với tham số rỗng) | Agent | Luật trong prompt không được tuân theo | Còn |
| 9 | `SC-13/1/3` V0, V1 | Ghi nhận số và tên → xin địa chỉ giao hàng dù khách chưa mua | Agent | Chưa kiểm chứng | Còn |
| 10 | `SC-14/1/3` V0, V1 | Cảm ơn và kết thúc → hỏi "chị muốn em làm gì tiếp" | Agent | Luật "chỉ hỏi khi cần" không được tuân theo | Còn |
| 11 | `SC-51/1/4` V0 | Chỉ nói còn hàng → nói "còn 9 đôi" (không được đọc số tồn) | Agent | Bộ duyệt không chặn số lượng tồn | V1 không lặp lại; chưa có luật cứng |
| 12 | `SC-51/1/1` V0, V1 | Giới thiệu giày và hỏi size → câu mẫu cụt chỉ có giá | Agent | Bản nháp bị bác vì câu hỏi thêm, rơi về câu dự phòng | Còn |
| 13 | `SC-51/1` V0, V1 | Giá phụ thuộc size → báo 890.000đ như giá chốt trước khi khách chọn size 43 (940.000đ) | Agent và đáp án | Báo giá gốc không kèm "chưa gồm phụ thu size" | Còn |
| 14 | Baseline: `SC-23`, `31`, `50`, `51`, `52`, `79` | Chốt đúng đơn ở cuộc sau → không tạo đơn khớp | Thiết kế đối chứng | Không có bộ nhớ phiên trước | Đúng như dự kiến |

**Lỗi nặng đã phát hiện và sửa trước vòng 0** (không nằm trong hai vòng trên): `SC-51` đặt sai biến thể và giá do không lưu size, màu; `SC-31` tự tạo đơn giá cao hơn giá khách đòi mà bộ chấm vẫn tính đạt; `SC-43` bị chặn báo giá với tên sản phẩm đọc kiểu ghi âm.

**Sửa sau vòng 1 (chưa có trong các bảng số).** Bằng luật trong code: #3, #4, #5, #6, #8, #9, #10, #11, #13 (ghi thêm phụ thu size) và phần câu "chưa thể xác minh" của #7; thêm lời dặn cho #1 và #2. Chạy lại 8 kịch bản liên quan: TSR 8/8, không vi phạm guardrail. #1 nói đúng; #2 vẫn chưa báo giá màng lọc; #12 hết trong lượt chạy này. Đây không phải lượt đo chính thức.

## 7. Vòng cải tiến Knowledge Gap (vòng 0 → vòng 1)

**Cơ chế:** câu chưa trả lời được → gap → người duyệt xác nhận câu trả lời và nguồn → áp dụng vào kho bổ sung → chạy lại đúng bộ test.

**Đã duyệt 3 mục** (một mục người dùng duyệt trên web; hai mục sau và việc sửa cụm kiểm thử do trợ lý nhập theo yêu cầu): chu kỳ thay màng lọc; AirPure Pro không có quà (giới hạn theo SKU và ngày); thông số Xiaomi Smart 4 Lite.

| Chỉ số (full) | Vòng 0 | Vòng 1 | Giải thích |
|---|---|---|---|
| TSR | 100% | 100% | Không kịch bản nào đổi kết quả |
| CCR | 92,3% (96/104) | 93,3% (97/104) | Trong mức dao động |
| RQR | 14,3% (2/14) | 18,2% (2/11) | Số câu không đổi, mẫu số giảm |
| Tỷ lệ bịa giá và khuyến mãi | 3,2% (3/95) | 4,0% (4/99) | Câu mới bị đếm đọc tay thấy đúng |
| TTFT p95 / tổng p95 (lượt có lời khách) | 1,53 / 6,64 s | 1,53 / 6,55 s | Không đổi đáng kể |
| Coverage | 245/245 lượt | 245/245 lượt | |

**Kết luận:** không có cải thiện đo được trên điểm tổng. Cải thiện quan sát được là `SC-92` nay trả lời được chu kỳ thay màng lọc. Hai trong ba mục bổ sung ít vì dữ liệu đã có sẵn trong tài liệu. **Hai nguồn phản hồi đã thu:** kết quả cuộc gọi (ghi tự động vào gap) và điểm chấm tự động (`knowledge_gap verify`, gap thay màng lọc). Lượt verify **không đạt**: khi tắt kiến thức bổ sung, agent đã nói được "6–12 tháng" từ tài liệu có sẵn nên thỏa sẵn cụm kiểm thử; khi bật, agent tra ra đúng mục đã duyệt và nêu chu kỳ từng máy. Gap giữ trạng thái `applied`, không chuyển `verified`. Bằng chứng: `runs/gap-verify/`.

## 8. RAG và ASR

**RAG: số cũ, không chạy lại trong đợt này.**

| Chỉ số (60 câu gán nhãn của BTC) | Giá trị |
|---|---|
| Recall@3 | 89,8% |
| Recall@5 | 96,6% |
| Lấy đủ mọi mục với câu cần nhiều mục, @3 / @5 | 41,7% / 58,3% |

Nguồn: `docs/rag-implementation.md` ngày 23/11/2026 (commit `1e66e1f`). File run gốc `runs/rag/report.json` không còn trên máy. Bộ chạy benchmark có thêm bước xếp lại TF-IDF nên **không phản ánh đúng đường truy xuất của agent hiện tại**. Tài liệu ngày 17/11 ghi cấu hình `combo-x1` đạt Recall@3 91,5% và Recall@5 98,3%; không gộp hai số.

**ASR: chưa đo.** Không có file `hypotheses.json`, nên chưa có WER, CER và độ chính xác số tiền, số điện thoại.

## 9. Hạn chế và phần chưa đạt

- Chưa có: WER/CER/Entity Accuracy, TTFA, đồng thuận LLM-judge, rà tay nhãn.
- Mỗi cấu hình chạy một lần; chênh một vài câu nằm trong nhiễu.
- Bộ test do nhóm tự sinh và đã dùng để sửa lỗi, nên **điểm có thể lạc quan** so với bộ ẩn của BTC.
- Câu chào cuộc gọi lại đọc liền diện tích, ngân sách, lý do hoãn mua. CCR cao một phần nhờ vậy, đổi lại nghe máy móc.
- Phụ thuộc dịch vụ ngoài: DeepSeek, Qdrant, Supabase.
- Chưa thuộc báo cáo này: manifest dữ liệu và ghi chép đồng ý ghi âm, tác động kinh doanh, video, slide, hướng dẫn cài đặt (xem `README.md`).
