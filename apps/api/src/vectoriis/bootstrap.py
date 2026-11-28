"""Shared application clients and their lifecycle."""

import os
from dataclasses import dataclass
from threading import Lock
from typing import Any, Dict, Optional

from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from vectoriis.integrations.llm.api_chat import APIChatOpenAI as ChatOpenAI

from vectoriis.integrations.embeddings.openai_embedder import OpenAIDenseEmbedder
from vectoriis.integrations.qdrant.vector_store import QdrantVectorStore

from vectoriis.settings import load_env_files

load_env_files()
# Graph state contains trusted CRM data. Keep observability in local masked traces.
os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

def _build_chat_llm(model_name: str, api_key: Optional[str]):
    if not api_key:
        return None
    model_options: Dict[str, Any] = {
        "model": model_name,
        "google_api_key": api_key,
        "max_retries": 0,
        "timeout": max(10., float(os.getenv("LLM_REQUEST_TIMEOUT_SECONDS", "15"))),
    }
    if model_name != "gemini-3.6-flash":
        model_options["temperature"] = 0.3
    return ChatGoogleGenerativeAI(**model_options)


def _build_groq_llm(model_name: str, api_key: Optional[str]):
    if not api_key:
        return None
    return ChatGroq(
        model=model_name, groq_api_key=api_key, temperature=0.3, max_retries=0,
        request_timeout=float(os.getenv("LLM_REQUEST_TIMEOUT_SECONDS", "6")),
    )


def _build_deepseek_llm(model_name: str, api_key: Optional[str], *, thinking: bool = False):
    if not api_key:
        return None
    timeout = float(os.getenv("DEEPSEEK_REQUEST_TIMEOUT_SECONDS") or os.getenv("LLM_REQUEST_TIMEOUT_SECONDS", "15"))
    extra_body: Dict[str, Any] = {"thinking": {"type": "disabled"}}
    if thinking:
        timeout = float(os.getenv("DEEPSEEK_THINKING_TIMEOUT_SECONDS", "60"))
        extra_body = {"thinking": {"type": "enabled"},
                      "reasoning_effort": os.getenv("DEEPSEEK_REASONING_EFFORT", "high")}
    return ChatOpenAI(
        model=model_name, api_key=api_key,
        base_url=os.getenv("DEEPSEEK_BASE_URL") or os.getenv("DEEPSEEK_API_BASE") or "https://api.deepseek.com",
        temperature=0.3, max_retries=0, timeout=timeout,
        extra_body=extra_body, stream_usage=True, use_responses_api=False,
    )


def _build_openai_llm(model_name: str, api_key: Optional[str]):
    if not api_key:
        return None
    # Reuse the wire-safe tool-name adapter; only DeepSeek receives thinking options.
    return ChatOpenAI(
        model=model_name, api_key=api_key,
        base_url=os.getenv("OPENAI_BASE_URL") or "https://api.openai.com/v1",
        temperature=0.3, max_retries=0,
        timeout=float(os.getenv("OPENAI_REQUEST_TIMEOUT_SECONDS") or os.getenv("LLM_REQUEST_TIMEOUT_SECONDS", "15")),
        stream_usage=True, use_responses_api=False,
    )


def parse_provider_order(value: str) -> tuple[str, ...]:
    order = tuple(item.strip().lower() for item in value.split(","))
    if not order or len(set(order)) != len(order) or not set(order) <= {"openai", "deepseek"}:
        raise ValueError("LLM_PROVIDER_ORDER must list deepseek and/or openai once each")
    return order


# Read once at startup so planner, reviews and evaluation metadata stay consistent.
PROVIDER_ORDER = parse_provider_order(os.getenv("LLM_PROVIDER_ORDER", "openai,deepseek"))


def with_provider_fallbacks(deepseek, openai):
    providers = {"deepseek": deepseek, "openai": openai}
    clients = [providers[name] for name in PROVIDER_ORDER if providers[name] is not None]
    if not clients:
        return None
    return clients[0].with_fallbacks(clients[1:]) if len(clients) > 1 else clients[0]


def with_groq_fallback(primary, fallback):
    """Attach the configured Groq model as a fallback or use Groq directly if configured as primary."""
    use_groq_primary = os.getenv("USE_GROQ_PRIMARY", "false").lower() in (
        "true",
        "1",
        "yes",
    )
    if use_groq_primary and fallback is not None:
        return fallback.with_fallbacks([primary]) if primary is not None else fallback
    if primary is None:
        return fallback
    if fallback is None:
        return primary
    return primary.with_fallbacks([fallback])


_primary_model_name = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
_gemini_api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")

# Legacy chat clients stay disabled; OpenAI embeddings use their own client.
llm = None
deepseek_llm = _build_deepseek_llm(os.getenv("DEEPSEEK_MODEL", "deepseek-flash"), os.getenv("DEEPSEEK_API_KEY"))
openai_llm = _build_openai_llm(os.getenv("OPENAI_MODEL", "gpt-4.1-mini"), os.getenv("OPENAI_API_KEY"))
groq_llm = None

# Thinking is for the planner only: intake, reviews, Q&A and memory summaries stay fast.
PLANNER_THINKING = os.getenv("DEEPSEEK_PLANNER_THINKING", "false").strip().lower() in {"1", "true", "yes", "on"}
deepseek_planner_llm = (
    _build_deepseek_llm(os.getenv("DEEPSEEK_MODEL", "deepseek-flash"), os.getenv("DEEPSEEK_API_KEY"), thinking=True)
    if PLANNER_THINKING else deepseek_llm
)


def get_chat_llm():
    """Use the same provider order for reviews, decisions and memory summaries."""
    return with_provider_fallbacks(deepseek_llm, openai_llm)


@dataclass
class SharedConnections:
    vector_store: QdrantVectorStore
    dense_embedder: OpenAIDenseEmbedder


_connections: Optional[SharedConnections] = None
_connections_lock = Lock()


def get_shared_connections() -> SharedConnections:
    """Return process-wide service clients, constructing them only once."""
    global _connections
    if _connections is None:
        with _connections_lock:
            if _connections is None:
                _connections = SharedConnections(
                    vector_store=QdrantVectorStore(),
                    dense_embedder=OpenAIDenseEmbedder(),
                )
    return _connections


def close_shared_connections() -> None:
    """Close initialized client resources when the application stops."""
    global _connections
    with _connections_lock:
        connections = _connections
        _connections = None

    if connections is None:
        return

    connections.vector_store.close()
    connections.dense_embedder.session.close()
