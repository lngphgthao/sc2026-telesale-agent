"""Regressions from the v4 run; fixtures are not benchmark results."""
import json
from pathlib import Path

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import tool

from src.eval.trace_export import append_trace
from src.graph.privacy import PrivacyVault
from src.graph.tool_execution import invoke_checked


def test_privacy_preserves_protocol_ids_while_masking_arguments():
    call_id = "4f2f7a554990473083b8f0493aa9a087"
    call = {"id": call_id, "name": "policy.lookup", "args": {"query": "CCCD 123456789012"}}
    messages = PrivacyVault().messages([
        AIMessage(content="", tool_calls=[call]),
        ToolMessage(content="CCCD 123456789012", tool_call_id=call_id, name="policy.lookup"),
    ])
    assert messages[0].tool_calls[0]["id"] == messages[1].tool_call_id == call_id
    assert "123456789012" not in messages[0].tool_calls[0]["args"]["query"]
    assert "123456789012" not in messages[1].content


def test_dsml_arguments_never_reach_business_tool():
    called = []

    @tool("policy.lookup")
    def lookup(topic: str):
        """Lookup one policy topic."""
        called.append(topic)
        return {}

    result = invoke_checked(lookup, {"topic": 'returns<｜DSML｜parameter name="query">hello'}, {})
    assert result["error"] == "invalid_tool_arguments"
    assert "DSML" in result["detail"]
    assert not called


def _row():
    return {"run_id": "regression", "config": "full", "scenario_id": "SC-011",
            "call": "call_1", "turn": 1, "customer_text": "chào", "agent_text": "Dạ chào anh.",
            "questions": [], "claims": [], "tool_calls": [], "latency": {"ttft_ms": 1, "total_ms": 2}}


def test_readable_export_retries_transient_windows_lock(tmp_path, monkeypatch):
    original = Path.replace
    attempts = []

    def replace(path, target):
        attempts.append(path)
        if len(attempts) < 3:
            raise PermissionError("Windows sharing violation")
        return original(path, target)

    monkeypatch.setattr(Path, "replace", replace)
    target = tmp_path / "full.jsonl"
    append_trace(_row(), path=str(target))
    assert len(attempts) == 3
    assert json.loads(target.with_suffix(".json").read_text(encoding="utf-8")) == [_row()]
    assert not list(tmp_path.glob("*.tmp"))


def test_locked_readable_copy_does_not_fail_committed_jsonl(tmp_path, monkeypatch, caplog):
    def locked(*args):
        raise PermissionError("Windows sharing violation")

    monkeypatch.setattr(Path, "replace", locked)
    target = tmp_path / "full.jsonl"
    append_trace(_row(), path=str(target))
    assert json.loads(target.read_text(encoding="utf-8")) == _row()
    assert "readable" in caplog.text.lower()
    assert not list(tmp_path.glob("*.tmp"))


def test_policy_topic_schema_rejects_unknown_topics():
    from src.tools.tool_repository import PolicyLookupInput, policy_lookup

    assert PolicyLookupInput(topic="returns").topic == "returns"
    assert "returns" in PolicyLookupInput.model_json_schema()["properties"]["topic"]["enum"]
    result = invoke_checked(policy_lookup, {"topic": "made_up_topic"}, {})
    assert result["error"] == "invalid_tool_arguments"


def test_invalid_provider_request_does_not_loop_through_planner():
    from src.graph.builder import route_after_output_guardrail
    from src.graph.nodes.safety_nodes import output_guardrail_node

    state = {"messages": [AIMessage(content="")], "answer_block_errors": ["provider_request_invalid"]}
    state.update(output_guardrail_node(state))
    assert route_after_output_guardrail(state) == "safe_fallback"
