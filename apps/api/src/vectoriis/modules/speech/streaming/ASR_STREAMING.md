# ASR streaming (micro): cải thiện độ chính xác — tóm tắt

Tài liệu duy nhất cho đợt cải thiện ASR streaming của cuộc gọi khách hàng. Bản đầy đủ (task, review, báo cáo thí nghiệm E01–E08) nằm ngoài repo tại
`D:\Sudo\FinalProject\Testing\SC2026_asr_work\reports_full`, và các báo cáo chi tiết cũ có trong lịch sử git (commit `855b136`).

Phạm vi: chỉ giọng **khách** (`speaker=C`, `role_source=declared_customer_micro`), mỗi cuộc gọi một phiên ASR.

## 1. Đã đổi gì

| Thay đổi | Mô tả | File |
|---|---|---|
| **Tail 1 giây** | Thêm 1s im lặng vào luồng trước khi kết thúc; không tính vào thời lượng. Hết mất chữ cuối câu | `speech/streaming/recognizer.py` |
| **Final offline `d`** | Khi bấm Stop, chạy lại bằng model offline (int8, beam 4, đệm 0,2s mỗi đầu) cho audio ≤ 20s; dự phòng streaming | `speech/streaming/finalizer.py` (mới) |
| **Admission** | Tối đa 2 phiên; chỉ 1 final offline tại một thời điểm, không hàng đợi; không kịp ngân sách thì dùng streaming ngay | `finalizer.py`, `api/routers/transcriptions.py` |
| **Giới hạn phiên** | Idle 20s, audio 120s, wall 180s, thông điệp lỗi, gói sai định dạng trả lỗi rõ | `transcriptions.py` |
| **B1** | Ngày gọi lấy theo `Asia/Ho_Chi_Minh` (trước đây UTC làm lệch ngày 0–7h) | `speech/pipeline.py` |
| **B2** | Gửi lỗi/đóng socket an toàn, không ném lỗi phụ | `transcriptions.py` |
| **Thông báo** | Giao diện nhận `onNotice` cho giới hạn phiên; fallback thường chỉ ghi log | `use-streaming-asr.ts`, `conversation-pane.tsx` |
| **Cấu hình** | 11 biến `ASR_*` mới (mục 3) | `config.env` |

Giữ nguyên: `ScriptProcessor`, DSP mặc định, resampler, streaming beam 4 / threads 2 / chunk 85ms, QWEN và catalog.
Đã thử và **không** áp dụng: hotwords (không có lợi), AudioWorklet (chưa có bằng chứng tốt hơn), flush thêm audio sau Stop.

## 2. Kết quả đo

| Chỉ số | Trước (không tail) | Tail 1s (`a`) | Final offline (`d`) |
|---|---|---|---|
| WER giọng thật, 90 take hợp lệ | 17,3% | 17,3% | **10,6%** |
| Số đọc đúng (SĐT, giá, mã), 90 take | 77,4% | 77,4% | **91,9%** |
| S2 (28 clip): WER | 24,5% | 13,7% | **9,5%** |
| S2: tỉ lệ mất từ cuối câu | 96,4% | **0%** | 0% |

Thời gian từ khi server nhận Stop đến khi gửi kết quả cuối, đo trên stack thật (backend Compose, PostgreSQL, WebSocket TCP): **220 phiên, 0 phiên ≥ 1 giây**, p95 588ms, lớn nhất 747ms.
Với 1 cuộc: audio 5s, 15s, 20s đều dùng final offline (lớn nhất 655ms); audio > 20s dùng streaming ngay. Với 2 cuộc cùng Stop: chỉ một cuộc được offline, cuộc kia dùng streaming.

## 3. Cấu hình (`config.env`)

