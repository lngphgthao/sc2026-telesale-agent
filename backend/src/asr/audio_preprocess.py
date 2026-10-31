"""Convert a source file to a separate mono 16 kHz PCM16 WAV with FFmpeg."""
from pathlib import Path
import subprocess


def preprocess_audio(input_wav: Path, output_wav: Path) -> Path:
    input_wav, output_wav = Path(input_wav).resolve(), Path(output_wav).resolve()
    if not input_wav.is_file():
        raise FileNotFoundError(input_wav)
    if input_wav == output_wav:
        raise ValueError("Preprocessed output must differ from source audio")
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-n", "-i", str(input_wav),
        "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(output_wav),
    ], check=True, capture_output=True)
    return output_wav
