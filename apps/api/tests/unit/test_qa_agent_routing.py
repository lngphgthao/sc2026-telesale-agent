"""When a tool batch may go straight to the Q&A agent instead of another planner round."""
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from vectoriis.agent.qa_agent import ready_to_answer


def _state(customer: str, *tools: str) -> dict:
    calls = [{"name": name.replace(".", "_"), "args": {}, "id": str(index)} for index, name in enumerate(tools)]
    results = [ToolMessage(content='{"status": "success"}', name=name, tool_call_id=str(index))
               for index, name in enumerate(tools)]
    return {"messages": [HumanMessage(content=customer), AIMessage(content="", tool_calls=calls), *results]}


def test_memory_write_alone_returns_to_the_planner():
    # A newly stated budget must be searched again before anything is recommended.
    state = _state("Nhà chị có bé nhỏ, ngân sách tầm 5.000.000 đồng thôi em.", "memory.write", "memory.write")

    assert ready_to_answer(state) is False


def test_reads_with_memory_write_still_settle_a_question():
    state = _state("Máy này còn hàng không em?", "inventory.check", "memory.write")

    assert ready_to_answer(state) is True
