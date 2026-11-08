# ASR: từ audio đến hypothesis JSON

Module `backend/src/asr` nhận file ghi âm, chạy `zipformer_30m_rnnt` trên CPU bằng trọng số local, chuẩn hóa văn bản, trích xuất entity và lịch gọi lại. Kết quả là object Python và file JSON để tầng agent sử dụng. Module chưa cung cấp HTTP endpoint; agent chủ động gọi hàm hoặc CLI.

## 1. Cài thư viện và chuẩn bị trọng số

Chạy từ thư mục gốc `SC2026`, dùng Python 3.11 hoặc 3.12:

```powershell
cd D:\Sudo\FinalProject\Project\SC2026
$env:PYTHONPATH="backend"
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

`backend/requirements.txt` đã bao gồm `src/asr/requirements.txt`. Nếu chỉ cài ASR:

```powershell
python -m pip install -r backend\src\asr\requirements.txt
```

- `numpy`: tính năng lượng audio để tách khoảng lặng.
- `soundfile`: đọc audio WAV và lấy thời lượng.
- `sherpa-onnx`: suy luận RNNT; pip cài kèm `sherpa-onnx-core`.

Đã kiểm thử trên Python 3.12.7 với numpy 2.5.4, soundfile 0.14.0, sherpa-onnx 2.0.1. ASR không cần PyTorch, torchaudio hoặc client Hugging Face khi chạy.

**FFmpeg** là công cụ hệ thống, cần có trên PATH:

```powershell
ffmpeg -version
# Cài trên Windows nếu chưa có, sau đó mở lại PowerShell:
winget install Gyan.FFmpeg
```

Dockerfile backend đã cài FFmpeg và đưa package ASR vào image. Khi dùng container, mount thư mục audio/trọng số và truyền đường dẫn bên trong container. Image chưa được build để xác minh.

Mô hình: `hynt/Zipformer-30M-RNNT-6000h`, snapshot `ad6f873b5f5b6ed083821253a88d81afed2505c4`. Thư mục `model_dir` phải chứa bốn file:

- `encoder-epoch-20-avg-10.int8.onnx`: mã hóa âm thanh.
- `decoder-epoch-20-avg-10.int8.onnx`: giải mã RNNT.
- `joiner-epoch-20-avg-10.int8.onnx`: kết hợp encoder/decoder.
- `config.json`: bảng token dạng văn bản của snapshot này, dù có đuôi JSON.

Runtime chỉ đọc file local. Chuyển sang máy khác thì sao chép nội dung thật của bốn file, tránh symlink cache bị đứt. Không cần `bpe.model` hoặc ONNX FP32 cho nhánh này.

## 2. Input

Hàm `transcribe_file` nhận:

- `audio: Path`: file mà FFmpeg có thể đọc, ví dụ WAV/MP3/M4A/FLAC.
- `call_id: str`: ID riêng, dài 1–128 ký tự ASCII gồm chữ, số, `_`, `-`; ký tự đầu là chữ hoặc số.
- `model_dir: Path`: thư mục trọng số local.
- `recorded_at: str | None`: thời điểm ghi âm ISO 8601 có múi giờ, ví dụ `2026-11-01T09:30:00+07:00`; bỏ qua nếu không biết.
- `num_threads: int`: số luồng CPU, mặc định 4, tối thiểu 1.

Mỗi cuộc gọi có timestamp riêng. Ngày cuộc gọi được lấy theo chính múi giờ của `recorded_at`, dùng để hiểu “hôm nay”, “mai”, “ngày kia”. Thiếu timestamp thì không tạo `call_date`, không lấy ngày chạy ASR thay thế. Timestamp thiếu múi giờ bị từ chối.

Module không đọc sidecar JSON cạnh audio, `speaker_turns`, metadata TTS hoặc transcript tham chiếu. Audio nguồn được giữ nguyên; WAV trung gian nằm trong thư mục tạm và được dọn sau xử lý.

## 3. Luồng từ input đến output

1. `pipeline.transcribe_file`: kiểm tra ID/timestamp, suy ra `call_date` nếu có.
2. `audio_preprocess.preprocess_audio`: gọi FFmpeg tạo WAV mono 16 kHz PCM 16 bit trong thư mục tạm.
3. `zipformer_engine.ZipFormerEngine.load_model`: kiểm tra bốn file local, tạo recognizer sherpa-onnx với `greedy_search`, 80 chiều đặc trưng và CPU.
4. `silence_turns.split_on_silence`: tính RMS theo frame 20 ms, tách theo khoảng lặng, giữ mốc thời gian trên audio gốc. Khoảng lặng không chứng minh thay đổi người nói.
5. `ZipFormerEngine.transcribe`: giải mã từng đoạn, lấy lời ASR và confidence từ log probability token. Lời gốc được strip và chuyển chữ thường trước chuẩn hóa nghiệp vụ.
6. `role_inference._assign_pause_roles`: suy luận vai từ dấu hiệu ngôn ngữ và quy tắc khoảng lặng nguồn. Rõ vai thì gán `A`/`C`; thiếu căn cứ giữ `None`, `role_source="unknown"`. Đây chưa phải diarization bằng giọng nói.
7. `build_turns.build_dialogue_turns`: sửa từ nghiệp vụ, ITN cho size/model/số và chuẩn hóa số theo ngữ cảnh. Giữ cả `raw_text` và `text` ở cấp đoạn và cấp cuộc.
8. `entity_extraction.attach_entities`: lấy tiền, SĐT, SKU và thuộc tính được hỗ trợ từ ASR. `entity_primitives` chứa các hàm tiền/SĐT tách riêng; SKU dựa trên `resources/products.json`.
9. `callback_time.attach_callbacks`: đọc lời ASR gốc, tìm yêu cầu gọi lại, ngày/giờ/buổi và trạng thái xác nhận. Ngày tương đối chỉ giải khi có ngày cuộc gọi; dữ kiện thiếu hoặc nhiều lựa chọn giữ `unresolved`/`null`.
10. Đóng gói: nếu có ít nhất một đoạn chưa rõ vai, chuyển danh sách sang `speaker_segments`. Khi mọi đoạn có vai A/C, giữ `turns`. Không nhận ra lời thì `is_empty=true` và danh sách rỗng.
11. `pipeline.write_hypothesis`: ghi JSON từng cuộc và cập nhật `hypotheses.json` theo ID. Không chạy TTS, đánh giá WER/CER, ground truth hay agent.

## 4. Cấu trúc output

`transcribe_file` trả về một `dict` gồm:

- `transcript_id`: ID cuộc gọi.
- `raw_text`, `raw_full_text`: lời ASR trước chuẩn hóa nghiệp vụ, hai tên cùng nội dung để tương thích nguồn.
- `text`, `full_text`: văn bản sau chuẩn hóa, hai tên cùng nội dung.
- `entities`: entity cấp cuộc gọi, hoặc `{}` khi không tìm thấy.
- `turns` **hoặc** `speaker_segments`: các đoạn gồm `idx`, `speaker`, `start`, `end`, `raw_text`, `text`, `confidence`, `role_source`, `entities`, và `callback` nếu có. Mốc thời gian tính bằng giây; vai chưa rõ là JSON `null`.
- `mean_confidence`: trung bình confidence các đoạn; không phải xác suất chính xác của toàn bộ cuộc gọi. Engine dùng giá trị dự phòng 0.85 khi thiếu token probability.
- `is_empty`, `segmentation_method` (hiện là `"silence"`).
- `audio_duration_seconds`, `asr_time_seconds`: thời lượng WAV và thời gian giải mã; thời gian ASR không gồm chuyển audio/nạp model.
- `recorded_at`, `call_date`: chỉ có khi truyền timestamp hợp lệ.
- `callback`: chỉ có khi phát hiện yêu cầu phù hợp; có thể chứa `date`, `time`, `period` bằng `null` hoặc nhiều `candidates`.

`write_hypothesis(dialogue, output_dir)` trả về `(single_path, aggregate_path)`:

```text
<output_dir>/calls/<call_id>.json  — object một cuộc gọi
<output_dir>/hypotheses.json      — object gộp, khóa là ID cuộc gọi
```

File từng cuộc chứa trực tiếp object hội thoại; file gộp bọc nó theo ID. Ví dụ sau rút gọn các trường để thể hiện cách bọc:

```json
{
  "call-001": {
    "transcript_id": "call-001",
    "raw_text": "hẹn gọi lại ngày mai lúc ba giờ chiều",
    "text": "hẹn gọi lại ngày mai lúc 3 giờ chiều",
    "entities": {},
    "recorded_at": "2026-11-01T09:30:00+07:00",
    "call_date": "2026-11-01"
  }
}
```

File gộp giữ lại các ID đã có. ID trùng báo `FileExistsError`; muốn chạy lại thì chọn output directory mới. Chỉ dùng một writer cho mỗi thư mục vì bước gộp chưa có khóa đa tiến trình.

Với dữ liệu từ phiên bản cũ, đổi tên file gộp cũ sang `hypotheses.json` trước khi thêm cuộc vào cùng thư mục; không ghi đè khi cả hai tên đã tồn tại. File gộp kiểm thử có sẵn trong module đã được đổi tên trong lần cập nhật này.

## 5. Chạy CLI

Thay đường dẫn audio và timestamp bằng thông tin ghi âm thật:

```powershell
cd D:\Sudo\FinalProject\Project\SC2026
$env:PYTHONPATH="backend"
$modelDir = 'C:\Users\vyx\.cache\huggingface\hub\models--hynt--Zipformer-30M-RNNT-6000h\snapshots\ad6f873b5f5b6ed083821253a88d81afed2505c4'

