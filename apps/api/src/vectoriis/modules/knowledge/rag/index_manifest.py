"""Index manifest: which versioned collection each alias names, and how it was built."""
import json
import os
import time
import tempfile
from copy import deepcopy
from vectoriis.paths import API_ROOT
from pathlib import Path
from typing import Any, Dict, Optional

CHUNKER_VERSION = "combo-x1.1"


def index_dir() -> Path:
    configured = os.getenv("RAG_INDEX_DIR")
    if configured:
        return Path(configured)
    return API_ROOT / "data" / "rag_index"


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
    manifest = json.loads(path.read_text(encoding="utf-8"))
    for entry in manifest.get("collections", {}).values():
        # Older manifests contain absolute paths from the machine that built them.
        if entry.get("collection"):
            entry["bm25_dir"] = str(bm25_dir(entry["collection"], root))
    return manifest


def write_manifest(manifest: Dict[str, Any], root: Optional[Path] = None) -> None:
    path = manifest_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = deepcopy(manifest)
    saved["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    for entry in saved.get("collections", {}).values():
        entry["bm25_dir"] = f"bm25/{entry['collection']}"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(saved, handle, ensure_ascii=False, indent=2)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def bm25_dir(collection: str, root: Optional[Path] = None) -> Path:
    return (root or index_dir()) / "bm25" / collection


def embedding_config() -> Dict[str, Any]:
    """Index identity without loading model weights or calling an API."""
    from vectoriis.integrations.embeddings import bge_embedder

    vectors = {}
    if not bge_embedder.primary_is_bge():
        vectors["dense"] = {"model": os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
                            "dimension": int(os.getenv("OPENAI_EMBEDDING_DIMENSION", "1536"))}
    if bge_embedder.enabled():
        vectors[bge_embedder.VECTOR_NAME] = {
            "model": os.getenv("BGE_M3_MODEL", bge_embedder.DEFAULT_MODEL),
            "dimension": bge_embedder.DEFAULT_DIMENSION,
            "max_length": int(os.getenv("BGE_M3_MAX_LENGTH", "512")),
        }
    return vectors


def collection_is_ready(logical: str, entry: Dict[str, Any], store: Any,
                        root: Optional[Path] = None) -> bool:
    """Verify both halves of the index; never treat a manifest as stored data."""
    from vectoriis.integrations.embeddings.bm25s_embedder import BM25SparseEmbedder

    if not entry or entry.get("embedding_config") != embedding_config():
        return False  # Old manifests need one rebuild to record the model identity.
    if entry.get("chunker_version") != CHUNKER_VERSION:
        return False
    collection = entry["collection"]
    try:
        BM25SparseEmbedder(index_dir=str(bm25_dir(collection, root)), strict=True)
        if store.resolve_alias(alias_name(logical)) != collection:
            return False
        info = store.client.get_collection(collection)
        vectors = info.config.params.vectors
        if not isinstance(vectors, dict) or any(
            name not in vectors or vectors[name].size != spec["dimension"]
            for name, spec in embedding_config().items()
        ):
            return False
        if "sparse" not in (info.config.params.sparse_vectors or {}):
            return False
        return store.client.count(collection, exact=True).count == entry.get("count")
    except Exception:
        return False


def readiness(store: Any, root: Optional[Path] = None) -> Dict[str, Any]:
    manifest = read_manifest(root)
    checks = {name: collection_is_ready(name, manifest.get("collections", {}).get(name), store, root)
              for name in ("policies", "products", "internal")}
    checks["embedding_configured"] = "dense_bge" in embedding_config() or bool(os.getenv("OPENAI_API_KEY"))
    return {"ready": all(checks.values()), "checks": checks}
