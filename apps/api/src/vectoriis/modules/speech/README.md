# ASR: từ audio đến hypothesis JSON

## Cài đặt bằng một lệnh

Chạy từ gốc repo bằng `python scripts/setup_asr.py --with-vad`. Script dùng hoặc tạo
`.venv`, cài `apps/api/requirements.txt`, kiểm tra FFmpeg và tải model offline,
streaming cùng Silero VAD vào `.models/`. Bỏ `--with-vad` nếu chỉ dùng cách tách
đoạn mặc định `silence`; dùng `--skip-pip` khi chạy lại mà không cần cài gói.
Thêm `--with-qwen` vào cùng lệnh để cài `llama-server` qua WinGet trên Windows
(nếu chưa có) và tải Qwen3-0.6B Q8 vào `.models/qwen3-0.6b/`.
Thêm `--with-diarization` để tải hai trọng số tách giọng của sherpa-onnx.
Sau khi tải, script kiểm tra nạp model offline và streaming, mỗi thành phần một
process để giải phóng bộ nhớ. `--with-vad` hoặc `--with-diarization` thêm bước
kiểm tra Silero VAD; `--with-diarization` thêm bước kiểm tra diarization. Model
đã đúng SHA-256 không tải lại. Zipformer kiểm tra file cần thiết đã tồn tại;
bước nạp cuối phát hiện file không hợp lệ. Script in các đường dẫn cần đặt trong
`config.env`; nó không tự sửa file cấu hình.
Nhận diện SKU cần `SUPABASE_DATABASE_URL` và bảng `public.products` đã được nạp.
Danh mục được giữ trong bộ nhớ tối đa 5 phút; nếu không tải hoặc làm mới được,
ASR báo lỗi thay vì dùng danh mục cũ. CLI tự đọc `.env` và `config.env` ở gốc repo.
FFmpeg cần được cài và có trong `PATH` trước khi chạy lệnh này.

## Hai đường nhận audio

- `audio/`: xử lý file ghi âm bằng `OfflineRecognizer`; API `POST /api/transcriptions` nhận toàn bộ file rồi trả bản phiên âm cuối.
- `streaming/`: nhận PCM float32 mono 16 kHz qua `WS /api/transcriptions/stream`, dùng model Zipformer streaming riêng và trả `partial` trong lúc nói, `final` khi nhận lệnh `stop`. Mỗi kết nối có một stream riêng, tối đa 120 giây.
- `pipeline.finalize_segments` ở thư mục ASR gốc dùng chung cho bản cuối của hai đường: giữ `raw_text`, sửa từ và số trong `text`, trích entity và callback. Chữ `partial` chỉ hiển thị, không ghi hypothesis hay gửi chat.

## Luồng ASR đã chọn

File audio/video: FFmpeg → mono 16 kHz → phân đoạn → Zipformer Beam 4 →
chuẩn hóa từ/số và Qwen tùy chọn → trích entity theo ngữ cảnh → kết quả có
`raw_text` và `text`. Mặc định giải mã `modified_beam_search`, `max_active_paths=4`;
không bật hotwords. Đệm 160 ms chỉ mở rộng audio cho decoder và dừng tại giữa
khoảng nghỉ với đoạn bên cạnh, không thay timestamp người nói. Dùng
`--decoding-method greedy_search`, `--max-active-paths N`,
`--decode-padding-seconds 0` để so cấu hình; biến môi trường tương ứng là
`ASR_DECODING_METHOD`, `ASR_MAX_ACTIVE_PATHS`, `ASR_DECODE_PADDING_SECONDS`.

Micro dùng OnlineRecognizer có trạng thái, cùng cấu hình Beam 4. Không cắt file
hoặc chạy diarization mỗi chunk; đệm file 160 ms không áp dụng cho micro. Chữ
partial là ASR trực tiếp, chỉ bản final mới chạy chuẩn hóa/Qwen/entity. API tải
file và micro vẫn là đầu vào một khách hàng, không bật diarization.

