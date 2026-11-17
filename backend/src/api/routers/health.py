import os

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()


@router.get("/health")
def health_check():
    return {"status": "ok", "service": "SUDO CODE 2026 Harness Agent API"}


def rag_readiness() -> dict:
    """Check the pieces the question-level retriever needs. Only used when RAG_RETRIEVER=combo."""
    from src.memory.semantic_rag import index_manifest

    checks: dict = {}
    manifest = index_manifest.read_manifest()
    for logical in ("policies", "products", "internal"):
        entry = manifest.get("collections", {}).get(logical)
        checks[f"manifest.{logical}"] = bool(entry)
        checks[f"bm25.{logical}"] = bool(entry and os.path.isdir(entry["bm25_dir"]))
    try:
        from src.config import get_shared_connections
        store = get_shared_connections().vector_store
        checks["qdrant"] = all(
            store.resolve_alias(index_manifest.alias_name(name)) for name in ("policies", "products", "internal")
        )
    except Exception:
        checks["qdrant"] = False
    checks["openai_key"] = bool(os.getenv("OPENAI_API_KEY"))
    # Ready when the index is complete and an OpenAI key is configured.
    index_ok = all(value for key, value in checks.items() if key.startswith(("manifest.", "bm25.")) or key == "qdrant")
    return {"ready": bool(index_ok and checks["openai_key"]), "checks": checks}


@router.get("/health/ready")
def readiness():
    if os.getenv("RAG_RETRIEVER", "legacy").strip().lower() != "combo":
        return {"ready": True, "retriever": "legacy"}
    report = rag_readiness()
    return JSONResponse(report, status_code=200 if report["ready"] else 503)
