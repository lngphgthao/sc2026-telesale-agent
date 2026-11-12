# ASR: từ audio đến hypothesis JSON

## Cài đặt bằng một lệnh

Chạy từ gốc repo bằng `python scripts/setup_asr.py --with-vad`. Script dùng hoặc tạo
`.venv`, cài `backend/requirements.txt`, kiểm tra FFmpeg và tải model offline,
streaming cùng Silero VAD vào `.models/`. Bỏ `--with-vad` nếu chỉ dùng cách tách
đoạn mặc định `silence`; dùng `--skip-pip` khi chạy lại mà không cần cài gói.
Thêm `--with-qwen` vào cùng lệnh để cài `llama-server` qua WinGet trên Windows
(nếu chưa có) và tải Qwen3-0.6B Q8 vào `.models/qwen3-0.6b/`.
Thêm `--with-diarization` để tải hai trọng số tách giọng của sherpa-onnx.
Script in các đường dẫn cần đặt trong `.env`; nó không ghi đè `.env` đang có.
Nhận diện SKU cần `SUPABASE_DATABASE_URL` và bảng `public.products` đã được nạp.
Danh mục được giữ trong bộ nhớ tối đa 5 phút; nếu không tải hoặc làm mới được,
ASR báo lỗi thay vì dùng danh mục cũ. CLI tự đọc `.env` ở gốc repo.
FFmpeg cần được cài và có trong `PATH` trước khi chạy lệnh này.

## Hai đường nhận audio

- `audio/`: xử lý file ghi âm bằng `OfflineRecognizer`; API `POST /api/transcriptions` nhận toàn bộ file rồi trả bản phiên âm cuối.
- `streaming/`: nhận PCM float32 mono 16 kHz qua `WS /api/transcriptions/stream`, dùng model Zipformer streaming riêng và trả `partial` trong lúc nói, `final` khi nhận lệnh `stop`. Mỗi kết nối có một stream riêng, tối đa 120 giây.
- `pipeline.finalize_segments` ở thư mục ASR gốc dùng chung cho bản cuối của hai đường: giữ `raw_text`, sửa từ và số trong `text`, trích entity và callback. Chữ `partial` chỉ hiển thị, không ghi hypothesis hay gửi chat.

## Tách người nói cho file audio/video dùng tạo hypothesis BTC

Chạy `python scripts/setup_asr.py --skip-pip --with-diarization` từ gốc repo để
tải model Pyannote segmentation và 3D-Speaker embedding vào `.models/speaker-diarization/`.
Lệnh kiểm tra SHA256 và không commit trọng số. Bật cho từng file khi chạy CLI
bằng `--diarization`; API tải audio trên giao diện và micro không chạy tách giọng.
Không cần và không dùng `ASR_DIARIZATION_ENABLED` trong `.env`.

CLI nhận audio hoặc video có luồng tiếng. FFprobe kiểm tra số luồng tiếng trước
khi FFmpeg tạo WAV mono 16 kHz. Nếu có nhiều luồng tiếng, truyền
`--audio-stream-index N` (đánh số từ 0); file không có tiếng sẽ báo lỗi. Nhiều
giọng cùng nằm trong một luồng tiếng sẽ được xét bằng diarization. Việc trộn
stereo xuống mono hoặc lời chồng nhau có thể khiến tách giọng không chính xác.

Luồng file: chuẩn hóa mono 16 kHz → sherpa-onnx tách khoảng thời gian và gom
theo giọng → chia khoảng dài ở chỗ im lặng → Zipformer chép từng khoảng → dùng
dấu hiệu trong lời nói để ánh xạ `speaker_id` sang `speaker` A/C. Không có dấu
hiệu rõ thì giữ `speaker=null`; `speaker_id` chỉ là ID giọng **trong file đó**,
không xác định danh tính. Bộ gom giọng tự ước lượng số cụm; một cụm vẫn giữ
`speaker_id` và được chia thành đoạn ngắn để nhận dạng. Chỉ dùng
`--single-speaker-customer` khi nguồn dữ liệu xác nhận rằng file một giọng là
khách hàng; nếu không, vai không rõ vẫn là `null`. Không dùng ground truth hoặc
sidecar để gán vai. Nếu không tìm được đoạn giọng nào mới quay về silence/Silero
và ghi `diarization_method=fallback_silence`. Khi có đoạn giọng, trường này là
`sherpa_onnx`; khi tắt là `none`. Hypothesis ở chế độ diarization luôn có `turns`
để script chấm tính cả lượt vai chưa rõ. Streaming không chạy diarization.

