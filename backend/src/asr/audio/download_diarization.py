"""Provision sherpa-onnx speaker models into the Git-ignored .models folder."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import tarfile

import requests

from .diarization import EMBEDDING_MODEL, SEGMENTATION_MODEL


SEGMENTATION_ARCHIVE = "sherpa-onnx-reverb-diarization-v1.tar.bz2"
SEGMENTATION_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/"
                    "speaker-segmentation-models/" + SEGMENTATION_ARCHIVE)
EMBEDDING_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/"
                 "speaker-recongition-models/" + EMBEDDING_MODEL.name)
MEMBER = "sherpa-onnx-reverb-diarization-v1/model.onnx"
ARCHIVE_SHA256 = "615761e980be1688da0ef81618c056134d63aa55ea0a5f1494c47393b9398eab"
SEGMENTATION_SHA256 = "8249e2e323f8fb0566a387d94b40a73d0b75d54ee60d02dcd729a56a5ba8ecea"
EMBEDDING_SHA256 = "1a331345f04805badbb495c775a6ddffcdd1a732567d5ec8b3d5749e3c7a5e4b"


def _verified(path: Path, expected: str) -> bool:
    if not path.is_file():
        return False
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(4 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest() == expected


def _download(url: str, target: Path, expected_hash: str | None = None) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    offset = partial.stat().st_size if partial.exists() else 0
    with requests.get(url, headers={"Range": f"bytes={offset}-"} if offset else {},
                      stream=True, timeout=(20, 120)) as response:
        response.raise_for_status()
        mode = "ab" if offset and response.status_code == 206 else "wb"
        with partial.open(mode) as output:
            for chunk in response.iter_content(4 * 1024 * 1024):
                if chunk:
                    output.write(chunk)
    if partial.stat().st_size < 1024 * 1024:
        raise RuntimeError(f"Speaker model download is incomplete: {partial}")
    if expected_hash and not _verified(partial, expected_hash):
        raise RuntimeError(f"Speaker model SHA256 mismatch: {partial}")
    partial.replace(target)


def main() -> None:
    parser = argparse.ArgumentParser(description="Install offline sherpa-onnx speaker models.")
    parser.add_argument("--segmentation-model", type=Path, default=SEGMENTATION_MODEL)
    parser.add_argument("--embedding-model", type=Path, default=EMBEDDING_MODEL)
    args = parser.parse_args()
    segmentation = args.segmentation_model.expanduser().resolve()
    embedding = args.embedding_model.expanduser().resolve()
    if not _verified(segmentation, SEGMENTATION_SHA256):
        archive = segmentation.parent.parent / SEGMENTATION_ARCHIVE
        if not _verified(archive, ARCHIVE_SHA256):
            _download(SEGMENTATION_URL, archive, ARCHIVE_SHA256)
        with tarfile.open(archive, "r:bz2") as bundle:
            member = bundle.getmember(MEMBER)
            if not member.isfile() or member.size < 1024 * 1024:
                raise RuntimeError("Invalid diarization segmentation archive")
            source = bundle.extractfile(member)
            if source is None:
                raise RuntimeError("Segmentation model missing from archive")
            segmentation.parent.mkdir(parents=True, exist_ok=True)
            partial = segmentation.with_suffix(".part")
            with source, partial.open("wb") as output:
                while chunk := source.read(4 * 1024 * 1024):
                    output.write(chunk)
            if not _verified(partial, SEGMENTATION_SHA256):
                raise RuntimeError("Segmentation model SHA256 mismatch")
            partial.replace(segmentation)
            license_file = bundle.extractfile("sherpa-onnx-reverb-diarization-v1/LICENSE")
            if license_file is not None:
                with license_file:
                    (segmentation.parent / "LICENSE").write_bytes(license_file.read())
        archive.unlink()
    if not _verified(embedding, EMBEDDING_SHA256):
        _download(EMBEDDING_URL, embedding, EMBEDDING_SHA256)
    print(f"Diarization models ready: {segmentation}; {embedding}")


if __name__ == "__main__":
    main()
