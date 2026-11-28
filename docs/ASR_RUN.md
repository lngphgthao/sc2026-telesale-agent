# Runner ASR cho BTC

Lệnh Docker nằm ở [README](../README.md). Dưới đây là chi tiết hành vi của runner và cách chạy không dùng Docker.

Cần Python 3.10+ và `ffmpeg`/`ffprobe` trong PATH. Tạo môi trường từ gốc repo:

```sh
python -m venv .venv
```

Windows PowerShell: `.\.venv\Scripts\Activate.ps1`. Linux/macOS: `source .venv/bin/activate`.
Sau khi kích hoạt:

```sh
python -m pip install -r requirements.txt
python scripts/download_models.py
python -m vectoriis.modules.speech.btc_run --audio-dir reference/asr/audio --output out/ --reference-date 2026-10-15
```

`requirements.txt` ở gốc chỉ cài môi trường ASR và editable package, không thay cách
cài backend đầy đủ trong `apps/api/requirements.txt`. Không cần đặt `PYTHONPATH`.
Lệnh tải model dùng thư viện chuẩn Python, tải vào `.models/`: Hynt offline revision
`ad6f873b5f5b6ed083821253a88d81afed2505c4`, Silero, Reverb, ERes2Net; tổng
79.814.246 byte (76,12 MiB), 7 file. Nguồn và SHA256 trong
`apps/api/src/vectoriis/modules/speech/model_assets.json`. File đúng hash được bỏ qua; tải sai hash bị từ
chối, không thay file cũ. ERes2Net upstream chỉ khác metadata producer_version:
script chỉ nhận export có hash đã đăng ký, chuẩn hóa metadata này rồi xác minh
hash bản triển khai; không thay graph/trọng số. Không cài driver/CUDA/toolkit.

`--audio-dir` và `--output` bắt buộc. Chạy các WAV trực tiếp trong thư mục theo tên,
ID là tên bỏ đuôi (`D05.wav` → `D05`); ID theo hợp đồng pipeline hiện tại: chữ/số
ASCII, `_`, `-`, dài 1–128. Thư mục output phải mới hoặc rỗng. Model được nạp một
lần cho cả batch; mỗi đoạn nhận dạng vẫn có stream độc lập. File lỗi có mục BTC
rỗng hợp lệ, ghi lỗi và tiếp tục; mã thoát cuối khác 0.

Runner BTC cố định cấu hình bàn giao: U1+U3, Silero, beam 4, padding 0,16 giây,
CPU 4 luồng, Qwen tắt, ghép sau ASR 0,6 giây. Dùng snapshot catalog công khai
`reference/catalog/products.json` (40 sản phẩm), ghi hash vào manifest,
không gọi Supabase. CLI tổng quát `python -m vectoriis.modules.speech` vẫn giữ các tùy chọn cũ.
Không thay micro, model streaming hoặc đệm cuối.

`--gt reference/asr/ground_truth.json` là tùy chọn để chấm sau inference. Cú pháp đầy đủ
(phần trong ngoặc vuông là tùy chọn, không gõ dấu ngoặc):

```text
python -m vectoriis.modules.speech.btc_run --audio-dir reference/asr/audio --output out/ --reference-date 2026-10-15 [--gt reference/asr/ground_truth.json]
```

Ngày tham chiếu do BTC định nghĩa; khi chấm không có GT thì truyền bằng
`--reference-date`. Ngày CLI được ưu tiên; nếu không truyền thì đọc riêng
`reference_date` ở root của `--gt` trước inference. Thiếu cả hai nguồn ngày,
runner dừng ngay trước nhận dạng với exit2 và thông báo:
“Thiếu reference_date: truyền --reference-date YYYY-MM-DD theo ngày BTC công bố.”
Không lấy ngày hiện tại và không có `--allow-today`. Log/manifest ghi ngày và nguồn.
Phần transcript/entity GT chỉ đọc sau khi nhận dạng xong toàn bộ file, để chấm.

Output gồm `hypotheses.json` (T3b raw + sửa cách viết size/COD an toàn), `raw/`
(output đầy đủ), `run_manifest.json` (commit, hash source/model/catalog, cấu hình,
thời gian nạp và từng file), và `metrics.json`/`scoring/` nếu có `--gt`.
Scorer BTC nguyên bản được đóng gói với SHA256
`a99265d5a62d4da879b70cc899aac993f221042d4b3992b3394c708983247def`.
Kiểm tra coverage và exit code khi có file lỗi: scorer gốc bỏ qua entity theo lượt
của mục không có turns, nên không coi điểm đó là đủ để kết luận batch thành công.

Xem [bàn giao ASR hiện tại](../FINAL_SUMMARY.md) và
[báo cáo hệ thống ASR](ASR_REPORT.md).
