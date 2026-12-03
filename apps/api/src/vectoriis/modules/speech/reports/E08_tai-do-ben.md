# E08 – Tải và độ bền

- **Trạng thái:** xong, chờ review; chỉ phòng thử nghiệm.
- **Ngày:** 2026-12-02 · **Người thực hiện:** Codex.
- **Commit:** `4eb1d140df606c101263568b13b4f5e821778e1e` · **Máy:** 12th Gen Intel(R) Core(TM) i5-12450HX, Docker Linux/WSL2, 12 logical CPU, image sc2026-api:gpu, provider CPU.
- **Giả thuyết:** recognizer dùng chung không trộn stream; đánh đổi tải partial/final và semaphore offline.

## Kết luận

1062/1062 kết quả song song khớp tuần tự: current, a (tail1s), d (offline pad0,2s), mỗi mode trên118 clip ở N2/4/8. Bộ đo đúng nhịp thực hoàn tất36 wave chính,135 phiên, N1/2/4/8 ×5/15/30s ×K1/2/4, thêm2 wave xác nhận30s. Đề xuất **N=1, K=1** khi ưu tiên final d≤1s cho audio≤30s; ba lần30s tại cấu hình này: **0.7147/0.8376/0.8185s**. Có cấu hình qua ngưỡng mẫu sau xác nhận (final p95≤1s, phản hồi chunk p95≤85ms): **có**. Đây là đề xuất thử nghiệm trên một máy, không phải SLA. RSS sau50 ngắt tăng 0.188MiB; Python session còn sống0/50, chưa có bằng chứng rò rỉ tăng không giới hạn. B1/B2 đều tái hiện, mô tả riêng trong B1B2_loi-da-biet.md.

## Cấu hình và dữ liệu

StreamingSession/load_recognizer thật, cache recognizer chung, mỗi phiên một consumer thread và stream riêng; beam4/threads2/chunk1360mẫu (85ms)/tail1s. current chỉ dùng ở gate A, không padding; a bổ sung tail trong harness bằng accept zeros rồi finish, không sửa lớp sản phẩm. d recognizer chung int8 beam4/threads4, stream offline riêng, pad3200mẫu mỗi đầu. Tất cả model đã nạp; warmup1s trước B, không bao gồm model load vào latency. Mỗi cell B trong tiến trình mới, không mang ONNX arena cell trước; không phải đề xuất kiến trúc worker hủy được.

A dùng đủ90 S3 hợp lệ theo danh sách người dùng và28 S2 (118 clip), không dùng10 take đã xác nhận sai. B/C dùng audio timing E05 trong data/timing:5/15/30s prefix D01;120s nối D01–D04. Đây là audio chỉ đo thời gian, không chấm WER/GT và không sửa câu mẫu. provenance.json giữ nguồn/hash. Một giọng S3/micro laptop; dữ liệu tải B không đại diện mọi nội dung giọng thật.

## Phương pháp thời gian và tài nguyên

Producer riêng cho mỗi phiên đưa PCM vào queue RAM theo absolute clock85ms, độc lập thời gian decode. Consumer tuần tự gọi accept như handler. Đo từ enqueue (send giả lập) đến text return, gồm hàng đợi; chỉ changed=true mới tương ứng partial hiển thị router. Stop đặt cùng mốc t0+độ dài, không đợi decode bắt kịp. Bảng chính đo từ mốc Stop dự kiến chung, bao gồm cả OS scheduling lag của producer, nên bảo thủ hơn mốc enqueue thực. B_summary.json bổ sung actual_stop_proxy_* bằng mốc enqueue gói cuối (Stop được xếp ngay sau đó), cùng stop_enqueue_lag_s để tách sai số mốc; không gọi đây là timestamp click/mạng thật. Stop→streaming gồm backlog và tail1s; sau đó vào semaphore K và decode d; Stop→offline gồm cả streaming fallback, queue K, decode. CPU streaming-final của các phiên có thể chồng offline của phiên khác.

Không qua TCP, trình duyệt, auth, finalize_segments/catalog/Qwen trong phép đo B; đây là raw ASR latency ở transport RAM, không phải server end-to-end. Shared queue RAM không áp dụng giới hạn buffer/backpressure mới cho sản phẩm. Gói được timestamp thực, giữ schedule_lag và server_queue riêng để không che trễ bằng đồng hồ dự kiến.

