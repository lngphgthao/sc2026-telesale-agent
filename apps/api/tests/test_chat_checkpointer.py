"""W8: the chat path saves the open call in the checkpointer and resumes it from there.

The real turn graph is compiled with an in-memory saver; nothing here calls an LLM. A checkpoint is
written with ``update_state`` the way the graph's last node would leave it.
"""
from typing import Any, Dict

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from vectoriis.agent import builder
from vectoriis.agent.state import AgentState
from vectoriis.api.routers import graph_runner

SESSION = "sess-checkpoint-1"


@pytest.fixture()
def checkpointed(monkeypatch):
    runtime = builder.GraphRuntime()
    runtime.install_checkpointer(InMemorySaver())
    monkeypatch.setattr(builder, "graph", runtime)
    monkeypatch.setattr(graph_runner, "graph", runtime)
    monkeypatch.delenv("CHAT_CHECKPOINTER", raising=False)
    return runtime


def _saved_turn(runtime, values: Dict[str, Any]) -> None:
    runtime._graph.update_state(graph_runner.thread_config(None, SESSION), values, as_node="persist_turn")


def _call_state() -> Dict[str, Any]:
    return {
        "messages": [
            HumanMessage(content="Chị hỏi máy lọc cho phòng 25m2", id="h1"),
            AIMessage(content="", id="a1", tool_calls=[{"id": "c1", "name": "catalog.search", "args": {"query": "máy lọc"}}]),
            ToolMessage(content='{"status": "success"}', tool_call_id="c1", id="t1"),
            AIMessage(content="Dạ mẫu AirPure X giá 4.890.000 đồng ạ", id="a2"),
        ],
        "customer_id": "CUS-1",
        "customer_info": {"honorific": "chị", "channel": "web_chat"},
        "call_brief": {"constraints": {"room_area_m2": 25}, "must_not_ask": ["room_area_m2"]},
        "current_call_context": {"slots": {"room_area_m2": {"value": 25, "status": "active"}}},
        "planner_route": "consultation",
        "tool_evidence": [{"tool": "catalog.search", "result": {"items": [{"sku": "SKU-AP-X", "price_vnd": 4890000}]}}],
        "session_id": SESSION,
        "session_ended": False,
    }


def test_chat_uses_the_checkpointed_graph(checkpointed):
    assert builder.chat_checkpoint_enabled()
    assert builder.chat_graph() is checkpointed


def test_chat_checkpointer_can_be_turned_off(checkpointed, monkeypatch):
    monkeypatch.setenv("CHAT_CHECKPOINTER", "off")
    assert builder.chat_graph() is not checkpointed


def test_open_call_resumes_from_the_checkpoint_with_its_whole_state(checkpointed):
    """After a restart the process memory is empty; the checkpoint still has brief, slots and route."""
    _saved_turn(checkpointed, _call_state())
    graph_runner._live_sessions.clear()
    state, source = graph_runner.open_call_state(SESSION)
    assert source == "checkpoint"
    assert [message.id for message in state["messages"]] == ["h1", "a1", "t1", "a2"]
    assert state["messages"][1].tool_calls[0]["name"] == "catalog.search"
    assert state["call_brief"]["constraints"] == {"room_area_m2": 25}
    assert state["current_call_context"]["slots"]["room_area_m2"]["value"] == 25
    assert state["planner_route"] == "consultation"
    assert state["tool_evidence"][0]["result"]["items"][0]["price_vnd"] == 4890000


def test_a_new_session_rebuilds_from_events(checkpointed):
    assert graph_runner.open_call_state("sess-never-seen") == (None, "events")


def test_an_ended_call_is_not_resumed(checkpointed):
    _saved_turn(checkpointed, {**_call_state(), "session_ended": True})
    assert graph_runner.open_call_state(SESSION) == (None, "events")


def test_forgetting_a_session_deletes_its_checkpoint(checkpointed):
    _saved_turn(checkpointed, _call_state())
    graph_runner.forget_live_session(SESSION)
    assert graph_runner.open_call_state(SESSION) == (None, "events")


def test_process_memory_is_not_used_when_the_checkpoint_is_the_record(checkpointed):
    graph_runner.remember_live_session(SESSION, _call_state())
    assert SESSION not in graph_runner._live_sessions


def test_without_a_checkpointer_the_open_call_stays_in_memory(monkeypatch):
    monkeypatch.setattr(builder, "graph", builder.GraphRuntime())
    monkeypatch.setattr(graph_runner, "graph", builder.graph)
    graph_runner.remember_live_session(SESSION, _call_state())
    try:
        state, source = graph_runner.open_call_state(SESSION)
        assert source == "memory" and state["call_brief"]["constraints"] == {"room_area_m2": 25}
    finally:
        graph_runner.forget_live_session(SESSION)


def test_thread_config_keeps_other_settings():
    config = graph_runner.thread_config({"callbacks": ["cb"], "configurable": {"x": 1}}, SESSION)
    assert config == {"callbacks": ["cb"], "configurable": {"x": 1, "thread_id": SESSION}}


def test_passing_the_resumed_state_back_does_not_duplicate_messages():
    """graph_runner sends the resumed state plus the new message as input; add_messages must merge by id."""
    workflow = StateGraph(AgentState)
    workflow.add_node("reply", lambda state: {"messages": [AIMessage(content=f"đáp {len(state['messages'])}")]})
    workflow.add_edge(START, "reply")
    workflow.add_edge("reply", END)
    compiled = workflow.compile(checkpointer=InMemorySaver())
    config = graph_runner.thread_config(None, SESSION)

    compiled.invoke({"messages": [HumanMessage(content="câu 1")], "planner_route": "order"}, config, durability="exit")
    resumed = dict(compiled.get_state(config).values)
    compiled.invoke({**resumed, "messages": [*resumed["messages"], HumanMessage(content="câu 2")],
                     "retry_count": 0}, config, durability="exit")

    messages = compiled.get_state(config).values["messages"]
    assert [message.content for message in messages] == ["câu 1", "đáp 1", "câu 2", "đáp 3"]
    assert len({message.id for message in messages}) == 4