## Tách người nói cho CLI audio/video

Cài `python scripts/setup_asr.py --with-diarization` (thêm `--skip-pip` nếu đã có
onnxruntime/scipy). Setup tải Reverb segmentation, ERes2Net và Silero VAD; kiểm tra
SHA256, lưu trọng số ngoài Git trong `.models/`. **Reverb có giấy phép phi thương
mại**, bản LICENSE được giữ cạnh checkpoint. Nếu `config.env` từng trỏ segmentation cũ,
đổi `ASR_DIARIZATION_SEGMENTATION_MODEL` sang
`.models/speaker-diarization/sherpa-onnx-reverb-diarization-v1/model.onnx` rồi khởi
động lại backend. Không cần PyTorch/SpeechBrain cho cấu hình được chọn.

Bật bằng `--diarization`. Luồng hiện tại dùng vùng tiếng nói và khoảng nghỉ làm
ứng viên lượt; cửa sổ embedding không tự trở thành lượt nhận dạng.
Silero chạy không đệm để đo khoảng nghỉ; phần Reverb thấy tiếng mà Silero chưa
bao phủ được giữ làm ứng viên chưa chắc chắn. Cửa sổ giọng dài tối đa 3 giây,
bước 0,75 giây; cửa sổ cuối lùi trong cùng vùng, không tạo đuôi ngắn độc lập.
Các đoạn sạch >=1,5 giây tạo đại diện hai giọng. Mọi cửa sổ được kiểm tra lại
bằng cosine >=0,25, margin >=0,08; hai đại diện quá giống nhau (>0,85) để unknown.
Một thay đổi giọng cần ít nhất hai cửa sổ liên tiếp hỗ trợ; cửa sổ đơn bất thường
giữ chưa rõ. Câu ngắn độc lập vẫn giữ riêng khi chưa xác định được giọng.
Hai vùng liên tiếp cùng giọng có thể nối khi nghỉ <=0,5 giây; khoảng nghỉ gần
1 giây giữ ranh giới ứng viên, không tự suy người tiếp theo. Các ngưỡng chưa
được đánh giá trên bộ audio sau lần sửa này.

Vùng lời độc lập <=1,5 giây có khoảng nghỉ >=120 ms trên mỗi phía có hàng xóm
được đánh dấu `short_turn_candidate` và giải mã riêng trước khi xét ghép sau ASR.
Đuôi ngắn nằm trong vùng liên tục không dùng luật
này. Nếu toàn bộ text là phản hồi trong danh sách như “ừ”, “vâng”, “dạ”,
“không”, “đúng rồi”, đồng thời vùng mục tiêu có tiếng nói, kết quả ghi
`short_response_confirmed` và `protection_reason=protected_short_response`.
Không cắt từ đầu câu dài, không suy vai A/C từ danh sách này. Các ngưỡng cần
kiểm chứng bằng benchmark audio.

Trong `candidate_regions`, vùng hợp nhất được rà lại bằng RMS theo frame 10 ms.
Khoảng yên lặng >=650 ms được giữ thành ranh giới dù Reverb đánh dấu speech;
nếu Reverb cũng đánh dấu im lặng thì ngưỡng là 350 ms. Ngưỡng RMS theo vùng
là 3% percentile 75, giới hạn [0,00001; 0,003]. Cần >=100 ms audio trên ngưỡng
ở mỗi phía; giữ 40 ms mép khoảng nghỉ. Đây là ngưỡng ban đầu, chưa bảo đảm
tổng quát cho audio nhiễu/giọng thật. Các ranh giới có `boundary_lock_before/after`
và `pause_evidence_before/after` được giữ qua diarization, ASR và build_turns;
chunk nội bộ của cùng lượt vẫn ghép được. Các cờ lock chỉ giữ nguồn bằng chứng:
sau ASR, `continuation_decision` có thể xét lại khoảng nghỉ cùng giọng. Giữ riêng
giọng chưa rõ, chuyển giọng, phản hồi độc lập và khoảng nghỉ lời thực >=0,9 giây.
Ngưỡng ghép thường vẫn là 0,5 giây; một số dấu hiệu tiếp nối hẹp có thể cho phép
xét ghép dưới 0,9 giây. Đây là heuristic, chưa phải bộ hiểu câu hoàn chỉnh.
`speech_start/end` đo bằng năng lượng tương đối trong vùng mục tiêu, khác với
`decode_start/end` chứa padding. Audio toàn số 0 bị bỏ; audio gần im lặng chỉ
bị bỏ khi không có Silero hỗ trợ. Các vùng bỏ được lưu trong `skipped_audio_regions`.
Ground truth không tham gia tách vùng.