CPU lấy process_time/wall,100%=một core; sampler50ms có peak có thể bỏ sót xung ngắn. RSS sampled và lifetime peak getrusage (Linux KiB→MiB) gồm Python, online/offline, buffer và arena, không phải riêng weights. Cgroup Docker giới hạn4GiB, MemorySwap=4GiB (không thêm swap), CPU không quota. Docker Desktop thực tế12CPU/6092890112byte (~5,67GiB); compose.yaml không đặt mem_limit/cpus/resources limits. Máy còn db/rest/supabase/qdrant, tải nền đã ghi docker_stats_start.txt; không nạp BGE-M3/RAG/backend đầy đủ. Không đổi cấu hình Docker hay dừng dịch vụ nền.

Percentile nearest-rank; mỗi cell chỉ1 wave vàN final, nên final p95=max khiN≤8. Không gộp các phiên đồng thời thành lần lặp độc lập để khẳng định độ tin cậy SLA. Phản hồi partial có nhiều sample chunk, các sample vẫn tương quan.

## A – Đúng đắn đồng thời

| Mode | N | Clip so | Khớp | Lệch | Peak RSS MiB |
|---|---|---|---|---|---|
| current | 2 | 118 | 118 | 0 | 319.0 |
| current | 4 | 118 | 118 | 0 | 337.5 |
| current | 8 | 118 | 118 | 0 | 390.3 |
| a | 2 | 118 | 118 | 0 | 392.1 |
| a | 4 | 118 | 118 | 0 | 393.4 |
| a | 8 | 118 | 118 | 0 | 398.1 |
| d | 2 | 118 | 118 | 0 | 619.0 |
| d | 4 | 118 | 118 | 0 | 745.8 |
| d | 8 | 118 | 118 | 0 | 1021.0 |

Gate qua trước tải. StreamingSession thực sự trỏ cùng object recognizer, không tạo model riêng theo thread. Offline cũng chung một object và tạo stream riêng. B so thêm text cùng audio với N1/K1: 0 khác biệt. Không suy đây là bảo đảm thread-safety cho mọi phiên bản/backend.

## B – Tải phát theo thời gian thực

Giây; bảng đầy đủ36 cell. Partial là phản hồi mọi chunk, streaming/offline final là p95 (cũng max trong mỗi wave).

