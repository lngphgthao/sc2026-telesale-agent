"""Token-protected evaluation controls on the normal application backend."""
from __future__ import annotations

import os
import platform
from typing import Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from vectoriis.eval.environment import authorize, verify_database
from vectoriis.eval.seed_history import SeedSession
from vectoriis.eval.service import prepare_call, prepare_scenario
from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store

router = APIRouter()


class Identity(BaseModel):
    phone: str = Field(pattern=r"^0\d{9}$")
    name: str = Field(min_length=1)
    honorific: str | None = None
    channels: list[dict[str, str]] = Field(default_factory=list)


class ScenarioRequest(BaseModel):
    run_id: str = Field(min_length=1, max_length=160)
    config: Literal["full", "baseline_no_memory"]
    scenario_id: str = Field(min_length=1, max_length=160)
    identity: Identity
    seed_history: list[SeedSession] = Field(default_factory=list, max_length=50)


class CallRequest(BaseModel):
    context_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    call: Literal["call_1", "call_2", "call_3"]
    call_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    channel: Literal["hotline", "chat_fanpage", "zalo_oa"]
    channel_identity: str | None = None


@router.get("/status")
def status(x_sc2026_eval_token: str | None = Header(default=None)):
    authorize(x_sc2026_eval_token)
    marker = verify_database(get_postgres_memory_store().engine)
    from vectoriis.agent.builder import ensure_evaluation_checkpointer
    ensure_evaluation_checkpointer()
    from vectoriis.api.app import APPLICATION_SHA256, application_source_sha256
    from vectoriis.agent.builder import graph, GRAPH_RECURSION_LIMIT
    from vectoriis.agent.nodes.planner import MAX_PLANNER_STEPS
    from vectoriis.bootstrap import deepseek_llm, openai_llm, PROVIDER_ORDER, PLANNER_THINKING
    from vectoriis.integrations.embeddings.bge_embedder import primary_is_bge
    from vectoriis.eval.environment import runtime_reference_digest
    from vectoriis.modules.knowledge.gaps.store import GapStore
    return {
        "protocol": 1, "environment": marker, "isolated_storage": True, "storage_mode": "shared_database_private_schema",
        "application_sha256": APPLICATION_SHA256,
        "source_tree_matches_runtime": APPLICATION_SHA256 == application_source_sha256(),
        "reference_runtime_sha256": runtime_reference_digest(get_postgres_memory_store().engine),
        "knowledge_gap_sha256": GapStore().snapshot(),
        "runtime_environment": {"host": platform.node(), "platform": platform.platform(),
                                "python": platform.python_version(), "processor": platform.processor(), "cpu_count": os.cpu_count()},
        "execution": {"graph_recursion_limit": GRAPH_RECURSION_LIMIT, "response_mode": "buffered_or_verified_segments",
                      "answer_protocol": "guarded_buffered_v2", "max_planner_rounds": MAX_PLANNER_STEPS, "max_observed_tools": 16,
                      "provider_retry_limit": 1, "input_token_budget": int(os.getenv("LLM_MAX_INPUT_TOKENS", "0")),
                      "prompt_char_limit": int(os.getenv("PLANNER_MAX_PROMPT_CHARS", "0")),
                      "rate_limits": {provider.upper(): {key: int(os.getenv(f"LLM_{provider.upper()}_{key}", "0")) for key in ("RPM", "TPM")} for provider in PROVIDER_ORDER},
                      "turn_timeout_seconds": float(os.getenv("GRAPH_TURN_TIMEOUT_SECONDS", "60"))},
        "models": {
            "provider_order": list(PROVIDER_ORDER),
            "deepseek": os.getenv("DEEPSEEK_MODEL", "deepseek-flash"),
            "deepseek_enabled": deepseek_llm is not None,
            "deepseek_base_url": os.getenv("DEEPSEEK_BASE_URL") or os.getenv("DEEPSEEK_API_BASE") or "https://api.deepseek.com",
            "deepseek_thinking": "planner" if PLANNER_THINKING else "disabled",
            "deepseek_reasoning_effort": os.getenv("DEEPSEEK_REASONING_EFFORT", "high") if PLANNER_THINKING else None,
            "deepseek_thinking_timeout_seconds": float(os.getenv("DEEPSEEK_THINKING_TIMEOUT_SECONDS", "60")),
            "deepseek_temperature": 0.3, "deepseek_max_retries": 0,
            "deepseek_timeout_seconds": float(os.getenv("DEEPSEEK_REQUEST_TIMEOUT_SECONDS") or os.getenv("LLM_REQUEST_TIMEOUT_SECONDS", "15")),
            "openai": os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
            "openai_enabled": openai_llm is not None,
            "openai_temperature": 0.3, "openai_max_retries": 0,
            "openai_timeout_seconds": float(os.getenv("OPENAI_REQUEST_TIMEOUT_SECONDS") or os.getenv("LLM_REQUEST_TIMEOUT_SECONDS", "15")),
            "embedding": "bge-m3" if primary_is_bge() else os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
        },
        "capabilities": {"full_graph": graph.checkpointer_enabled and any(client is not None for client in (deepseek_llm, openai_llm)), "baseline_memory_gate": True,
                         "at_most_once_turns": True, "trace_from_same_execution": True, "export_diagnostics_v2": True,
                         "seed_history": True},
        "extractor": {"version": "conservative-rules-v3", "metric_ready": False,
                      "limitations": ["Regex labels require manual audit for paraphrases and numeric/boolean fact usage"]},
    }


@router.post("/scenarios")
def scenario(request: ScenarioRequest, x_sc2026_eval_token: str | None = Header(default=None)):
    authorize(x_sc2026_eval_token)
    payload = request.model_dump(mode="json")
    payload["seed_history"] = sorted(payload["seed_history"], key=lambda item: item["date"])
    return prepare_scenario(payload)


@router.post("/calls")
def call(request: CallRequest, x_sc2026_eval_token: str | None = Header(default=None)):
    authorize(x_sc2026_eval_token)
    from datetime import date
    date.fromisoformat(request.call_date)
    return prepare_call(request.model_dump())
