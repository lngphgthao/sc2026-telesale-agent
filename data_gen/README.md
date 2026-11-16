# Pipeline sinh dataset

Thay pipeline brief/review cũ. Nguồn là catalog BTC trong `data/` (chỉ đọc). Không tự thêm SKU hay policy synthetic.

`dataset` và `testset` luôn viết lại lời khách bằng Gemini. Model lấy từ `GEMINI_MODEL` (mặc định `gemini-3.6-flash`), khóa là `GEMINI_API_KEY`. Câu lệch số, tên sản phẩm, mã khuyến mãi hoặc màu bị bỏ và giữ câu mẫu.

Audio dùng lệnh TTS của repo khi có `DATASET_TTS_COMMAND` hoặc `--tts-cmd`. Không có lệnh đó thì đọc bằng edge-tts. ASR chấm bằng Zipformer local ở `backend/src/asr`, không tải model.

## Chạy

Từ gốc repo, đúng thứ tự:

```powershell
python -m data_gen all --data-dir data --out out
python -m data_gen audio --out out
python -m data_gen asr --out out --model-dir .models/zipformer-30m-rnnt
python -m data_gen validate --out out --strict
python -m data_gen review --out out
```

`all` sinh dataset, test set rồi validate lần đầu, trước khi có audio. `validate` chạy lại sau `audio` để đối chiếu quota giờ nghe. Thêm `--level m2` vào `all` khi cần quota M2. Thêm `--llm-agent` vào `all` khi muốn Gemini viết lại cả lời agent.

| Lệnh       | Việc làm                                                                        |
| ---------- | ------------------------------------------------------------------------------- |
| `dataset`  | Transcript, `manifest.jsonl`, `customers.json`, `dataset/asr/ground_truth.json` |
| `testset`  | Scenario có nhãn, Phụ lục B, input không nhãn, persona simulator                |
| `audio`    | WAV 16 kHz mono cho cuộc hotline, kèm `segments.json`                           |
| `asr`      | Zipformer đọc WAV, ghi `hypotheses.json` và `reports/asr_metrics.json`          |
| `validate` | Quota, PII, rò rỉ dev/golden                                                    |
| `review`   | 15% mẫu để đọc tay                                                              |

Catalog BTC không đủ ngành thì lệnh cảnh báo và không tự bịa SKU. `--engine silence` chỉ kiểm audio, không tính quota và không gọi Gemini.

## Audio và ASR

Thứ tự TTS cho mỗi lượt:

1. `--tts-cmd "nam=... {text_file} {out_wav}"` khi lượt là khách và đúng miền.
2. `DATASET_TTS_COMMAND` với `{text_file}`, `{wav_file}` hoặc `{out_wav}`, và `{speaker}`.
3. edge-tts, cần `pip install edge-tts` và `ffmpeg`.

`asr` gọi `ZipFormerEngine` trong `backend/src/asr`. Model lấy từ `--model-dir`, rồi `ASR_MODEL_DIR`, rồi `.models/zipformer-30m-rnnt`. Ground truth dùng schema BTC (`dialogues`, speaker `A`/`C`) để `data/eval_btc/reference_eval.py` tính WER/CER. Thiếu model thì lệnh dừng; file WAV đã sinh vẫn giữ nguyên.

## Output

- `out/dataset/transcripts`, `manifest.jsonl`, `customers.json`
- `out/dataset/asr/ground_truth.json`, `hypotheses.json` sau lệnh `asr`
- `out/dataset/audio/<call_id>.wav` và `segments.json`
- `out/test_set/scenarios`, `scenarios_appendix_b`, `scenarios_inputs`, `simulator/personas.json`
- `out/reports/quota.json`, `review_sample.csv`, `asr_metrics.json`

SĐT và địa chỉ trong output là giả. Giá lấy từ catalog tại ngày cuộc gọi trong code, không lấy ngày máy.