Sau khi nhận dạng, các khoảng liền nhau cùng `speaker_id` và cùng vai được
gom thành một lượt nếu cách nhau không quá 0,35 giây. Mỗi lượt giữ
`asr_segments` với mốc thời gian, văn bản và confidence của từng khoảng gốc;
`diarization_spans` ở cấp cuộc gọi giữ kết quả gom giọng trước khi chia theo
im lặng. Không nối qua khoảng nhận dạng rỗng, lời chồng nhau hoặc lượt giọng
khác. Có thể thử `--diarization-threshold`,
`--diarization-min-duration-on`, `--diarization-min-duration-off` trên audio
đã gắn nhãn rồi so số giọng, thời gian bỏ sót và nhãn vai trước khi đổi mặc định.
Ground truth chỉ dùng để đánh giá, không được đọc khi tạo hypothesis.

Ví dụ PowerShell từ gốc repo (thay ID và đường dẫn bằng file thực):

```powershell
$env:PYTHONPATH="backend"
.\.venv\Scripts\python.exe -m src.asr 'D:\recordings\call-001.mp4' --call-id call-001 --model-dir .models\zipformer-30m-rnnt --output-dir data\asr --diarization
python data/eval_btc/reference_eval.py --scenarios data/test_set/public_sample --trace runs/full.jsonl --asr data/asr --out report.json
```

Thêm `--single-speaker-customer` vào lệnh đầu khi nguồn xác nhận file một giọng
chỉ có khách nói. `reference_eval.py` chỉ chấm JSON đã tạo, không chạy ASR.

Kiểm tra kỹ thuật trên TTS: ngưỡng khoảng cách 0.65 cho SC-003_call_1 (video
được tạo từ audio TTS dài khoảng 60 giây) ra tám đoạn luân phiên giữa hai cụm;
SC-001_call_1 (audio TTS khoảng 66 giây) ra ba đoạn cùng một cụm. Ngưỡng này
chưa được kiểm chứng trên giọng thật hoặc lời chồng nhau; cần đối chiếu nhãn vai
với audio thật trước khi dùng kết quả làm số đo chất lượng.

## Bước sửa tùy chọn bằng Qwen

Sau khi quy tắc và ITN tạo `text`, `corrections/engine.py` so khớp tên sản phẩm
trong catalog Supabase theo **tên** và ngành hàng. Nếu văn bản đã có tên đầy đủ,
giữ kết quả quy tắc. Với đoạn chưa rõ nhưng có ứng viên, Qwen chỉ được chọn một
trong tối đa năm tên hoặc trả `UNKNOWN`; code mới tra SKU tương ứng, kiểm tra
đoạn được nhắc, rồi thay đúng đoạn trong `text`. Thuật ngữ `size`, `upper`, `form`
chỉ được xét với mẫu và ngữ cảnh giới hạn. Khi model thiếu, quá hạn, trả sai
định dạng hoặc thiếu bằng chứng, giữ `text` trước Qwen. `raw_text` và
`raw_full_text` không thay đổi. Quyết định Qwen được ghi trong
`turn.asr_corrections` của hypothesis, gồm cả `qwen_duration_ms` cho lần gọi;
API chỉ trả bản `text` cuối.

Thiết lập local từ gốc repo bằng một lệnh:

```powershell
python scripts/setup_asr.py --with-qwen
```

