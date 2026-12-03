"""Create and connect the application StateGraph."""

from __future__ import annotations

import logging
import os
from typing import Any, Callable, Dict, Literal

from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode

logger = logging.getLogger(__name__)

from vectoriis.agent.nodes.input_nodes import MAX_IDENTITY_ATTEMPTS, build_call_brief_node, input_guardrail_node, normalize_input_node, request_identity_node, resolve_identity_node
from vectoriis.agent.nodes.persistence_nodes import persist_turn_node
from vectoriis.agent.nodes.planner import plan_step_node
from vectoriis.agent.nodes.prefetch import prefetch_node
from vectoriis.agent.router import dispatch_node
from vectoriis.agent import qa_agent
from vectoriis.agent.nodes.safety_nodes import handoff_to_human_node, output_guardrail_node, finalize_reply_node, safe_fallback_node, retry_node, route_after_retry
from vectoriis.agent.state import AgentState
from vectoriis.integrations.mcp import graph_tools

from vectoriis.agent.tool_execution import execute_tools_node, validate_tool_calls_node
tool_node = execute_tools_node
GRAPH_RECURSION_LIMIT = 64


def route_after_guardrail(
    state: AgentState,
) -> Literal["normalize_input", "handoff_to_human", "persist_turn"]:
    """Only a proceed action reaches identity. A medical action transfers the call."""
    if state.get("intake_action") in {"handoff_medical", "handoff_human"}:
        return "handoff_to_human"
    return "normalize_input" if state.get("input_valid", False) and not state.get("input_handled") else "persist_turn"


def route_after_identity(
    state: AgentState,
) -> Literal[
    "request_identity",
    "build_call_brief",
    "handoff_to_human",
]:
    """Route identity states safely.

    Ambiguous/conflicting identity must never fall through to guest mode.
    """
    identity_status = state.get("identity_status") or ""
    attempts = int(state.get("identity_attempts") or 0)

    # A CRM/database error is not proof that the customer does not exist.
    if identity_status == "system_error":
        return "handoff_to_human"
    if not state.get("needs_identity", False):
        return "build_call_brief"

    # Ask once more to clarify; if still unresolved, escalate to a person.
    if identity_status in {"ambiguous", "identity_conflict"}:
        if attempts < MAX_IDENTITY_ATTEMPTS:
            return "request_identity"
        return "handoff_to_human"

    if attempts >= MAX_IDENTITY_ATTEMPTS:
        return "build_call_brief"

    return "request_identity"

def route_after_call_brief(
    state: AgentState,
) -> Literal["request_identity", "plan_step"]:
    """Route after call_brief: enforce identity gate before planning.

    Orders, callbacks, and the spoken reply are chosen by plan_step.
    """
    needs = state.get("needs_identity", False)
    if not needs:
        destination = "plan_step"
    else:
        identity_status = state.get("identity_status") or ""
        if identity_status == "resolved":
            destination = "plan_step"
        else:
            attempts = int(state.get("identity_attempts") or 0)
            if attempts < MAX_IDENTITY_ATTEMPTS:
                return "request_identity"
            destination = "plan_step"
    return destination


def route_after_plan(state: AgentState) -> Literal["tools", "output_guardrail"]:
    """Send requested tools to ToolNode and final responses to safety checks."""
    messages = state.get("messages", [])
    if messages and getattr(messages[-1], "tool_calls", None):
        return "tools"
    return "output_guardrail"


def route_after_tools(state: AgentState) -> Literal["plan_step", "qa_agent"]:
    """With the Q&A agent on, tools that settle the turn are worded by it, not by another planner round."""
    return "qa_agent" if qa_agent.enabled() and qa_agent.ready_to_answer(state) else "plan_step"


def route_after_qa(state: AgentState) -> Literal["output_guardrail", "plan_step"]:
    return "output_guardrail" if qa_agent.answered(state) else "plan_step"


def route_after_output_guardrail(
    state: AgentState,
) -> Literal["finalize_reply", "retry_node", "safe_fallback", "validate_tool_calls"]:
    """A sentence already sent to the customer is the reply. Do not speak a second one."""
    if state.get("lookup_repair_pending"):
        return "validate_tool_calls"
    feedback = str(state.get("guardrail_feedback", ""))
    if "planning_budget_exceeded" in feedback or feedback in {"lookup_repair_exhausted", "review_unavailable", "provider_request_invalid"}:
        return "safe_fallback"
    if state.get("output_valid", False):
        return "finalize_reply"
    return "retry_node"


def route_after_persist_turn(
    state: AgentState,
) -> Literal["__end__"]:
    """The answer is already out. The episode commit runs after this request's clock."""
    return END