Benchmark hỗ trợ `--catalog-snapshot PATH` và `--qwen 0` để cố định cấu hình.
`--mode oracle-text` đưa lời chuẩn qua cùng hậu xử lý/entity (không gọi ASR,
không dùng entity GT làm đầu vào). Chế độ này dùng khoảng thời gian nhân tạo
để giữ idx; chỉ dùng chẩn đoán entity, không báo chất lượng âm học hay tốc độ ASR.

Ranh giới chuyển giọng nội bộ có thể dịch tối đa 80 ms đến frame ít năng lượng
nếu có bằng chứng. ASR chia vùng dài thành đoạn <=15 giây tại điểm ít năng lượng,
giữ `turn_group_id` để ghép lại sau giải mã; không ghép qua đoạn giải mã rỗng.
Đệm tối đa 160 ms chỉ mở rộng input ASR và bị giới hạn bởi đoạn lân cận.
Kết quả dùng `diarization_method=reverb_eres2net_speech_regions`, lưu
`voice_evidence`, `boundary_reason`, `voice_reason`, `merge_reason` khi có,
`asr_segments` và khoảng giải mã. `idx` được tạo sau bước ghép lượt.
Vai A/C vẫn được suy từ transcript sau nhận dạng. Model ASR được cấu hình như
trước; lần sửa này không tự chuyển checkpoint sang Cabin r2.

Hai cụm có một vai rõ có thể suy vai đối diện; bằng chứng mâu thuẫn hoặc cụm
giọng chưa rõ giữ `speaker=null`. `speaker_id` chỉ có ý nghĩa trong một file.
`--single-speaker-customer` khai báo file một giọng khách. Không đọc GT/sidecar.
`diarization_spans` giữ các vùng lời trước khi chia đoạn ASR. `processing_phases_seconds`
ghi thời gian nạp model diarization, segmentation, VAD, embedding, clustering và
ASR. Model segmentation/embedding được giữ trong bộ nhớ theo đường dẫn/cấu hình;
đổi trọng số cần khởi động lại tiến trình. `asr_time_seconds` vẫn đo toàn bước tách
và giải mã, không gồm FFmpeg, nạp Zipformer hoặc hậu xử lý.

Các cờ `--diarization-threshold`, `--diarization-min-duration-on/off` chỉ giữ để
lệnh cũ không lỗi; recipe dùng các thiết lập vùng lời cố định, không điều chỉnh
bằng các cờ native này. Không phát hiện vùng lời thì trả danh sách rỗng;
thiếu model phải báo lỗi.

Ví dụ PowerShell:

```powershell
.\.venv\Scripts\python.exe -m vectoriis.modules.speech 'D:\recordings\call-001.mp4' --call-id call-001 --model-dir .models\zipformer-30m-rnnt --output-dir 'D:\asr-results' --diarization
```

