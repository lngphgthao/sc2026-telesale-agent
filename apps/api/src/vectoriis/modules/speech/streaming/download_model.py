"""Download the pinned online model without placing weights in Git."""
from __future__ import annotations

import argparse
from vectoriis.paths import REPO_ROOT
from pathlib import Path

from .recognizer import FILES, REPO, REVISION

DEFAULT = REPO_ROOT / ".models" / "zipformer-30m-rnnt-streaming"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=DEFAULT)
    args = parser.parse_args()
    from huggingface_hub import snapshot_download

    path = args.output_dir.resolve()
    missing = [name for name in FILES if not (path / name).is_file() or (path / name).stat().st_size == 0]
    if missing:
        snapshot_download(repo_id=REPO, revision=REVISION, allow_patterns=list(FILES), local_dir=path)
        missing = [name for name in FILES if not (path / name).is_file() or (path / name).stat().st_size == 0]
    if missing:
        parser.error("Missing model files: " + ", ".join(missing))
    print(f"ASR_STREAM_MODEL_DIR={path.as_posix()}")


if __name__ == "__main__":
    main()