.\.venv\Scripts\python.exe -m src.asr 'D:\recordings\call-001.wav' --call-id call-001 --model-dir $modelDir --output-dir backend\src\asr\outputs\new --recorded-at '2026-11-01T09:30:00+07:00'
```

Bỏ `--recorded-at` nếu không biết thời điểm ghi âm. Với nhiều file, gọi từng lần với ID và timestamp riêng, có thể dùng chung output directory. CLI in đường dẫn tuyệt đối của hai file được ghi.

## 6. Tích hợp vào agent bằng Python

Cấu hình `PYTHONPATH=backend`, dùng import `src.*` như backend hiện tại:

```python
from pathlib import Path
from src.asr.pipeline import transcribe_file, write_hypothesis

dialogue = transcribe_file(
    audio=Path(audio_path),
    call_id=call_id,
    model_dir=Path(model_dir),
    recorded_at=recorded_at,  # ISO8601 có múi giờ hoặc None
)
single_path, aggregate_path = write_hypothesis(dialogue, Path(output_dir))

agent_input = {
    "call_id": dialogue["transcript_id"],
    "text": dialogue["text"],
    "raw_text": dialogue["raw_text"],
    "entities": dialogue["entities"],
    "segments": dialogue.get("turns", dialogue.get("speaker_segments", [])),
    "callback": dialogue.get("callback"),
    "recorded_at": dialogue.get("recorded_at"),
}
```

Agent có thể dùng object vừa trả về hoặc đọc `hypotheses.json` rồi lấy theo `call_id`. Kiểm tra `is_empty` trước khi tạo phản hồi; giữ vai `null` và callback chưa rõ để yêu cầu xác nhận. Không mặc định mọi `speaker_segments` là lời khách hàng. Entity trích xuất cần được kiểm tra nghiệp vụ trước khi thực hiện hành động.

Hàm nhận dạng đồng bộ, nạp model mỗi lần gọi. Trong FastAPI/agent async, đưa sang worker hoặc thread để tránh chặn event loop:

```python
from starlette.concurrency import run_in_threadpool