| Biến | Giá trị | Ý nghĩa |
|---|---|---|
| `ASR_FINAL_OFFLINE` | `1` | `0` = quay về streaming + tail (rollback) |
| `ASR_STREAM_TAIL_PAD_S` | `1.0` | Im lặng thêm trước khi kết thúc |
| `ASR_STREAM_MAX_SESSIONS` | `2` | Số phiên tối đa (code chặn ≤ 2) |
| `ASR_FINAL_MAX_CONCURRENCY` | `1` | Số job offline đồng thời (chỉ cho 1) |
| `ASR_FINAL_SHORT_MAX_S` | `20` | Chỉ audio ≤ giá trị này mới chạy offline |
| `ASR_FINAL_PADDING_S` | `0.2` | Đệm hai đầu cho offline |
| `ASR_FINAL_OFFLINE_THREADS` | `4` | Luồng của model offline |
| `ASR_FINAL_RAW_DEADLINE_MS` | `750` | Hạn chờ offline, chừa ~250ms cho hậu xử lý và mạng |
| `ASR_STREAM_IDLE_TIMEOUT_S` | `20` | Không có audio hợp lệ thì dừng |
| `ASR_STREAM_MAX_AUDIO_S` | `120` | Tối đa audio mỗi phiên |
| `ASR_STREAM_MAX_WALL_S` | `180` | Tối đa thời gian mỗi phiên |

Chỉ chạy **một process uvicorn** (quota phiên và slot offline tính theo process). Muốn nhiều worker phải có admission dùng chung.

## 4. Triển khai và vận hành

1. Build lại hoặc chạy backend với code mới (image cũ chưa có thay đổi này), rồi restart để nhận `config.env`.
2. Đặt token nội bộ cho WebSocket (hiện rỗng thì chạy chế độ development).
3. Thử bằng micro thật trên giao diện: câu ngắn có số điện thoại, và một lượt khoảng 25s (phải vẫn ra kết quả, dùng streaming).
4. Rollback: đặt `ASR_FINAL_OFFLINE=0` rồi restart (vẫn giữ tail, B1/B2 và giới hạn). RAM của model offline chỉ trả lại khi restart.

**Đọc log để biết lượt nói thật dài bao nhiêu** (sau vài ngày dùng), từ gốc repo:

```powershell
$script="D:\Sudo\FinalProject\Testing\SC2026_asr_work\testing\i1_integration\asr_log_summary.py"
docker compose logs --timestamps --since 72h --no-color backend | Select-String "asr_stream_final request_id=" | ForEach-Object { $_.Line } | python $script
```

In ra phân bố độ dài (≤5, 5–15, 15–20, 20–30, >30s), tỉ lệ `mode=d` so với `a`, các lý do fallback (`busy`, `budget`, `timeout`, `long_audio`), p95 `total_stop_ms` và số lần ≥ 1000ms.
Nếu lượt nói thực tế thường dài hơn 20s thì mới cần cân nhắc I-2 (mục 6).

## 5. Hạn chế đã biết

- Dữ liệu từ một người đọc, một micro laptop; một số mục đo bằng audio S1 cắt sẵn, không phải micro thật. Chưa đo thời gian hiển thị trên trình duyệt (click đến chữ hiện ra).
- Hậu xử lý đo ở điều kiện **không có QWEN** và catalog PostgreSQL cục bộ (p95 ~85–90ms). Nếu bật QWEN hoặc catalog đặt xa thì phải đo lại độ trễ.
- Khi hai cuộc cùng hoạt động, final offline với audio ~15s gần như bị tắt (hệ số an toàn 1,25 chưa được đo riêng); lượt nói trên 20s luôn dùng streaming (WER khoảng 17%).
- Chưa kiểm tra tải nhiều giờ (rò rỉ dài hạn), chưa đo cùng tải chat/RAG đồng thời.

## 6. Việc chưa làm

- **I-2** (chỉ làm nếu log thật cho thấy cần): cắt audio dài theo khoảng lặng và chạy offline trong lúc nói; watchdog phía giao diện; bỏ QWEN cho đường micro.
- Nhận diện SKU sản phẩm sau ASR chỉ đúng 4/12 câu có tên sản phẩm trên giọng thật, do danh sách tên gọi (alias) thiếu. Đây là việc riêng ngoài ASR streaming.
