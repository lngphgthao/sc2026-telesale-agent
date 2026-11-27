"""Set up the local Python environment and ASR model files in one command."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
MODEL_ROOT = ROOT / '.models'
VAD = MODEL_ROOT / 'silero-vad/silero_vad.onnx'
SPEAKER_ROOT = MODEL_ROOT / 'speaker-diarization'
SEGMENTATION = SPEAKER_ROOT / 'sherpa-onnx-reverb-diarization-v1/model.onnx'
EMBEDDING = SPEAKER_ROOT / '3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx'
RELEASE = 'https://github.com/k2-fsa/sherpa-onnx/releases/download/'



def verified(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    digest = hashlib.sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(4 * 1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest() == expected


def download(url: str, path: Path, expected: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if verified(path, expected):
        print(f'Already verified: {path}', flush=True)
        return
    partial = path.with_name(path.name + '.download')
    try:
        with urlopen(url, timeout=120) as source, partial.open('wb') as output:
            shutil.copyfileobj(source, output, length=4 * 1024 * 1024)
        if not verified(partial, expected):
            raise RuntimeError(f'SHA-256 mismatch: {path}')
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


def install_vad() -> None:
    download(RELEASE + 'asr-models/silero_vad.onnx', VAD,
             '9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6')


def install_diarization() -> None:
    digest = '8249e2e323f8fb0566a387d94b40a73d0b75d54ee60d02dcd729a56a5ba8ecea'
    if not verified(SEGMENTATION, digest):
        archive = SPEAKER_ROOT / 'sherpa-onnx-reverb-diarization-v1.tar.bz2'
        download(RELEASE + 'speaker-segmentation-models/' + archive.name, archive,
                 '615761e980be1688da0ef81618c056134d63aa55ea0a5f1494c47393b9398eab')
        with tarfile.open(archive, 'r:bz2') as bundle:
            member = bundle.getmember('sherpa-onnx-reverb-diarization-v1/model.onnx')
            if not member.isfile() or member.size < 1024 * 1024:
                raise RuntimeError('Invalid diarization archive')
            source = bundle.extractfile(member)
            if source is None:
                raise RuntimeError('Segmentation model missing from archive')
            SEGMENTATION.parent.mkdir(parents=True, exist_ok=True)
            partial = SEGMENTATION.with_name(SEGMENTATION.name + '.download')
            try:
                with source, partial.open('wb') as output:
                    shutil.copyfileobj(source, output, length=4 * 1024 * 1024)
                if not verified(partial, digest):
                    raise RuntimeError('Segmentation model SHA-256 mismatch')
                partial.replace(SEGMENTATION)
            finally:
                partial.unlink(missing_ok=True)
            try:
                license_file = bundle.extractfile('sherpa-onnx-reverb-diarization-v1/LICENSE')
            except KeyError:
                license_file = None
            if license_file:
                with license_file:
                    (SEGMENTATION.parent / 'LICENSE').write_bytes(license_file.read())
        archive.unlink()
    else:
        print(f'Already verified: {SEGMENTATION}', flush=True)
    download(RELEASE + 'speaker-recongition-models/' + EMBEDDING.name, EMBEDDING,
             '1a331345f04805badbb495c775a6ddffcdd1a732567d5ec8b3d5749e3c7a5e4b')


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
        install_vad()
    if args.with_diarization:
        install_diarization()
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

    # Verify in the project venv, one component per process to release model memory.
    checks = [
        ("offline ASR", "from src.asr.audio.zipformer_engine import ZipFormerEngine; from pathlib import Path; ZipFormerEngine(Path('.models/zipformer-30m-rnnt')).load_model()"),
        ("streaming ASR", "from src.asr.streaming.recognizer import load_recognizer; load_recognizer('.models/zipformer-30m-rnnt-streaming')"),
    ]
    if args.with_vad or args.with_diarization:
        checks.append(("Silero VAD", "import sherpa_onnx; c=sherpa_onnx.VadModelConfig(); c.silero_vad.model='.models/silero-vad/silero_vad.onnx'; c.sample_rate=16000; sherpa_onnx.VoiceActivityDetector(c, buffer_size_in_seconds=35)"))
    if args.with_diarization:
        checks.append(("diarization", "from src.asr.audio.diarization import _Models, SEGMENTATION_MODEL, EMBEDDING_MODEL; _Models(str(SEGMENTATION_MODEL), str(EMBEDDING_MODEL), 2)"))
    for name, code in checks:
        print(f"Checking {name}...", flush=True)
        try:
            run("-c", code)
        except subprocess.CalledProcessError:
            parser.exit(1, f"Failed to load {name}; check the error above and rerun setup.\n")
        print(f"Ready: {name}", flush=True)

    print("ASR setup complete. Model paths for backend .env:")
    print("ASR_MODEL_DIR=.models/zipformer-30m-rnnt")
    print("ASR_STREAM_MODEL_DIR=.models/zipformer-30m-rnnt-streaming")
    if args.with_vad or args.with_diarization:
        print("ASR_VAD_MODEL_PATH=.models/silero-vad/silero_vad.onnx")
        print("ASR_SEGMENTATION_METHOD=silero  # optional; default is silence")
    if args.with_diarization:
        print("Speaker models installed. Use --diarization in the ASR CLI for evaluation media.")
    if args.with_qwen:
        print("Qwen will activate automatically on the next backend start; set ASR_QWEN_ENABLED=false to disable.")


if __name__ == "__main__":
    main()
