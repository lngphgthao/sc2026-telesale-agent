# Pipeline sinh dataset

Logic sinh lấy từ `sc2026_datagen_final`: hành trình template, quote KM (kể cả món thứ hai và trade-in), tồn kho theo `inventory_timeline`, và ca viết tay trong `btc_cases.py`. Nguồn là catalog BTC trong `data/` (chỉ đọc). Không tự thêm SKU.

## Cấu trúc giao

| Thành phần                                                                                        | Vai trò                                             |
| ------------------------------------------------------------------------------------------------- | --------------------------------------------------- |
| `gen_data.py`, `btc_cases.py`, `customer_simulator.py`, `config.py`, `manifests.py`, `storage.py` | Mã nguồn pipeline                                   |
| `generation/llm_client.py`                                                                        | Gọi OpenAI / Gemini để viết lại lời                 |
| `tests/`                                                                                          | Unit test hợp đồng pipeline                         |
| `data_flow.mmd` / `data_flow.png`                                                                 | Sơ đồ luồng dữ liệu                                 |
| `output/`                                                                                         | Kết quả đã sinh (transcript, test set, báo cáo)     |
| `.gitignore`                                                                                      | Loại `__pycache__`, `.llm_cache.json`, script probe |

Không giao: `__pycache__/`, `_probe_*.py`, `.llm_cache.json`, thư mục tạm audio.

## Chạy

Từ gốc repo:

```powershell
python -m vectoriis_datagen all --level m2 --data-dir reference --out datasets/telesales-v1 --provider openai --llm-temp 0.4
python -m vectoriis_datagen audio --out datasets/telesales-v1
python -m vectoriis_datagen asr --out datasets/telesales-v1 --model-dir .models/zipformer-30m-rnnt
python -m vectoriis_datagen validate --out datasets/telesales-v1 --strict
python -m vectoriis_datagen review --out datasets/telesales-v1
```

`all` sinh dataset + test set rồi validate lần đầu (trước audio). `validate` chạy lại sau `audio` để đối chiếu quota giờ nghe.

`dataset` / `testset` viết lại lời khách bằng LLM. Có `OPENAI_API_KEY` thì dùng OpenAI (`OPENAI_MODEL`, mặc định `gpt-4.1-mini`); không thì Gemini. Temperature mặc định `--llm-temp 0.4` (giảm `rejected`). Xóa `<out>/.llm_cache.json` trước khi sinh lại nếu cache giữ bản LLM xấu. Thêm `--llm-agent` chỉ khi cần viết lại lời agent.

| Lệnh       | Việc làm                                                                         |
| ---------- | -------------------------------------------------------------------------------- |
| `dataset`  | Transcript, `manifest.jsonl`, `customers.json`, `dataset/asr/ground_truth.json`  |
| `testset`  | Scenario tự sinh + `btc_cases.py`, Phụ lục B, input không nhãn, `scenarios_meta` |
| `audio`    | WAV 16 kHz mono cho cuộc hotline, kèm `segments.json`                            |
| `asr`      | Zipformer đọc WAV → `hypotheses.json`, `reports/asr_metrics.json`                |
| `validate` | Quota, PII, rò rỉ dev/golden                                                     |
| `review`   | ~15% mẫu để đọc tay                                                              |

Catalog BTC thiếu ngành thì cảnh báo, không tự thêm SKU. `--engine silence` chỉ kiểm audio pipeline.

## Audio và ASR

Thứ tự TTS mỗi lượt:

1. `--tts-cmd "nam=... {text_file} {out_wav}"` khi lượt khách đúng miền.
2. `DATASET_TTS_COMMAND` với `{text_file}`, `{wav_file}` / `{out_wav}`, `{speaker}`.
3. edge-tts (`pip install edge-tts`, cần `ffmpeg`).

`asr` dùng `ZipFormerEngine` (`apps/api/src/vectoriis/modules/speech`). Model: `--model-dir` → `ASR_MODEL_DIR` → `.models/zipformer-30m-rnnt`. Ground truth schema BTC (`dialogues`, speaker `A`/`C`) để `data/eval_btc/reference_eval.py` tính WER/CER.

## Output (`datasets/telesales-v1/`)

- `dataset/transcripts`, `manifest.jsonl`, `customers.json`
- `dataset/asr/ground_truth.json` (+ `hypotheses.json` sau `asr`)
- `dataset/audio/<call_id>.wav` + `segments.json` (sau `audio`)
- `test_set/scenarios`, `scenarios_appendix_b`, `scenarios_inputs`, `scenarios_meta`, `simulator/personas.json`
- `reports/quota.json`, `hard_cases.md`, `review_sample.csv`, `llm_stats.json`, `asr_metrics.json`

Simulator khách offline: `customer_simulator.py` (8 quy tắc theo `customer_turns`). Eval agent vẫn dùng `vectoriis_eval.customer_simulator`.

SĐT/địa chỉ trong output là giả. Giá lấy từ catalog theo ngày cuộc gọi trong code, không lấy ngày máy.
