"""Bước khởi tạo của Docker Compose: tải model và dựng index RAG. Chạy lại nhiều lần được.

Database đã được service `migrate` chuẩn bị trước. Không xóa dữ liệu nào.
"""
from __future__ import annotations

import os
import subprocess
import sys

from vectoriis.paths import REPO_ROOT as ROOT

# Model chỉ cần cho ghi âm: tải lỗi thì cảnh báo, không chặn chat và eval.
ASR_DOWNLOADS = (
    ("scripts/download_models.py",),
    ("-m", "vectoriis.modules.speech.streaming.download_model"),
)


def step(message: str) -> None:
    print(f"[init] {message}", flush=True)


def download_asr() -> None:
    for command in ASR_DOWNLOADS:
        step(f"ASR models: {command[-1]}")
        if subprocess.run([sys.executable, *command], cwd=ROOT).returncode != 0:
            step("WARNING: ASR model download failed; recording upload will not work until it succeeds")


def main() -> int:
    download_asr()

    from vectoriis.integrations.embeddings import bge_embedder
    if bge_embedder.enabled():
        step("embedding model BGE-M3 (first run downloads about 2.3 GB)")
        bge_embedder.warm()

    from vectoriis_eval.run_eval import index_is_ready, prepare_index
    prepare_index()
    if os.getenv("RAG_RETRIEVER", "").strip().lower() == "combo" and not index_is_ready():
        step("RAG index is still not ready")
        return 1
    step("done")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