CLI nhận audio hoặc video có tiếng. Nếu file có nhiều luồng audio, phải chọn
`--audio-stream-index N`. Lệnh chấm `reference_eval.py` chỉ đọc hypothesis sau khi
CLI đã tạo, không mở audio hay tự tách giọng. Điểm đúng vai theo midpoint không
chứng minh mọi ranh giới đều đúng; cần kiểm thử thêm audio người thật và nói chồng.

## Entity theo ngữ cảnh

Sau chuẩn hóa/Qwen, entity được trích cả từ `text` và bằng chứng còn trong
`raw_text`. Tên sản phẩm đọc từ catalog Supabase, không dùng giá catalog để điền
vào lời khách. Lưu `entity_relation_evidence` theo lượt, nguồn văn bản, vị trí,
loại tiền và SKU. Giá của sản phẩm được hỏi được liên kết với câu trả lời ngay
sau đó; tên model rõ trong câu trả lời có ưu tiên hơn model của câu hỏi.
Giá đối thủ/ngân sách/tổng hợp khác không trộn bằng tần suất xuất hiện.
Câu khách hỏi tồn kho/miễn phí không trở thành khẳng định của agent. SĐT/mã đơn
mâu thuẫn giữ chưa rõ; ngày thiếu năm không được tự lấy năm từ dữ liệu chấm.
`raw_text` và các file tham chiếu không bị viết lại.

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
.\.venv\Scripts\python.exe scripts/setup_asr.py --with-vad --skip-pip
.\.venv\Scripts\python.exe -m vectoriis.modules.speech 'D:\recordings\call-001.wav' --call-id call-001-silero --model-dir .models\zipformer-30m-rnnt --output-dir apps\api\src\vectoriis\asr\outputs\vad_trial --segmentation-method silero --vad-model-path .models\silero-vad\silero_vad.onnx
```

API file upload cũng có thể dùng VAD khi đặt `ASR_SEGMENTATION_METHOD=silero` và `ASR_VAD_MODEL_PATH=.models/silero-vad/silero_vad.onnx` trong môi trường backend rồi khởi động lại. Nếu thiếu model khi bật Silero, API báo lỗi; không tự đổi sang cách tách khác. Silero dùng cửa sổ 512 mẫu ở 16 kHz, đệm 160 ms mỗi đầu đoạn và gộp các đoạn đệm chồng nhau. Model VAD nằm ngoài Git.

Khi xử lý file, log backend ghi `peak`, `rms`, tỷ lệ mẫu gần clipping và tỷ lệ khung gần im lặng. Đây là số liệu chẩn đoán, không phải điểm chất lượng ASR; âm thanh không bị lọc hay đổi âm lượng. Clipping đo sau bước giải mã PCM, nên không thay thế kiểm tra file gốc.

Thử kỹ thuật trên hai cuộc gọi **TTS** có lời tham chiếu trong `Data_gen_v05`, dùng cùng Zipformer và cách tách từ để tính WER nội bộ: `SC-001_call_1` từ 0,173 (silence) xuống 0,156 (Silero); `SC-003_call_1` đều 0,095. Mẫu này quá nhỏ và là audio tổng hợp, chưa đủ căn cứ bật Silero mặc định cho audio người thật.

Để dùng micro, tải model streaming (khác model offline) từ thư mục gốc repo:

```powershell
.\.venv\Scripts\python.exe -m vectoriis.modules.speech.streaming.download_model
```

Đặt `ASR_STREAM_MODEL_DIR=.models/zipformer-30m-rnnt-streaming` trong `config.env`. Trọng số nằm trong `.models/` và không được commit. Khi frontend và backend ở hai máy khác nhau, đặt `ASR_PUBLIC_WS_URL` trong môi trường **frontend** thành URL WebSocket mà trình duyệt truy cập được, ví dụ `wss://api.example.com/api/transcriptions/stream`; đặt `FRONTEND_ORIGIN` của backend theo đúng origin frontend. Nếu đặt `BACKEND_INTERNAL_TOKEN`, cả frontend và backend phải dùng cùng token để tạo/kiểm tra ticket WebSocket ngắn hạn. Với Docker Compose local, URL mặc định là `ws://localhost:8000/api/transcriptions/stream`.