def build_graph(checkpointer=None):
    from vectoriis.agent.progress import announced
    from vectoriis.agent.timing import timed

    workflow = StateGraph(AgentState)

    def add_node(name: str, function: Callable[[AgentState], Dict[str, Any]]) -> None:
        workflow.add_node(name, announced(name, timed(name)(function)))

    add_node("input_guardrail", input_guardrail_node)
    add_node("normalize_input", normalize_input_node)
    add_node("resolve_identity", resolve_identity_node)
    add_node("request_identity", request_identity_node)
    add_node("build_call_brief", build_call_brief_node)
    add_node("dispatch", dispatch_node)
    add_node("qa_agent", qa_agent.qa_agent_node)
    add_node("prefetch", prefetch_node)
    add_node("plan_step", plan_step_node)
    add_node("safe_fallback", safe_fallback_node)
    add_node("tools", tool_node)
    add_node("validate_tool_calls", validate_tool_calls_node)
    add_node("output_guardrail", output_guardrail_node)
    add_node("retry_node", retry_node)
    add_node("handoff_to_human", handoff_to_human_node)
    add_node("finalize_reply", finalize_reply_node)
    add_node("persist_turn", persist_turn_node)

    workflow.add_edge(START, "input_guardrail")
    workflow.add_conditional_edges(
        "input_guardrail",
        route_after_guardrail,
        {"normalize_input": "normalize_input", "handoff_to_human": "handoff_to_human", "persist_turn": "finalize_reply"},
    )
    workflow.add_edge("normalize_input", "resolve_identity")
    workflow.add_conditional_edges("resolve_identity", route_after_identity)
    workflow.add_edge("request_identity", "finalize_reply")
    workflow.add_conditional_edges("build_call_brief", route_after_call_brief,
                                   {"plan_step": "dispatch", "request_identity": "request_identity"})
    workflow.add_edge("dispatch", "prefetch")
    workflow.add_edge("prefetch", "plan_step")
    workflow.add_edge("safe_fallback", "finalize_reply")

    workflow.add_conditional_edges("plan_step", route_after_plan, {"tools": "validate_tool_calls", "output_guardrail": "output_guardrail"})
    workflow.add_conditional_edges("qa_agent", route_after_qa, {"output_guardrail": "output_guardrail", "plan_step": "plan_step"})
    workflow.add_edge("validate_tool_calls", "tools")
    workflow.add_conditional_edges("tools", route_after_tools, {"plan_step": "plan_step", "qa_agent": "qa_agent"})

    workflow.add_conditional_edges(
        "output_guardrail",
        route_after_output_guardrail,
        {"finalize_reply": "finalize_reply", "retry_node": "retry_node", "safe_fallback": "safe_fallback",
         "validate_tool_calls": "validate_tool_calls"},
    )
    workflow.add_conditional_edges(
        "retry_node",
        route_after_retry,
        {"plan_step": "plan_step", "handoff_to_human": "handoff_to_human", "safe_fallback": "safe_fallback"},
    )
    workflow.add_edge("handoff_to_human", "finalize_reply")

    workflow.add_edge("finalize_reply", "persist_turn")
    workflow.add_edge("persist_turn", END)
    return workflow.compile(checkpointer=checkpointer).with_config(
        {"recursion_limit": GRAPH_RECURSION_LIMIT}
    )


class GraphRuntime:
    """Stable graph handle that can receive its persistent checkpointer at startup."""

    def __init__(self):
        self._graph = build_graph()
        self.checkpointer = None
        self.checkpointer_enabled = False

    def invoke(self, *args, **kwargs):
        return self._graph.invoke(*args, **kwargs)

    def stream(self, *args, **kwargs):
        return self._graph.stream(*args, **kwargs)

    def astream(self, *args, **kwargs):
        return self._graph.astream(*args, **kwargs)

    def get_state(self, *args, **kwargs):
        return self._graph.get_state(*args, **kwargs)

    def install_checkpointer(self, checkpointer):
        self._graph = build_graph(checkpointer=checkpointer)
        self.checkpointer = checkpointer
        self.checkpointer_enabled = True

    def forget_thread(self, thread_id: str) -> None:
        """Drop the saved state of a finished call."""
        if self.checkpointer is not None and thread_id:
            self.checkpointer.delete_thread(thread_id)


graph = GraphRuntime()
_chat_graph = None


def chat_checkpoint_enabled() -> bool:
    """The chat path saves the open call per session when a persistent checkpointer is installed."""
    return graph.checkpointer_enabled and os.getenv("CHAT_CHECKPOINTER", "on").strip().lower() not in {
        "0", "false", "no", "off"}