| N | Audio s | K | Partial median | p95 | max | Stream final p95 | Offline final p95 | Queue K p95 | Final>1s | RSS peak sample / lifetime MiB | CPU mean% / peak% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5 | 1 | 0.0004 | 0.0281 | 0.0378 | 0.0436 | 0.1460 | 0.0000 | 0 | 311.6 / 310.7 | 304.4 / 1249.3 |
| 1 | 5 | 2 | 0.0005 | 0.0267 | 0.0324 | 0.0459 | 0.1486 | 0.0000 | 0 | 312.6 / 311.7 | 292.4 / 1236.3 |
| 1 | 5 | 4 | 0.0005 | 0.0251 | 0.0376 | 0.0490 | 0.1506 | 0.0000 | 0 | 312.1 / 311.0 | 308.3 / 1235.4 |
| 2 | 5 | 1 | 0.0006 | 0.0294 | 0.0340 | 0.0648 | 0.2997 | 0.0951 | 0 | 356.7 / 355.8 | 317.1 / 1235.5 |
| 2 | 5 | 2 | 0.0006 | 0.0311 | 0.0344 | 0.0569 | 0.1909 | 0.0000 | 0 | 344.8 / 343.9 | 307.9 / 1235.6 |
| 2 | 5 | 4 | 0.0006 | 0.0302 | 0.0362 | 0.0646 | 0.2204 | 0.0000 | 0 | 343.2 / 342.0 | 308.5 / 1235.6 |
| 4 | 5 | 1 | 0.0011 | 0.0515 | 0.0716 | 0.0818 | 0.6866 | 0.5141 | 0 | 375.3 / 374.8 | 402.0 / 1237.3 |
| 4 | 5 | 2 | 0.0011 | 0.0441 | 0.0740 | 0.0862 | 0.6883 | 0.3423 | 0 | 426.4 / 425.8 | 415.4 / 1237.9 |
| 4 | 5 | 4 | 0.0010 | 0.0606 | 0.0677 | 0.0865 | 0.3424 | 0.0000 | 0 | 420.2 / 419.3 | 369.8 / 1266.9 |
| 8 | 5 | 1 | 0.0022 | 0.0665 | 0.1161 | 0.1673 | 1.3879 | 1.1001 | 4 | 415.1 / 414.2 | 516.8 / 1245.1 |
| 8 | 5 | 2 | 0.0020 | 0.0768 | 0.1153 | 0.1486 | 0.9191 | 0.6546 | 0 | 465.0 / 464.4 | 489.6 / 1237.6 |
| 8 | 5 | 4 | 0.0019 | 0.0676 | 0.0799 | 0.1610 | 0.7381 | 0.2617 | 0 | 537.9 / 537.3 | 484.2 / 1229.5 |
| 1 | 15 | 1 | 0.0004 | 0.0263 | 0.0309 | 0.0257 | 0.3376 | 0.0000 | 0 | 397.4 / 396.6 | 248.5 / 1255.5 |
| 1 | 15 | 2 | 0.0004 | 0.0270 | 0.0303 | 0.0242 | 0.2980 | 0.0000 | 0 | 396.3 / 395.6 | 243.9 / 1238.2 |
| 1 | 15 | 4 | 0.0004 | 0.0269 | 0.0365 | 0.0252 | 0.3489 | 0.0000 | 0 | 396.5 / 395.6 | 246.7 / 1234.3 |
| 2 | 15 | 1 | 0.0006 | 0.0297 | 0.0390 | 0.0296 | 0.7018 | 0.3007 | 0 | 506.8 / 505.8 | 265.8 / 1235.8 |
| 2 | 15 | 2 | 0.0007 | 0.0316 | 0.0647 | 0.0293 | 0.4911 | 0.0000 | 0 | 521.3 / 520.3 | 260.4 / 1242.4 |
| 2 | 15 | 4 | 0.0007 | 0.0403 | 0.0532 | 0.0303 | 0.4561 | 0.0000 | 0 | 522.6 / 521.7 | 261.2 / 1260.1 |
| 4 | 15 | 1 | 0.0011 | 0.0519 | 0.0740 | 0.0487 | 1.4728 | 1.1010 | 2 | 533.0 / 532.3 | 329.1 / 1233.9 |
| 4 | 15 | 2 | 0.0011 | 0.0501 | 0.0723 | 0.0660 | 1.0578 | 0.5185 | 2 | 637.1 / 636.5 | 323.3 / 1249.3 |
| 4 | 15 | 4 | 0.0011 | 0.0526 | 0.0635 | 0.0566 | 0.8179 | 0.0001 | 0 | 711.2 / 710.2 | 304.6 / 1232.7 |
| 8 | 15 | 1 | 0.0019 | 0.0640 | 0.0874 | 0.0754 | 2.4578 | 2.0992 | 5 | 585.8 / 584.5 | 401.7 / 1236.8 |
| 8 | 15 | 2 | 0.0018 | 0.0636 | 0.0934 | 0.0800 | 1.9599 | 1.4664 | 6 | 702.0 / 701.0 | 398.3 / 1257.5 |
| 8 | 15 | 4 | 0.0017 | 0.0631 | 0.0913 | 0.1034 | 1.7152 | 0.7358 | 4 | 914.2 / 913.3 | 387.6 / 1240.4 |
| 1 | 30 | 1 | 0.0004 | 0.0270 | 0.0570 | 0.0447 | 0.7147 | 0.0000 | 0 | 604.7 / 603.9 | 233.9 / 1235.6 |
| 1 | 30 | 1 | 0.0004 | 0.0283 | 0.0400 | 0.0471 | 0.8376 | 0.0000 | 0 | 604.4 / 603.7 | 243.7 / 1236.5 |
| 1 | 30 | 1 | 0.0005 | 0.0289 | 0.0723 | 0.0498 | 0.8185 | 0.0001 | 0 | 605.2 / 604.2 | 238.7 / 1244.3 |
| 1 | 30 | 2 | 0.0004 | 0.0276 | 0.0632 | 0.0543 | 1.0228 | 0.0000 | 1 | 605.2 / 604.1 | 238.3 / 1236.8 |
| 1 | 30 | 4 | 0.0005 | 0.0320 | 0.0662 | 0.0468 | 0.9332 | 0.0000 | 0 | 604.8 / 603.9 | 245.5 / 1232.2 |
| 2 | 30 | 1 | 0.0007 | 0.0357 | 0.1119 | 0.0557 | 1.6915 | 0.9125 | 1 | 738.5 / 737.6 | 258.1 / 1233.0 |
| 2 | 30 | 2 | 0.0006 | 0.0410 | 0.0654 | 0.0828 | 1.3888 | 0.0000 | 2 | 754.1 / 752.9 | 260.9 / 1234.4 |
| 2 | 30 | 4 | 0.0007 | 0.0386 | 0.0582 | 0.0559 | 1.3944 | 0.0000 | 2 | 848.7 / 847.5 | 255.9 / 1261.2 |
| 4 | 30 | 1 | 0.0011 | 0.0494 | 0.0647 | 0.0911 | 3.0514 | 2.2811 | 3 | 765.2 / 764.2 | 310.0 / 1238.8 |
| 4 | 30 | 2 | 0.0011 | 0.0535 | 0.0702 | 0.1096 | 2.6782 | 1.2560 | 4 | 988.6 / 987.8 | 297.7 / 1257.3 |
| 4 | 30 | 4 | 0.0011 | 0.0552 | 0.0803 | 0.1134 | 2.4664 | 0.0000 | 4 | 1095.9 / 1094.9 | 302.6 / 1248.1 |
| 8 | 30 | 1 | 0.0020 | 0.0683 | 0.0945 | 0.1749 | 6.1086 | 5.2201 | 7 | 824.5 / 823.7 | 401.9 / 1258.7 |
| 8 | 30 | 2 | 0.0019 | 0.0670 | 0.0972 | 0.1708 | 5.4833 | 3.9044 | 8 | 1087.8 / 1086.9 | 388.4 / 1256.5 |
| 8 | 30 | 4 | 0.0020 | 0.0713 | 0.0917 | 0.1963 | 5.3750 | 2.7746 | 8 | 1520.8 / 1520.0 | 400.3 / 1239.4 |

