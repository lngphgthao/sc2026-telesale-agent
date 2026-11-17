"""Index manifest: which versioned collection each alias names, and how it was built."""
import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

CHUNKER_VERSION = "combo-x1.1"


def index_dir() -> Path:
    configured = os.getenv("RAG_INDEX_DIR")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[3] / "data" / "rag_index"


def prefix() -> str:
    return os.getenv("RAG_COLLECTION_PREFIX", "")


def alias_name(logical: str) -> str:
    return f"{prefix()}{logical}"


def manifest_path(root: Optional[Path] = None) -> Path:
    return (root or index_dir()) / f"{prefix()}manifest.json"


def read_manifest(root: Optional[Path] = None) -> Dict[str, Any]:
    path = manifest_path(root)
    if not path.is_file():
        return {"collections": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def write_manifest(manifest: Dict[str, Any], root: Optional[Path] = None) -> None:
    path = manifest_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def bm25_dir(collection: str, root: Optional[Path] = None) -> Path:
    return (root or index_dir()) / "bm25" / collection