def chat_graph():
    """The turn graph for API requests.

    With a checkpointer the call state is saved once per turn (``durability="exit"``) under
    ``thread_id = session_id`` and reloaded on the next turn, also after a restart or on another
    worker. Without one (tests, CHAT_CHECKPOINTER=off) the open call lives in process memory.
    """
    global _chat_graph
    if chat_checkpoint_enabled():
        return graph
    if _chat_graph is None:
        _chat_graph = build_graph(None)
    return _chat_graph

_checkpointer_pool = None
_async_checkpointer_pool = None


_CHECKPOINTER_POOL_KWARGS = {
    "autocommit": True,
    # Disable prepared statements for PgBouncer / Supavisor transaction poolers (port 6543)
    "prepare_threshold": None,
    # Keep idle Supabase connections alive; direct :5432 often drops them.
    "connect_timeout": 10,
    "keepalives": 1,
    "keepalives_idle": 30,
    "keepalives_interval": 10,
    "keepalives_count": 5,
}


def _is_pool_connection_error(error: Exception) -> bool:
    text = f"{type(error).__name__}: {error}".lower()
    return any(
        marker in text
        for marker in (
            "pool-1",
            "connection failed",
            "server closed the connection",
            "connection to server",
            "operationalerror",
            "ssl",
            "timeout",
        )
    )


def initialize_graph_checkpointer() -> None:
    """Connect LangGraph checkpoints to the configured PostgreSQL database."""
    global _checkpointer_pool
    if graph.checkpointer_enabled:
        return

    from vectoriis.modules.memory.checkpoint_metrics import TimedPostgresSaver as PostgresSaver
    from vectoriis.eval.checkpoint_pool import ScopedConnectionPool

    from vectoriis.modules.memory.working.postgres_store import checkpointer_database_url, connection_pool_limits, describe_database_url

    from vectoriis.eval.environment import configure_checkpoint_connection
    conninfo = checkpointer_database_url()
    logger.info("checkpointer database: %s", describe_database_url(conninfo))
    pool_size, max_overflow = connection_pool_limits(conninfo)
    _checkpointer_pool = ScopedConnectionPool(
        conninfo=conninfo,
        min_size=1,
        max_size=max(pool_size, 1),
        timeout=10,
        kwargs=_CHECKPOINTER_POOL_KWARGS,
        configure=configure_checkpoint_connection,
        open=True,
    )
    checkpointer = PostgresSaver(_checkpointer_pool)
    checkpointer.setup()
    graph.install_checkpointer(checkpointer)


def ensure_evaluation_checkpointer() -> None:
    """Initialize checkpoint tables in the verified eval schema on first use."""
    from vectoriis.eval.environment import evaluation_storage
    from langgraph.checkpoint.postgres import PostgresSaver
    if _checkpointer_pool is None:
        raise RuntimeError("Graph checkpointer is not initialized")
    with evaluation_storage():
        PostgresSaver(_checkpointer_pool).setup()


def close_graph_checkpointer() -> None:
    global _checkpointer_pool
    if _checkpointer_pool is not None:
        _checkpointer_pool.close()
        _checkpointer_pool = None
    graph.checkpointer_enabled = False


async def initialize_graph_async_checkpointer() -> None:
    """Install an async PostgreSQL checkpointer for graph.astream()."""
    global _async_checkpointer_pool
    if graph.checkpointer_enabled:
        return

    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from vectoriis.eval.checkpoint_pool import ScopedAsyncConnectionPool

    from vectoriis.modules.memory.working.postgres_store import checkpointer_database_url, connection_pool_limits, describe_database_url

    conninfo = checkpointer_database_url()
    logger.info("async checkpointer database: %s", describe_database_url(conninfo))
    pool_size, _ = connection_pool_limits(conninfo)
    from vectoriis.eval.environment import configure_async_checkpoint_connection
    _async_checkpointer_pool = ScopedAsyncConnectionPool(
        conninfo=conninfo,
        min_size=1,
        max_size=max(pool_size, 1),
        timeout=10,
        kwargs=_CHECKPOINTER_POOL_KWARGS,
        configure=configure_async_checkpoint_connection,
        open=False,
    )
    await _async_checkpointer_pool.open()
    checkpointer = AsyncPostgresSaver(_async_checkpointer_pool)
    await checkpointer.setup()
    graph.install_checkpointer(checkpointer)


async def reopen_graph_async_checkpointer() -> None:
    """Close a stale pool and reconnect once (Turn 2+ pool-1 recovery)."""
    await close_graph_async_checkpointer()
    await initialize_graph_async_checkpointer()


async def close_graph_async_checkpointer() -> None:
    global _async_checkpointer_pool
    if _async_checkpointer_pool is not None:
        await _async_checkpointer_pool.close()
        _async_checkpointer_pool = None
    graph.checkpointer_enabled = False