Bảng gồm ma trận và các wave xác nhận; nếu N/audio/K lặp lại thì theo thứ tự repeat1/2/3, có khóa repeat trong JSON. Lặp30s ở cấu hình tạm chọn và N1/K1 vì quan sát N1/K2=1,023s so N1/K1=0,715s dù cùng mức song song thực tế1; không loại lượt chậm khỏi quyết định.

| N | K | Repeat | Final30s p95 | Peak lifetime MiB |
|---|---|---|---|---|
| 1 | 1 | 1 | 0.7147 | 603.9 |
| 1 | 1 | 2 | 0.8376 | 603.7 |
| 1 | 1 | 3 | 0.8185 | 604.2 |

RTF service offline (=thời gian trong semaphore/audio_s), và RTF processing streaming (=tổng thời gian accept thực + tail/finish, bỏ queue/nhịp phát, chia audio_s) được lưu trong B_summary.json, median/p95/max. Đây là wall processing dưới cạnh tranh CPU, không phải CPU-time RTF hoặc tổng wall/audio≈1 của replay thời gian thực.

### Partial hiển thị, T_first, nhịp phát và hàng đợi theo N

Gộp toàn bộ cell cùng N (có đủ K/độ dài và wave xác nhận, không chỉ chọn cell tốt). T_first tính từ đầu phiên tới partial không rỗng/đổi đầu tiên, gồm nội dung/nhịp audio, không phải thời gian decode một chunk.

| N | Changed partial n | median s | p95 s | max s | T_first p95 s | Server queue p95 s | Send lag p95 s | Send lag max s |
|---|---|---|---|---|---|---|---|---|
| 1 | 291 | 0.0267 | 0.0378 | 0.0723 | 0.8881 | 0.0002 | 0.0004 | 0.0048 |
| 2 | 414 | 0.0322 | 0.0536 | 0.1119 | 0.9053 | 0.0005 | 0.0007 | 0.0048 |
| 4 | 828 | 0.0503 | 0.0646 | 0.0803 | 0.9235 | 0.0010 | 0.0012 | 0.0041 |
| 8 | 1656 | 0.0652 | 0.0830 | 0.1161 | 0.9609 | 0.0019 | 0.0022 | 0.0190 |

K nhỏ giảm công việc offline đồng thời/RAM nhưng các phiên sau chờ semaphore; K lớn giảm chờ ở một số wave nhưng tăng cạnh tranh CPU và không bảo đảm final nhanh hơn. Chỉ chọn cấu hình qua mọi độ dài; không chọn riêng một cell5s. Dữ liệu từng lane giữ offline_service_s riêng khỏi queue và tổng Stop→final.

## C – Độ bền

### 50 lần ngắt giữa chừng

