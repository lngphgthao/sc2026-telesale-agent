"""Convert a source file to a separate mono 16 kHz PCM16 WAV with FFmpeg."""
from pathlib import Path
import json
import subprocess

import soundfile as sf


def preprocess_audio(input_wav: Path, output_wav: Path, *,
                     audio_stream_index: int | None = None) -> Path:
    input_wav, output_wav = Path(input_wav).resolve(), Path(output_wav).resolve()
    if not input_wav.is_file():
        raise FileNotFoundError(input_wav)
    if input_wav == output_wav:
        raise ValueError("Preprocessed output must differ from source audio")
    if audio_stream_index is not None and audio_stream_index < 0:
        raise ValueError("audio_stream_index must be nonnegative")
    probe = subprocess.run([
        "ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
        "stream=index", "-of", "json", str(input_wav),
    ], check=True, capture_output=True, text=True)
    streams = json.loads(probe.stdout).get("streams", [])
    if not streams:
        raise ValueError("Input has no audio stream")
    if audio_stream_index is None:
        if len(streams) > 1:
            raise ValueError("Input has multiple audio streams; choose --audio-stream-index")
        audio_stream_index = 0
    if audio_stream_index >= len(streams):
        raise ValueError(f"audio_stream_index {audio_stream_index} is out of range")
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-n", "-i", str(input_wav),
        "-map", f"0:a:{audio_stream_index}", "-vn",
        "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(output_wav),
    ], check=True, capture_output=True)
    info = sf.info(str(output_wav))
    if info.frames == 0 or info.samplerate != 16000 or info.channels != 1:
        raise ValueError("Decoded audio is empty or not mono 16 kHz")
    return output_wav