Trên Windows, script dùng WinGet cho `llama.cpp` nếu thiếu. Model Qwen được
khóa theo revision và SHA256; trọng số ở `.models/`, ngoài Git. Backend tự bật
Qwen khi thấy trọng số và `llama-server` (`ASR_QWEN_ENABLED=auto`). Lần gọi đầu
có thể chờ tối đa `ASR_QWEN_STARTUP_TIMEOUT` (mặc định 20 giây) để nạp model;
mỗi lần suy luận có thời hạn `ASR_QWEN_TIMEOUT` (mặc định 3 giây). Có thể đặt
`ASR_QWEN_ENABLED=false` để tắt. Nếu chạy server riêng trên cùng máy, đặt
`ASR_QWEN_URL=http://127.0.0.1:<port>`; URL không được trỏ ra Internet.
Docker Compose mặc định chỉ chạy quy tắc cũ vì image backend không chứa
`llama-server`. Sử dụng Qwen trong container cần cung cấp runtime local cho
container và model đã tải.

Streaming chỉ gọi bước này sau lệnh `stop`; chữ `partial` vẫn là kết quả trực
tiếp từ Zipformer. CLI `hypotheses.json` và API file upload đi qua cùng
`pipeline.finalize_segments`. Bước này chưa được đánh giá trên audio người thật;
kiểm thử hiện tại xác minh đường đi dữ liệu và các trường hợp giữ nguyên.

Micro dùng bộ chuyển tần số có trạng thái và lọc chống alias khi hạ từ 44,1/48 kHz xuống 16 kHz; phần cuối được gửi trước lệnh `stop`. Âm thanh 16 kHz được chuyển thẳng. Bộ này không khử ồn.

Với file audio, `silence` vẫn là cách tách đoạn mặc định. Để **thử** Silero VAD:

```powershell
$env:PYTHONPATH='backend'
.\.venv\Scripts\python.exe -m src.asr.audio.download_vad
.\.venv\Scripts\python.exe -m src.asr 'D:\recordings\call-001.wav' --call-id call-001-silero --model-dir .models\zipformer-30m-rnnt --output-dir backend\src\asr\outputs\vad_trial --segmentation-method silero --vad-model-path .models\silero-vad\silero_vad.onnx
```

API file upload cũng có thể dùng VAD khi đặt `ASR_SEGMENTATION_METHOD=silero` và `ASR_VAD_MODEL_PATH=.models/silero-vad/silero_vad.onnx` trong môi trường backend rồi khởi động lại. Nếu thiếu model khi bật Silero, API báo lỗi; không tự đổi sang cách tách khác. Silero dùng cửa sổ 512 mẫu ở 16 kHz, đệm 160 ms mỗi đầu đoạn và gộp các đoạn đệm chồng nhau. Model VAD nằm ngoài Git.

Khi xử lý file, log backend ghi `peak`, `rms`, tỷ lệ mẫu gần clipping và tỷ lệ khung gần im lặng. Đây là số liệu chẩn đoán, không phải điểm chất lượng ASR; âm thanh không bị lọc hay đổi âm lượng. Clipping đo sau bước giải mã PCM, nên không thay thế kiểm tra file gốc.

Thử kỹ thuật trên hai cuộc gọi **TTS** có lời tham chiếu trong `Data_gen_v05`, dùng cùng Zipformer và cách tách từ để tính WER nội bộ: `SC-001_call_1` từ 0,173 (silence) xuống 0,156 (Silero); `SC-003_call_1` đều 0,095. Mẫu này quá nhỏ và là audio tổng hợp, chưa đủ căn cứ bật Silero mặc định cho audio người thật.

Để dùng micro, tải model streaming (khác model offline) từ thư mục gốc repo:

```powershell
$env:PYTHONPATH='backend'
.\.venv\Scripts\python.exe -m src.asr.streaming.download_model
```

Đặt `ASR_STREAM_MODEL_DIR=.models/zipformer-30m-rnnt-streaming` trong `.env` của backend. Trọng số nằm trong `.models/` và không được commit. Khi frontend và backend ở hai máy khác nhau, đặt `ASR_PUBLIC_WS_URL` trong môi trường **frontend** thành URL WebSocket mà trình duyệt truy cập được, ví dụ `wss://api.example.com/api/transcriptions/stream`; đặt `FRONTEND_ORIGIN` của backend theo đúng origin frontend. Nếu đặt `BACKEND_INTERNAL_TOKEN`, cả frontend và backend phải dùng cùng token để tạo/kiểm tra ticket WebSocket ngắn hạn. Với Docker Compose local, URL mặc định là `ws://localhost:8000/api/transcriptions/stream`.

