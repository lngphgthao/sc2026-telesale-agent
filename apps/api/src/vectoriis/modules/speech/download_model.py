"""Provision the pinned local Zipformer weights without committing binaries."""

from __future__ import annotations

import argparse
from vectoriis.paths import REPO_ROOT
from pathlib import Path
import shutil

from .zipformer_engine import MODEL_FILES, MODEL_REPO, MODEL_REVISION


DEFAULT_MODEL_DIR = REPO_ROOT / ".models" / "zipformer-30m-rnnt"


def missing_files(model_dir: Path) -> list[str]:
    return [name for name in MODEL_FILES if not (model_dir / name).is_file() or (model_dir / name).stat().st_size == 0]


def main() -> None:
    parser = argparse.ArgumentParser(description="Download the pinned Zipformer RNNT model for local ASR.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--offline", action="store_true", help="Use only files already in the Hugging Face cache.")
    parser.add_argument("--from-dir", type=Path, help="Copy four required files from an existing local model folder.")
    args = parser.parse_args()

    model_dir = args.output_dir.expanduser().resolve()
    if args.from_dir:
        source = args.from_dir.expanduser().resolve()
        missing = missing_files(source)
        if missing:
            parser.exit(1, f"Source model incomplete at {source}: {', '.join(missing)}\n")
        model_dir.mkdir(parents=True, exist_ok=True)
        if source != model_dir:
            for name in MODEL_FILES:
                shutil.copy2(source / name, model_dir / name)
    elif missing_files(model_dir):
        from huggingface_hub import snapshot_download

        snapshot_download(
            repo_id=MODEL_REPO,
            revision=MODEL_REVISION,
            allow_patterns=list(MODEL_FILES),
            local_dir=model_dir,
            local_files_only=args.offline,
        )

    missing = missing_files(model_dir)
    if missing:
        parser.exit(1, f"Model incomplete at {model_dir}: {', '.join(missing)}\n")
    print(f"Model ready: {model_dir}")
    print(f"ASR_MODEL_DIR={model_dir.as_posix()}")


if __name__ == "__main__":
    main()