Trình duyệt cần quyền micro và secure context (HTTPS hoặc localhost). Nút `Nói trực tiếp` nằm cạnh `Tải audio`; bấm `Dừng ghi` để chốt và gửi văn bản vào chat. Cả hai API phiên âm đều không tự ghi `hypotheses.json`; CLI vẫn dùng `write_hypothesis` cho lần chạy đánh giá.

Module `apps/api/src/vectoriis/modules/speech` chạy Zipformer bằng trọng số local, chuẩn hóa văn bản, trích xuất entity và lịch gọi lại. CLI có thể ghi hypothesis JSON để đánh giá; backend cung cấp API phiên âm file và WebSocket cho micro.

## 1. Cài thư viện và chuẩn bị trọng số

Chạy từ thư mục gốc `SC2026`, dùng Python 3.11 hoặc 3.12:

```powershell
cd D:\Sudo\FinalProject\Project\SC2026
.\.venv\Scripts\python.exe -m pip install -e ./apps/api
```

`apps/api/requirements.txt` đã bao gồm `src/vectoriis/modules/speech/requirements.txt`. Nếu chỉ cài ASR:

```powershell
python -m pip install -r apps\api\src\vectoriis\asr\requirements.txt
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

Từ thư mục gốc của repository, sau khi cài `apps/api/requirements.txt`:

```powershell
cd D:\Sudo\FinalProject\Project\SC2026
.\.venv\Scripts\python.exe -m vectoriis.modules.speech.download_model
```

Lệnh tải đúng bốn file cần thiết của revision đã ghim vào `.models/zipformer-30m-rnnt`, kiểm tra file không rỗng rồi in đường dẫn `ASR_MODEL_DIR`. Thư mục `.models/` bị Git bỏ qua; mỗi máy phải chạy lệnh này hoặc sao chép bốn file model vào đúng thư mục. Nếu đã có sẵn thư mục chứa bốn file, dùng `--from-dir 'đường-dẫn-thư-mục-model'` để sao chép từ đó. `--offline` chỉ dùng được khi Hugging Face cache nhận diện được snapshot của revision này.

Trong file `config.env` ở gốc repo, đặt `ASR_MODEL_DIR=.models/zipformer-30m-rnnt` khi khởi động backend từ gốc repo, rồi khởi động lại backend. Nếu chạy backend từ thư mục khác, dùng đường dẫn tuyệt đối mà lệnh setup in ra. Với Docker, mount thư mục `.models` từ host vào `/app/.models` và đặt `ASR_MODEL_DIR=/app/.models/zipformer-30m-rnnt`; image không chứa trọng số.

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
- `diarization_method`: `none` hoặc `reverb_eres2net_speech_regions` cho file audio hiện tại; kết quả cũ có thể dùng `reverb_eres2net_vad_clean` hoặc `fallback_silence`.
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
$modelDir = (Resolve-Path '.models\zipformer-30m-rnnt').Path

.\.venv\Scripts\python.exe -m vectoriis.modules.speech 'D:\recordings\call-001.wav' --call-id call-001 --model-dir $modelDir --output-dir apps\api\src\vectoriis\asr\outputs\new --recorded-at '2026-11-01T09:30:00+07:00'
```

Bỏ `--recorded-at` nếu không biết thời điểm ghi âm. Với nhiều file, gọi từng lần với ID và timestamp riêng, có thể dùng chung output directory. CLI in đường dẫn tuyệt đối của hai file được ghi.

## 6. Tích hợp vào agent bằng Python

Cài package bằng `python -m pip install -e ./apps/api` từ root repo, rồi dùng import `vectoriis.*`:

