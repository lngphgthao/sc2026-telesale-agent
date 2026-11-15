"""Set up the local Python environment and ASR model files in one command."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(*args: str, python: Path | None = None) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "backend")
    command = [str(python or VENV_PYTHON), *args]
    print("Running:", " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, env=env, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Install backend packages and local Zipformer weights.")
    parser.add_argument("--with-vad", action="store_true",
                        help="Also download Silero VAD for the optional file-audio segmentation mode.")
    parser.add_argument("--with-qwen", action="store_true",
                        help="Install local llama.cpp runtime on Windows and download the optional Qwen ASR selector.")
    parser.add_argument("--with-diarization", action="store_true",
                        help="Download sherpa-onnx speaker segmentation and embedding models for file audio.")
    parser.add_argument("--skip-pip", action="store_true",
                        help="Reuse already installed Python packages; useful when rerunning setup.")
    args = parser.parse_args()

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        parser.exit(1, "FFmpeg is missing from PATH. Install FFmpeg, reopen the terminal, and rerun setup.\n")
    try:
        subprocess.run([ffmpeg, "-version"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True)
    except subprocess.CalledProcessError:
        parser.exit(1, "FFmpeg was found but could not run. Fix FFmpeg and rerun setup.\n")

    if not VENV_PYTHON.is_file():
        print("Creating .venv", flush=True)
        subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")],
                       cwd=ROOT, check=True)
    if not args.skip_pip:
        run("-m", "pip", "install", "-r", "backend/requirements.txt")

    run("-m", "src.asr.download_model")
    run("-m", "src.asr.streaming.download_model")
    if args.with_vad or args.with_diarization:
        run("-m", "src.asr.audio.download_vad")
    if args.with_diarization:
        run("-m", "src.asr.audio.download_diarization")
    if args.with_qwen:
        # Import from the project's backend without requiring a separate shell command.
        sys.path.insert(0, str(ROOT / "backend"))
        from src.asr.corrections.qwen_client import locate_server

        if not locate_server():
            winget = shutil.which("winget") if os.name == "nt" else None
            if not winget:
                parser.exit(1, "llama-server is missing. Install llama.cpp, then rerun with --with-qwen.\n")
            subprocess.run([winget, "install", "llama.cpp",
                            "--accept-source-agreements", "--accept-package-agreements"],
                           cwd=ROOT, check=True)
        if not locate_server():
            parser.exit(1, "llama-server was installed but not found. Reopen the terminal and rerun setup.\n")
        run("-m", "src.asr.corrections.download_model")

    print("ASR setup complete. Model paths for backend .env:")
    print("ASR_MODEL_DIR=.models/zipformer-30m-rnnt")
    print("ASR_STREAM_MODEL_DIR=.models/zipformer-30m-rnnt-streaming")
    if args.with_vad:
        print("ASR_VAD_MODEL_PATH=.models/silero-vad/silero_vad.onnx")
        print("ASR_SEGMENTATION_METHOD=silero  # optional; default is silence")
    if args.with_diarization:
        print("Speaker models installed. Use --diarization in the ASR CLI for evaluation media.")
    if args.with_qwen:
        print("Qwen will activate automatically on the next backend start; set ASR_QWEN_ENABLED=false to disable.")


if __name__ == "__main__":
    main()