Trình duyệt cần quyền micro và secure context (HTTPS hoặc localhost). Nút `Nói trực tiếp` nằm cạnh `Tải audio`; bấm `Dừng ghi` để chốt và gửi văn bản vào chat. Cả hai API phiên âm đều không tự ghi `hypotheses.json`; CLI vẫn dùng `write_hypothesis` cho lần chạy đánh giá.

Module `backend/src/asr` chạy Zipformer bằng trọng số local, chuẩn hóa văn bản, trích xuất entity và lịch gọi lại. CLI có thể ghi hypothesis JSON để đánh giá; backend cung cấp API phiên âm file và WebSocket cho micro.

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

### Cài model trên máy mới

Từ thư mục gốc của repository, sau khi cài `backend/requirements.txt`:

```powershell
cd D:\Sudo\FinalProject\Project\SC2026
$env:PYTHONPATH='backend'
.\.venv\Scripts\python.exe -m src.asr.download_model
```

Lệnh tải đúng bốn file cần thiết của revision đã ghim vào `.models/zipformer-30m-rnnt`, kiểm tra file không rỗng rồi in đường dẫn `ASR_MODEL_DIR`. Thư mục `.models/` bị Git bỏ qua; mỗi máy phải chạy lệnh này hoặc sao chép bốn file model vào đúng thư mục. Nếu đã có sẵn thư mục chứa bốn file, dùng `--from-dir 'đường-dẫn-thư-mục-model'` để sao chép từ đó. `--offline` chỉ dùng được khi Hugging Face cache nhận diện được snapshot của revision này.

Trong file `.env` ở gốc repo, đặt `ASR_MODEL_DIR=.models/zipformer-30m-rnnt` khi khởi động backend từ gốc repo, rồi khởi động lại backend. Nếu chạy backend từ thư mục khác, dùng đường dẫn tuyệt đối mà lệnh setup in ra. Với Docker, mount thư mục `.models` từ host vào `/app/.models` và đặt `ASR_MODEL_DIR=/app/.models/zipformer-30m-rnnt`; image không chứa trọng số.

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
4. Mặc định `silence_turns.split_on_silence` tách theo khoảng lặng; khi bật diarization, `audio.diarization.diarize` phân cụm giọng trước, sau đó tách khoảng dài trong từng cụm. Một cụm vẫn giữ `speaker_id`; chỉ khi không có cụm mới quay về silence/Silero.
5. `ZipFormerEngine.transcribe`: giải mã từng đoạn, lấy lời ASR và confidence từ log probability token. Lời gốc được strip và chuyển chữ thường trước chuẩn hóa nghiệp vụ.
6. Khi bật diarization, sherpa-onnx tách và gom giọng trước khi Zipformer chép lời; sau đó ánh xạ ID giọng sang vai từ dấu hiệu lời nói. Với một giọng chỉ gắn C theo `--single-speaker-customer` nếu nguồn bảo đảm khách nói. Khi tắt hoặc không có cụm, `role_inference._assign_pause_roles` suy luận vai từ ngôn ngữ; vai thiếu căn cứ giữ `None`.
7. `build_turns.build_dialogue_turns`: sửa từ nghiệp vụ, ITN cho size/model/số và chuẩn hóa số theo ngữ cảnh. Giữ cả `raw_text` và `text` ở cấp đoạn và cấp cuộc.
8. `entity_extraction.attach_entities`: lấy tiền, SĐT, SKU và thuộc tính được hỗ trợ từ ASR. `entity_primitives` chứa các hàm tiền/SĐT tách riêng; SKU đối chiếu danh mục `public.products` trên Supabase (cache 5 phút).
9. `callback_time.attach_callbacks`: đọc lời ASR gốc, tìm yêu cầu gọi lại, ngày/giờ/buổi và trạng thái xác nhận. Ngày tương đối chỉ giải khi có ngày cuộc gọi; dữ kiện thiếu hoặc nhiều lựa chọn giữ `unresolved`/`null`.
10. Đóng gói: ở chế độ diarization giữ `turns` kể cả khi có vai `null` để script BTC chấm được; ở chế độ thường chuyển sang `speaker_segments` nếu có vai chưa rõ. Không nhận ra lời thì `is_empty=true` và danh sách rỗng.
11. `pipeline.write_hypothesis`: ghi JSON từng cuộc và cập nhật `hypotheses.json` theo ID. Không chạy TTS, đánh giá WER/CER, ground truth hay agent.