dialogue = await run_in_threadpool(
    transcribe_file, Path(audio_path), call_id, Path(model_dir), recorded_at
)
```

Điều phối số tác vụ CPU và tuần tự hóa ghi JSON theo thư mục. Khi đóng gói, mang các file Python trong `asr`, `resources/products.json`, requirements và bốn file trọng số; đổi đường dẫn input/model/output theo môi trường.

Tầng gọi cần xử lý: thiếu file (`FileNotFoundError`), ID/timestamp sai (`ValueError`), ID trùng (`FileExistsError`), lỗi FFmpeg (`subprocess.CalledProcessError`) và lỗi nạp/suy luận sherpa-onnx.

## 7. Kiểm thử và giới hạn

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests\unit\test_asr_pipeline.py -q -p no:cacheprovider
```

Kiểm thử bao gồm chuyển stereo 48 kHz sang mono 16 kHz, bỏ qua sidecar TTS, vai unknown, timestamp có múi giờ, callback tương đối, tiền/SĐT, tên `hypotheses.json`, gộp nhiều cuộc và từ chối ID trùng.

Đã chạy RNNT local trên D01/D02 thuộc `speech_pipeline/1_tts_gen/audio_btc` do người dùng chỉ định. Đây là audio TTS có sẵn, chỉ dùng kiểm tra luồng kỹ thuật. JSON tại `outputs/tts_smoke/calls/`; file gộp là `outputs/tts_smoke/hypotheses.json`.

D01 có 21 đoạn, 13 vai unknown, callback ngày/giờ/buổi còn null. D02 có 11 vai unknown; timestamp `2026-11-01T09:30:00+07:00` chỉ là fixture, không phải thời điểm ghi âm thật. Chưa kiểm chứng nhận dạng trên bản ghi âm thật mới.

Các quy tắc chuẩn hóa, suy luận vai và entity giữ giới hạn của nguồn. Một key tiền có thể chỉ giữ một giá trị tổng hợp; lỗi ASR có thể còn trong `text`. Catalog đóng gói là bản sao từ nguồn, cần cập nhật theo danh mục hỗ trợ. Không dùng transcript tham chiếu để sửa kết quả audio mới.