5 warmup, sau đó50 handler thật nhận1s audio rồi disconnect không Stop, cùng event loop. RSS trước/sau **279.578/279.766MiB**, tăng **0.188MiB**; peak 279.766MiB; lỗi thoát handler 0; weakref Python session còn sống 0.

| Sau phiên | RSS MiB | Python session còn sống |
|---|---|---|
| 1 | 279.605 | 0 |
| 10 | 279.609 | 0 |
| 20 | 279.621 | 0 |
| 30 | 279.625 | 0 |
| 40 | 279.637 | 0 |
| 50 | 279.645 | 0 |

RSS không nhất thiết trở về ban đầu vì allocator/model cache. Weakref chứng minh wrapper session được thu hồi, không chứng minh mọi native allocation đã free.50 lượt với1s audio chưa đủ kết luận không rò rỉ dài hạn; giữ trace từng lượt, không gọi chênh RSS nhỏ là leak.

### Gửi dồn, gửi chậm

| Pattern | Audio s | Producer span s | Tổng wall s (gồm idle2s) | Finish sau idle s | Peak RSS MiB |
|---|---|---|---|---|---|
| burst_0_1s | 5.0 | 0.0976 | 2.2491 | 0.0496 | 280.7 |
| slow_1s_per_chunk | 5.0 | 57.9995 | 60.0531 | 0.0518 | 281.0 |

Producer gửi5s trong khoảng0,1s hoặc mỗi gói cách1s; consumer chạy recognizer thật. Mỗi pattern im lặng2s trước finish, final text trùng5s baseline cùng nội dung/tail; router hiện không có idle timeout hay pacing/rate limit. Burst queue RAM giữ dữ liệu chờ decode; không thể suy giới hạn WebSocket/network buffer từ phép đo này.

### Gói sai định dạng, router thật/socket giả

| Gói | Response types | Close code | Lỗi thoát |
|---|---|---|---|
| odd_length | ready,error | [1011] | None |
| nan | ready,error | [1011] | None |
| oversize | ready | [1009] | None |
| empty | ready,error | [1011] | None |

Lẻ byte/NaN/empty bị ValueError ở StreamingSession.accept rồi nhánh generic gửi error/close1011; >64000byte bị router close1009 trước accept. Những socket này còn mở nên generic error gửi được; trường hợp đã đóng được kiểm riêng B2. Không có crash tiến trình trong các ca này.

### Phiên120s

Phát120s đúng nhịp, wall 120.028s, Stop→stream final 0.0265s. RSS streaming peak 288.879MiB, trajectory trước khi nạp offline:

| Audio s | RSS MiB |
|---|---|
| 0.085 | 288.855 |
| 5.015 | 288.863 |
| 10.030 | 288.863 |
| 15.045 | 288.879 |
| 20.060 | 288.879 |
| 25.075 | 288.879 |
| 30.005 | 288.879 |
| 35.020 | 288.879 |
| 40.035 | 288.879 |
| 45.050 | 288.879 |
| 50.065 | 288.879 |
| 55.080 | 288.879 |
| 60.010 | 288.879 |
| 65.025 | 288.879 |
| 70.040 | 288.879 |
| 75.055 | 288.879 |
| 80.070 | 288.879 |
| 85.000 | 288.879 |
| 90.015 | 288.879 |
| 95.030 | 288.879 |
| 100.045 | 288.879 |
| 105.060 | 288.879 |
| 110.075 | 288.879 |
| 115.005 | 288.879 |
| 120.000 | 288.879 |

RSS mốc đầu/cuối 288.855/288.879MiB (Δ0.023MiB); khoảng dao động sáu mốc cuối 0.000MiB. Trong mẫu này RSS streaming gần phẳng, không tăng đều theo thời lượng. Đây là RSS toàn tiến trình với PCM120s đã nạp sẵn, không mô phỏng buffer tích lũy tăng dần của hai lượt và không chứng minh native state riêng không rò rỉ dài hạn.

Guard router riêng cho phép đúng120s rồi mẫu tiếp theo close1009 (double chỉ đếm mẫu; không thay đo120s thực). StreamingSession riêng không có guard120s; giới hạn nằm router. Chính sách dài dùng VAD thật, 19 vùng sau gộp, fallback=True (merged region >30s), tổng VAD/guard/và decode nếu được phép 0.7393s. Nếu fallback=True thì không decode offline vùng nào. RSS sampled sau segmentation 316.770MiB, không gọi đây là peak riêng của VAD (sampler policy bắt đầu sau split). Không chạy offline toàn buffer120s. Trường hợp vùng sau gộp>30s giữ streaming final như REVIEW-03.

