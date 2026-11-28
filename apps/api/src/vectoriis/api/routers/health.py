import os

from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()


@router.get("/health")
def health_check():
    return {"status": "ok", "service": "SUDO CODE 2026 Harness Agent API"}


def rag_readiness() -> dict:
    """Check the pieces the question-level retriever needs. Only used when RAG_RETRIEVER=combo."""
    from vectoriis.modules.knowledge.rag import index_manifest

    try:
        from vectoriis.bootstrap import get_shared_connections
        store = get_shared_connections().vector_store
        return index_manifest.readiness(store)
    except Exception:
        return {"ready": False, "checks": {"rag_index": False}}


@router.get("/health/ready")
def readiness():
    if os.getenv("RAG_RETRIEVER", "legacy").strip().lower() != "combo":
        return {"ready": True, "retriever": "legacy"}
    report = rag_readiness()
    return JSONResponse(report, status_code=200 if report["ready"] else 503)
