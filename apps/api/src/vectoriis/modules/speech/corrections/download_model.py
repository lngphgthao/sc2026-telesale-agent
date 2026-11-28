"""Download a pinned Qwen GGUF into the repo-local, Git-ignored model directory."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil

from .qwen_client import DEFAULT_MODEL, MODEL_NAME


REVISION = "23749fefcc72300e3a2ad315e1317431b06b590a"
SHA256 = "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031"
URL = f"https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/resolve/{REVISION}/{MODEL_NAME}"


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Provision the pinned ASR Qwen GGUF.")
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--from-file", type=Path, help="Copy an existing GGUF with the expected SHA256")
    args = parser.parse_args()
    target = args.output.expanduser().resolve()
    if target.is_file() and digest(target) == SHA256:
        print(f"Qwen ready: {target}")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    if args.from_file:
        shutil.copyfile(args.from_file, partial)
    else:
        import requests

        # The model is large. Resume only when the server explicitly honors Range.
        offset = partial.stat().st_size if partial.exists() else 0
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        with requests.get(URL, headers=headers, stream=True, timeout=(15, 120)) as response:
            response.raise_for_status()
            resume = offset and response.status_code == 206
            mode = "ab" if resume else "wb"
            downloaded = offset if resume else 0
            next_report = ((downloaded // (64 * 1024 * 1024)) + 1) * 64 * 1024 * 1024
            with partial.open(mode) as handle:
                for chunk in response.iter_content(chunk_size=4 * 1024 * 1024):
                    if chunk:
                        handle.write(chunk)
                        downloaded += len(chunk)
                        if downloaded >= next_report:
                            print(f"Downloaded {downloaded // (1024 * 1024)} MiB", flush=True)
                            next_report += 64 * 1024 * 1024
    if digest(partial) != SHA256:
        parser.exit(1, f"Qwen SHA256 mismatch: {partial}. Check the download and retry.\n")
    os.replace(partial, target)
    print(f"Qwen ready: {target}")


if __name__ == "__main__":
    main()