## Đề xuất giới hạn cụ thể (chưa áp dụng)

- Với yêu cầu final≤1s và tập wave hiện tại: **N=1 phiên, K=1 offline đồng thời** là mốc thử nghiệm. Có candidate qua cả xác nhận: **có**. Nếu không có confirmed_candidates trong checks.json thì N1/K1 chỉ là mức khởi đầu cần fallback, chưa đạt1s trên mọi trial. Không coi số lane streaming text đúng ởN8 là khả năng nhận8 final offline cùng lúc dưới1s.
- Giới hạn hàng đợi offline: tối đa N−K tác vụ đã được admission; nếu dự kiến không còn ngân sách1s tính từ Stop thì giữ streaming final thay vì tiếp tục xếp thêm job. Thread native đã chạy không thể hủy bằng Python timeout; vẫn phải giữ slot semaphore tới khi nó thật sự kết thúc. Không thả slot sớm rồi tạo decode mới. K và N phải được đo lại cùng BGE-M3/backend thật trước tích hợp.
- **Idle timeout đề xuất20s** không nhận binary audio; reset bằng audio hợp lệ, không reset chỉ bởi ping/text lạ. Đây là lựa chọn vận hành chưa benchmark, không phải timeout có sẵn. Close thông báo trước khi giải phóng session.
- **Thời lượng audio tối đa120s**, thêm **wall-clock tối đa180s** để tránh client rải audio rất chậm giữ tài nguyên vô hạn. Audio≤30s dùng d; >30s VAD c, vùng>30s hoặc lỗi/rỗng dùng streaming. Audio buffer120s float32 đơn16k là7,32MiB/phiên, cộng overhead/model/arena; phải áp dụng giới hạn byte và mẫu cùng nhau.
- Admission vượt N: “Hệ thống nhận giọng nói đang bận. Vui lòng thử lại sau ít giây.” Khi offline bận: “Đã dùng kết quả nhận dạng trực tiếp vì hệ thống đang bận.” Không hứa callback tự chạy nếu slot đã từ chối. Các thông điệp/guard là mô tả, chưa tích hợp.

## Sai khác so với kế hoạch, hạn chế

Transport RAM và socket giả, không phải phép đo WebSocket/TCP hay browser. Không benchmark toàn server/RAG, GPU, nhiều người hoặc tải máy nền có kiểm soát.36 cell chỉ một wave/cell; p95 final n≤8 là max mô tả. Không đo tổng latency hậu xử lý sản phẩm. B dùng chung mảng PCM nguồn cho cùng audio, stream state và padded offline input riêng; triển khai giữ buffer riêng sẽ cần thêm tới (N−1)×audio_s×64000byte, khoảng12,82MiB khiN8/audio30s, chưa kể packet objects.120s chỉ một phiên, không đo N8×120s hoặc leak hàng giờ. Idle20s/wall180s là đề xuất phòng vệ, không có sẵn trong router. Không thay dữ liệu, code sản phẩm, reference_eval.py; không E09/tích hợp/commit.

## Đầu ra và tái lập

- Code `testing/e08_load/run.py`, summarize.py, test_known_bugs.py và README.md.
- Output `testing/outputs/E08/20261202-task07/`: environment/docker limits/tải nền; A exact texts;36 B cell raw timestamps/resources; B_summary.json; C_disconnect_malformed/C_arrival/C_long.json; D_B1B2.json; worker logs/workers/complete/integrity/checks.json.
- Lệnh Docker đầy đủ trong testing/e08_load/README.md. Model và nguồn repo mount read-only; chỉ testing mount writable, mạng tắt,4GiB/no-swap. Chạy toàn bộ gate và timing bằng `run.py --out <thư mục mới>`. Không chạy B nếu gate A sai.
- Tạo lại báo cáo local: `python -B apps/api/src/vectoriis/modules/speech/testing/e08_load/summarize.py --root D:/Sudo/FinalProject/Testing/SC2026 --out D:/Sudo/FinalProject/Testing/SC2026/apps/api/src/vectoriis/modules/speech/testing/outputs/E08/20261202-task07`.

## Việc tiếp theo đề xuất

Review TASK-07; không tự tích hợp. Cần kiểm lại giới hạn cùng server đầy đủ nếu được duyệt. AudioWorklet/TASK-08 và E09 nằm ngoài phiên này.
