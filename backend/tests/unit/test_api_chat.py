"""Validate actual Chat Completions payloads without calling a provider."""
import json
import re

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from src.config import ChatOpenAI


@pytest.mark.parametrize("with_tools", [False, True])
@pytest.mark.parametrize("streaming", [False, True])
def test_history_tool_names_are_safe_in_every_request(with_tools, streaming):
    seen = []

    def respond(request):
        payload = json.loads(request.content)
        seen.append(payload)
        assert payload["messages"][1]["tool_calls"][0]["function"]["name"] == "inventory__check"
        # This SDK omits the optional tool-result name on the wire.
        assert payload["messages"][2].get("name") in (None, "inventory__check")
        assert payload["messages"][1]["tool_calls"][0]["id"] == "old-call"
        assert payload["messages"][2]["tool_call_id"] == "old-call"
        assert payload["messages"][3]["tool_calls"][0]["function"]["name"] == "policy__lookup"
        assert payload["messages"][4].get("name") in (None, "policy__lookup")
        for message in payload["messages"]:
            for call in message.get("tool_calls", []):
                assert re.fullmatch(r"[a-zA-Z0-9_-]+", call["function"]["name"])
        if streaming:
            chunk = {"id": "fixture", "object": "chat.completion.chunk", "model": "gpt-4.1-mini",
                     "choices": [{"index": 0, "delta": {"content": "Done"}, "finish_reason": "stop"}]}
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  text="data: " + json.dumps(chunk) + "\n\ndata: [DONE]\n\n")
        return httpx.Response(200, json={"id": "fixture", "object": "chat.completion", "model": "gpt-4.1-mini",
                                        "choices": [{"index": 0, "message": {"role": "assistant", "content": "Done"}, "finish_reason": "stop"}]})

    @tool("inventory.check")
    def inventory(sku: str):
        """Check fixture inventory."""
        return sku

    original = AIMessage(content="", tool_calls=[{"name": "inventory.check", "args": {"sku": "SKU-X"}, "id": "old-call"}])
    # policy.lookup is historical only: it is absent from the currently bound tools.
    policy = AIMessage(content="", tool_calls=[{"name": "policy.lookup", "args": {}, "id": "policy-call"}])
    messages = [HumanMessage(content="x" * 30000), original,
                ToolMessage(content="{}", name="inventory.check", tool_call_id="old-call"), policy,
                ToolMessage(content="{}", name="policy.lookup", tool_call_id="policy-call")]
    with httpx.Client(transport=httpx.MockTransport(respond)) as http_client:
        model = ChatOpenAI(model="gpt-4.1-mini", api_key="fixture-key", max_retries=0,
                           base_url="https://provider.test/v1", http_client=http_client, use_responses_api=False)
        client = model.bind_tools([inventory]) if with_tools else model
        if streaming:
            assert "".join(chunk.content for chunk in client.stream(messages)) == "Done"
        else:
            assert client.invoke(messages).content == "Done"
    assert len(seen) == 1
    assert bool(seen[0].get("tools")) is with_tools
    assert original.tool_calls[0]["name"] == "inventory.check"
    assert messages[2].name == "inventory.check"
    assert policy.tool_calls[0]["name"] == "policy.lookup"