## 4. Cấu trúc output

`transcribe_file` trả về một `dict` gồm:

- `transcript_id`: ID cuộc gọi.
- `raw_text`, `raw_full_text`: lời ASR trước chuẩn hóa nghiệp vụ, hai tên cùng nội dung để tương thích nguồn.
- `text`, `full_text`: văn bản sau chuẩn hóa, hai tên cùng nội dung.
- `entities`: entity cấp cuộc gọi, hoặc `{}` khi không tìm thấy.
- `turns` **hoặc** `speaker_segments`: các đoạn gồm `idx`, `speaker`, `start`, `end`, `raw_text`, `text`, `confidence`, `role_source`, `entities`, và `callback` nếu có. Khi diarization thành công, mỗi đoạn có thêm `speaker_id` (chỉ ổn định trong cùng file). Mốc thời gian tính bằng giây; vai chưa rõ là JSON `null`.
- `diarization_method`: `none`, `sherpa_onnx` hoặc `fallback_silence` cho file audio.
- `mean_confidence`: trung bình confidence các đoạn; không phải xác suất chính xác của toàn bộ cuộc gọi. Engine dùng giá trị dự phòng 0.85 khi thiếu token probability.
- `is_empty`, `segmentation_method` (hiện là `"silence"`).
- `audio_duration_seconds`, `asr_time_seconds`: thời lượng WAV và thời gian tách đoạn/giọng cùng giải mã; không gồm chuyển audio và lần nạp Zipformer ban đầu.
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
$modelDir = (Resolve-Path '.models\zipformer-30m-rnnt').Path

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

Điều phối số tác vụ CPU và tuần tự hóa ghi JSON theo thư mục. Khi đóng gói, mang các file Python trong `asr`, requirements và bốn file trọng số; cấu hình kết nối Supabase để trích SKU, rồi đổi đường dẫn input/model/output theo môi trường.

Tầng gọi cần xử lý: thiếu file (`FileNotFoundError`), ID/timestamp sai (`ValueError`), ID trùng (`FileExistsError`), lỗi FFmpeg (`subprocess.CalledProcessError`) và lỗi nạp/suy luận sherpa-onnx.

## 7. Kiểm thử và giới hạn

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests\unit\test_asr_pipeline.py -q -p no:cacheprovider
```

Kiểm thử bao gồm chuyển stereo 48 kHz sang mono 16 kHz, bỏ qua sidecar TTS, vai unknown, timestamp có múi giờ, callback tương đối, tiền/SĐT, tên `hypotheses.json`, gộp nhiều cuộc và từ chối ID trùng.

Đã chạy RNNT local trên D01/D02 thuộc `speech_pipeline/1_tts_gen/audio_btc` do người dùng chỉ định. Đây là audio TTS có sẵn, chỉ dùng kiểm tra luồng kỹ thuật. JSON tại `outputs/tts_smoke/calls/`; file gộp là `outputs/tts_smoke/hypotheses.json`.

D01 có 21 đoạn, 13 vai unknown, callback ngày/giờ/buổi còn null. D02 có 11 vai unknown; timestamp `2026-11-01T09:30:00+07:00` chỉ là fixture, không phải thời điểm ghi âm thật. Chưa kiểm chứng nhận dạng trên bản ghi âm thật mới.

Các quy tắc chuẩn hóa, suy luận vai và entity giữ giới hạn của nguồn. Một key tiền có thể chỉ giữ một giá trị tổng hợp; lỗi ASR có thể còn trong `text`. Danh mục sản phẩm đọc từ Supabase và cache 5 phút; thiếu kết nối thì bước gắn SKU báo lỗi. Không dùng transcript tham chiếu để sửa kết quả audio mới.
