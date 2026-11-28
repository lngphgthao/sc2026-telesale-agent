# Bàn giao ASR

Model offline: Hynt Zipformer30M `ad6f873b5f5b6ed083821253a88d81afed2505c4`.
Cấu hình file hai người: U1/U3 mặc định bật, Silero, CPU4luồng, beam4,
padding0,16giây, ghép tiếp nối sau ASR0,6giây, Qwen tắt.
Micro dùng Hynt streaming; không áp dụng U1/U3, chưa đổi đệm đuôi.

Sau khi cài môi trường và tải model theo README:

```sh
python -m vectoriis.modules.speech.btc_run --audio-dir reference/asr/audio --output out/ --reference-date 2026-10-15
```

Thêm `--gt asr/ground_truth.json` khi có GT để chấm. Ngày do BTC công bố;
CLI ưu tiên hơn root reference_date của GT. Thiếu cả hai thì dừng trước nhận dạng.
Không lấy ngày hiện tại. Output phải mới/rỗng; model nạp một lần cho cả batch.

Bản xuất BTC trên btc_diagnostics: WER9,6%, CER4,6%, entity cuộc96,6%,
entity lượt97,1%, số lượt34/34; giữ nguyên qua3lần chạy. Đây là kết quả
trên audio TTS dựa trên mẫu BTC, không phải kiểm chứng độc lập hay audio private.
Một lượt timing còn tải nền cao, thời gian chỉ tham khảo. D04 vẫn thiếu in_stock
và nhận “ừ” thành “ư”; SKU/lượt ngắn vẫn có thể sai trên audio khác.

Chi tiết pipeline, dữ liệu, bảng số và thời gian: [ASR_REPORT.md](docs/ASR_REPORT.md).
Bằng chứng gọn: [ASR_RESULTS.json](docs/ASR_RESULTS.json).
Hồ sơ thí nghiệm và thay đổi test được giữ local/nhánh sao lưu, không thuộc gói push gọn.
