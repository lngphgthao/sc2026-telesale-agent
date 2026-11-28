import logging
import os
import hashlib
from vectoriis.paths import PACKAGE_ROOT
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from vectoriis.settings import load_env_files

load_env_files()
from vectoriis.eval.environment import load_local_settings
load_local_settings()
from vectoriis.bootstrap import close_shared_connections, get_shared_connections
from vectoriis.api.dependencies import assert_public_auth_configured, require_internal_token
from vectoriis.api.errors import install_error_handlers
from vectoriis.api.routers import catalog, chat, customers, evaluation, health, knowledge_gaps, products, sessions, transcriptions
from vectoriis.agent.builder import close_graph_checkpointer, initialize_graph_checkpointer
from vectoriis.agent.nodes.persistence_nodes import close_working_memory_store
from vectoriis.integrations.mcp import mount_mcp

logger = logging.getLogger(__name__)
trace_logger = logging.getLogger("vectoriis.agent.trace")
_PROBE_PATHS = {"/", "/json/version"}


class ProbeAccessFilter(logging.Filter):
    """Drop the local probes that are not part of this API."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and args[1] == "GET":
            path = str(args[2]).split("?", 1)[0]
            if path in _PROBE_PATHS:
                return False
        return True


def silence_probe_access_log() -> None:
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(item, ProbeAccessFilter) for item in access.filters):
        access.addFilter(ProbeAccessFilter())


_CLIENT_LOGGERS = (
    "httpx",
    "httpcore",
    "hpack",
    "h2",
    "postgrest",
    "gotrue",
    "supabase",
    "realtime",
    "storage3",
    "qdrant_client",
    "qdrant_client.http",
    "sqlalchemy.pool",
    "vectoriis.modules.memory.database_metrics.TimedQueuePool",
)


def cors_origins() -> list[str]:
    """Browser origins allowed to call the API. Never ``*``."""
    raw = os.getenv("FRONTEND_ORIGIN", "http://localhost:3000,http://localhost:3001")
    origins = [item.strip() for item in raw.split(",") if item.strip() and item.strip() != "*"]
    if not origins:
        raise RuntimeError("FRONTEND_ORIGIN must list explicit origins, not *")
    return origins


def configure_backend_logging() -> None:
    """Keep one-line app logs. Client libraries must not print every HTTP call."""
    for name in _CLIENT_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    root = logging.getLogger()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
    for handler in list(root.handlers):
        if type(handler).__name__ == "RichHandler" or type(handler).__module__.startswith("rich."):
            root.removeHandler(handler)
    if not any(isinstance(handler, logging.StreamHandler) for handler in root.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(formatter)
        root.addHandler(handler)
    else:
        for handler in root.handlers:
            if isinstance(handler, logging.StreamHandler):
                handler.setFormatter(formatter)


def _model_name(client: Any) -> str:
    if client is None:
        return "none"
    return str(
        getattr(client, "model", None)
        or getattr(client, "model_name", None)
        or "unknown"
    )


def warm_local_embedder() -> None:
    """Load BGE-M3 at startup when it is the embedder or the OpenAI fallback.

    A cold load takes tens of seconds on CPU: left to the first outage it would eat that turn's budget.
    """
    try:
        from vectoriis.integrations.embeddings.bge_embedder import enabled, warm
        if enabled():
            warm()
    except Exception:
        logger.warning("BGE-M3 warmup failed", exc_info=True)
    warm_retrieval()


def warm_retrieval() -> None:
    """Open the search indexes (BM25, Qdrant, catalog) once, so the first customer search does not.

    The first catalog.search of a fresh process took 2-4.5 s against about 0.2 s afterwards."""
    try:
        from vectoriis.modules.commerce.repository import _get_catalog_engine, rag_combo_enabled
        if not rag_combo_enabled():
            return
        engine = _get_catalog_engine()
        engine.search_products("máy lọc không khí")
        engine.retriever.retrieve_policies("đổi trả")
    except Exception:
        logger.warning("Retrieval warmup failed", exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from vectoriis.agent.guardrails.privacy import install_log_filter
    configure_backend_logging()
    install_log_filter()
    from vectoriis.api.gateway.pii_tagging import install_access_log_filter
    install_access_log_filter()
    assert_public_auth_configured()
    if not os.getenv("BACKEND_INTERNAL_TOKEN", "").strip():
        logger.warning(
            "BACKEND_INTERNAL_TOKEN is empty; /api routes are open. Set it before a shared or public deploy."
        )
    silence_probe_access_log()
    app.state.shared_connections = get_shared_connections()
    try:
        initialize_graph_checkpointer()
        try:
            from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store
            get_postgres_memory_store().warm_pool()
        except Exception:
            logger.warning("Postgres pool warmup failed", exc_info=True)
        warm_local_embedder()
        from vectoriis.bootstrap import PROVIDER_ORDER, deepseek_llm, openai_llm

        trace_logger.info(
            "[SERVER] startup trace_level=%s llm_order=%s deepseek=%s openai=%s",
            os.getenv("GRAPH_TRACE_LEVEL", "info"),
            ",".join(PROVIDER_ORDER),
            _model_name(deepseek_llm),
            _model_name(openai_llm),
        )
        from vectoriis.modules.conversations.session_idle import start_idle_sweeper, stop_idle_sweeper
        start_idle_sweeper()
        try:
            yield
        finally:
            stop_idle_sweeper()
    finally:
        close_graph_checkpointer()
        close_working_memory_store()
        app.state.shared_connections = None
        close_shared_connections()
        from vectoriis.integrations.langfuse.tracing import flush_traces
        flush_traces()


_production = os.getenv("ENV", "development").strip().lower() == "production"
app = FastAPI(
    title="SC2026 - Telesale Harness Agent API",
    description="Harness Agent hỗ trợ telesale e-commerce đa phiên, đa kênh",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if _production else "/docs",
    redoc_url=None if _production else "/redoc",
    openapi_url=None if _production else "/openapi.json",
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)
install_error_handlers(app)


from vectoriis.agent.timing import RequestTimingMiddleware

app.add_middleware(RequestTimingMiddleware)

_api = {"prefix": "/api", "dependencies": [Depends(require_internal_token)]}
app.include_router(health.router, tags=["Health"])
app.include_router(sessions.router, tags=["Sessions"], **_api)
app.include_router(customers.router, tags=["Customers"], **_api)
app.include_router(products.router, tags=["Products"], **_api)
app.include_router(catalog.router, tags=["Catalog"], **_api)
app.include_router(transcriptions.router, tags=["Transcriptions"], **_api)
app.include_router(transcriptions.stream_router, prefix="/api", tags=["Transcriptions"])
app.include_router(chat.router, tags=["Chat"], **_api)
app.include_router(evaluation.router, prefix="/api/eval", tags=["Evaluation"])
app.include_router(knowledge_gaps.router, tags=["Knowledge Gaps"], **_api)
mount_mcp(app)
configure_backend_logging()


def application_source_sha256():
    root = PACKAGE_ROOT
    value = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        value.update(path.relative_to(root).as_posix().encode())
        value.update(path.read_bytes())
    return value.hexdigest()


APPLICATION_SHA256 = application_source_sha256()

if __name__ == "__main__":
    uvicorn.run(
        "vectoriis.api.app:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
        reload=os.getenv("UVICORN_RELOAD", "false").lower() == "true",
    )
