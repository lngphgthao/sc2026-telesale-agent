"""Experimental specialized planners (P3) and Q&A agent (P7)."""
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from src.graph import planners, qa_agent
from src.graph.nodes import planner
from src.mcp_servers import planner_tools


def test_each_planner_drops_its_blocks_from_the_real_prompt():
    full = planner.PLANNER_SYSTEM_PROMPT
    consultation, order = planners.system_prompt(full, "consultation"), planners.system_prompt(full, "order")
    # Every anchor must still match the prompt text, or the block silently stays.
    for first, last in (planners._SHORTLIST_SEARCH, planners._ORDER_RULES, planners._SHORTLIST_REPLY,
                        planners._OTHER_MODELS):
        assert first in full and last in full[full.index(first):]
    assert "Use order.create only when" not in consultation and "For recommendations search once" in consultation
    assert "Use order.create only when" in order and "For recommendations search once" not in order
    assert len(consultation) < len(full) and len(order) < len(full)
    assert "PRIVACY AND CONDUCT:" in order and "FINAL ANSWER:" in consultation


def test_tool_scope_keeps_order_writes_out_of_other_planners():
    names = {name: {t.name for t in planners.tools_for(name, planner_tools(), allow_switch=True)}
             for name in planners.PLANNERS}
    assert "order.create" in names["order"]
    assert not {"order.create", "order.update"} & names["consultation"]
    assert "order.create" not in names["care"] and "order.update" in names["care"]
    assert all("switch_planner" in tools for tools in names.values())
    assert "switch_planner" not in {t.name for t in planners.tools_for("order", planner_tools(), allow_switch=False)}


def test_switch_planner_replans_once_with_the_target_profile(monkeypatch):
    monkeypatch.setenv("SPECIALIZED_PLANNERS", "true")
    seen = []

    class Model:
        def invoke(self, messages):
            seen.append(messages[0].content)
            if len(seen) == 1:
                return AIMessage(content="", tool_calls=[
                    {"name": "switch_planner", "args": {"planner": "order"}, "id": "s1"}])
            return AIMessage(content="Dạ em lên đơn ngay ạ.")

        def stream(self, messages):
            yield self.invoke(messages)

    monkeypatch.setattr(planner, "planner_llm", Model())
    result = planner.plan_step_node({"messages": [HumanMessage(content="chốt nhé")], "planner_route": "consultation"})
    assert result["planner_route"] == "order" and result["planner_switched"] is True
    assert result["messages"][0].content.startswith("Dạ em lên đơn")
    assert "CONSULTATION planner" in seen[0] and "ORDER planner" in seen[1]


def qa_state(draft="Dạ máy giá 3.990.000 đồng ạ.\n", **extra):
    return {"messages": [HumanMessage(content="giá sao em", id="h"),
                         ToolMessage(content='{"final_price_vnd": 3990000}', name="pricing.get_quote", tool_call_id="1", id="t"),
                         AIMessage(content=draft, id="a")],
            "answer_segments": [draft], "planner_route": "consultation", **extra}


def fake_model(monkeypatch, text):
    from src.graph import provider_calls
    monkeypatch.setattr(planner, "planner_candidates", lambda **_: [("test", "m", object())])
    monkeypatch.setattr(provider_calls, "call_model", lambda *a, **k: iter([AIMessage(content=text)]))


def test_qa_agent_replaces_the_draft_in_place(monkeypatch):
    fake_model(monkeypatch, "Dạ chị, máy hiện giá 3.990.000 đồng ạ.")
    result = qa_agent.qa_agent_node(qa_state())
    assert result["messages"][0].id == "a" and result["messages"][0].content.startswith("Dạ chị, máy")
    assert result["answer_segments"] == [result["messages"][0].content]


@pytest.mark.parametrize("state, rewrite", [
    (qa_state(), "Dạ máy giá 3.990.000 đồng, giảm thêm 500.000 đồng ạ."),  # invents a number
    (qa_state(retry_count=1), "Dạ giá 3.990.000 đồng ạ."),                 # repairs are not reworded
    (qa_state(answer_segments=["câu khác"]), "Dạ giá 3.990.000 đồng ạ."),   # server template
])
def test_qa_agent_keeps_the_draft_when_in_doubt(monkeypatch, state, rewrite):
    fake_model(monkeypatch, rewrite)
    assert qa_agent.qa_agent_node(state) == {"output_valid": False}
