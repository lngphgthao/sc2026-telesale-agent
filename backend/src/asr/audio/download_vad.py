"""Download sherpa-onnx's Silero VAD checkpoint outside Git."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from urllib.request import urlopen

URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx"
SHA256 = "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"
DEFAULT = Path(__file__).resolve().parents[4] / ".models" / "silero-vad" / "silero_vad.onnx"


def _verified(path: Path) -> bool:
    if not path.is_file():
        return False
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest() == SHA256


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT)
    args = parser.parse_args()
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if _verified(output):
        print(output)
        return
    temp = output.with_suffix(".download")
    try:
        with urlopen(URL, timeout=60) as source, temp.open("wb") as target:
            while chunk := source.read(1024 * 1024):
                target.write(chunk)
        if not _verified(temp):
            raise RuntimeError("Downloaded VAD model SHA-256 does not match the tested checkpoint")
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
    print(output)


if __name__ == "__main__":
    main()