```python
from pathlib import Path
from vectoriis.modules.speech.pipeline import transcribe_file, write_hypothesis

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

## Mặc định xử lý file cuộc gọi (cập nhật sau N)

Các điểm đọc code theo thứ tự luồng:

- `pipeline.py`: điều phối tiền xử lý, chọn U1/U3, nhận dạng và hậu xử lý.
- `audio/diarization.py`: điều phối Reverb, Silero, embedding và gom cụm giọng.
- `audio/file_recovery_policy.py`: gom logic U1 và U3, gồm cổng VAD thích nghi,
  phát hiện cầu recovery và kiểm tra khác giọng. Các ngưỡng giữ như bản đã chấm.
- `audio/acoustic_recovery_policy.py`: chỉ re-export để tương thích import cũ,
  không chứa một bản sao thuật toán.
- `audio/speech_turns.py`: tạo vùng, giữ ranh giới và ghép các phần của lượt.
- `audio/zipformer_engine.py`: cắt audio có padding, giải mã, gán vai và gom lượt.
- `build_turns.py`, các module entity/callback/corrections: xử lý sau nhận dạng.

Các file re-export ở gốc `asr` phục vụ đường import cũ. Streaming và hậu xử lý
entity vẫn có trách nhiệm riêng; gom chúng vào diarization sẽ làm khó theo dõi hơn.

CLI `python -m vectoriis.modules.speech` và `transcribe_file()` mặc định bật diarization hai người,
phân đoạn Silero và U3. Hai biến sau mặc định là `1` cả khi chưa khai báo;
`config.env` cung cấp cùng cấu hình:

```dotenv
ASR_FILE_RECOVERY_ENABLED=1
ASR_FILE_ACOUSTIC_GATE_ENABLED=1
```

CLI nạp `.env` tại gốc dự án; biến đã đặt trong tiến trình được ưu tiên.
Đặt cờ thứ hai `0` để chạy U1; đặt cờ thứ nhất `0` để chạy E0.
`--no-diarization` tắt tách người; `--single-speaker-customer` khai báo một khách.
Upload giao diện vẫn truyền `diarization=False`, micro dùng OnlineRecognizer.
Beam mặc định 4 và padding 0,16 giây. Đây là cấu hình đã chọn, không đảm bảo
mọi audio mới đều khớp lượt GT. Benchmark K/N lưu cấu hình lịch sử;
guard hash của runner đóng băng sẽ yêu cầu ghi nhận phiên bản nguồn mới sau thay đổi này.

Y chọn ngưỡng ghép tiếp nối **sau ASR 0,6 giây** trên dev70. Ngưỡng gom vùng
trước ASR vẫn 0,5 giây; mọi điều kiện cùng giọng/bảo vệ phản hồi ngắn giữ nguyên.
Không cần khai báo hai cờ U1/U3 để bật; biến môi trường chỉ cần khi muốn tắt.

Xuất file nộp BTC là bước riêng, không đổi `text` hiển thị của pipeline:

```powershell
.\.venv\Scripts\python.exe -m vectoriis.modules.speech.btc_export --input outputs\hypotheses.json --output submission\hypotheses.json
```

T3b bắt đầu từ `raw_text`, chỉ sửa cách viết size trước số đọc có ngữ cảnh và
`cpod` thành `cod` trong ngữ cảnh thanh toán; giữ entity từ T1/T4, không đổi tên
về catalog hoặc tạo chữ số. Danh sách đầy đủ, giới hạn và phép chọn trên mẫu BTC
ở [báo cáo ASR](../../../../../../docs/reports/asr-report.md).
Script từ chối chữ số trong raw, entity list/object hoặc sai kiểu;
không đoán cách đọc/SĐT. Output phải chưa tồn tại. CLI benchmark đầy đủ, bảng số
và giới hạn được ghi tại `FINAL_SUMMARY.md` ở gốc dự án.

Entity được trích sau ASR bằng quy tắc có ngữ cảnh; không sửa `text`, `raw_text`,
vai hoặc timestamp. T1 (`return dase`) đã gộp trực tiếp vào extractor; biến
`ASR_ENTITY_CUE_RECOVERY_ENABLED` cũ không còn tác dụng. T4 bổ sung mã đơn OD
đọc rời, thời hạn đổi trả nghe lệch và miễn phí đổi size có bằng chứng.
Quy tắc suy tồn kho từ “còn/hết hạn” đã bị loại vì kích hoạt sai trên dev.
Giá trị đã có không bị ghi đè; chỉ chuyển `delivery_days` khi chứng minh cùng
cụm số đổi trả bị regex giao hàng nhận nhầm. Chi tiết phép đo và giới hạn mẫu
nằm trong [báo cáo ASR](../../../../../../docs/reports/asr-report.md).

## 7. Kiểm thử và giới hạn

```powershell
.\.venv\Scripts\python.exe -m pytest apps\api\tests\unit\test_asr_pipeline.py -q -p no:cacheprovider
```

Kiểm thử bao gồm chuyển stereo 48 kHz sang mono 16 kHz, bỏ qua sidecar TTS, vai unknown, timestamp có múi giờ, callback tương đối, tiền/SĐT, tên `hypotheses.json`, gộp nhiều cuộc và từ chối ID trùng.

## 8. Audio D01–D04 và chấm bằng script BTC

BTC không phát audio cho bộ public; đội tự sinh từ `asr/ground_truth.json` (kịch bản đọc: `asr/kich-ban-audio-public-D01-D04.docx`). Chạy từ gốc repo:

```powershell
cd reference/asr
python make_audio.py --dry-run                          # xem bảng phân giọng, không gọi TTS
python make_audio.py --backend edge --distinct always   # không cần key, pip install edge-tts
python make_audio.py --backend gemini                   # cần GEMINI_API_KEY
python make_audio.py --backend recorded --recordings recordings\   # ghép bản thu thành viên
```

Kết quả là `audio/<id>.wav` và `audio/<id>.segments.json` cạnh `ground_truth.json`. Chạy CLI ASR cho từng file với `--call-id D01` (…`D04`), chép `hypotheses.json` vào cùng thư mục rồi `python ..\eval
eference_eval.py --asr .` để có WER/CER, entity accuracy và diarization. Số đo trên audio TTS hoặc audio tự thu chỉ để phân tích lỗi, không dùng xếp hạng. Bộ tự làm: M1 tổng ≥ 40 cuộc và ≥ 60 phút (M2: ≥ 100 cuộc, ≥ 3 giờ), được trộn TTS và giọng thành viên, không dùng ghi âm khách thật; ghi rõ vùng miền còn thiếu.

Quy tắc entity của BTC:

- Trường được nhắc nhiều giá trị là list trong ground truth (`entities_multi`); hypothesis khớp một phần tử bất kỳ là đúng. Pipeline luôn xuất **một giá trị vô hướng** mỗi trường. `phone` và `order_id` mâu thuẫn thì bỏ trường đó, không chọn một giá trị. Địa chỉ chỉ giữ khi mọi mention cùng một chỗ; khi đó ưu tiên bản có “đường” hoặc “phố”.
- Bản chặt theo lượt ghép `turns[].idx` của hypothesis với ground truth. `idx` hiện là số thứ tự segment ASR (segment rỗng bị bỏ qua), nên chỉ báo cáo `entity_accuracy_per_turn` khi segment khớp một-một với lượt thoại.

Các quy tắc chuẩn hóa, suy luận vai và entity giữ giới hạn của nguồn. Một key tiền có thể chỉ giữ một giá trị tổng hợp; lỗi ASR có thể còn trong `text`. Danh mục sản phẩm đọc từ Supabase và cache 5 phút; thiếu kết nối thì bước gắn SKU báo lỗi. Không dùng transcript tham chiếu để sửa kết quả audio mới.
