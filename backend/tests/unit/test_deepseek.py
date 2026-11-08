"""DeepSeek configuration and deterministic fallback order, without network calls."""
import time
from unittest.mock import Mock

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from src import config
from src.graph.nodes import planner
from src.graph.runtime import TurnRuntime, current_turn
from src.graph.provider_calls import call_model


def test_deepseek_defaults_use_requested_model_and_no_thinking(monkeypatch):
    captured = {}
    monkeypatch.setattr(config, "ChatOpenAI", lambda **kwargs: captured.update(kwargs) or object())
    for name in ("DEEPSEEK_BASE_URL", "DEEPSEEK_API_BASE", "DEEPSEEK_REQUEST_TIMEOUT_SECONDS", "LLM_REQUEST_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    config._build_deepseek_llm("deepseek-flash", "fixture-key")
    assert captured["model"] == "deepseek-flash"
    assert captured["base_url"] == "https://api.deepseek.com"
    assert captured["extra_body"] == {"thinking": {"type": "disabled"}}
    assert captured["max_retries"] == 0 and captured["stream_usage"] is True
    assert captured["use_responses_api"] is False
    assert config._build_deepseek_llm("deepseek-flash", None) is None


def test_fallback_order_is_deepseek_gemini_groq(monkeypatch):
    monkeypatch.setenv("USE_GROQ_PRIMARY", "true")
    calls = []
    def unavailable(name):
        def fail(_):
            calls.append(name)
            raise RuntimeError("fixture unavailable")
        return RunnableLambda(fail)
    final = RunnableLambda(lambda _: calls.append("groq") or "fallback")
    chain = config.with_provider_fallbacks(unavailable("deepseek"), unavailable("gemini"), final)
    assert chain.invoke("fixture") == "fallback"
    assert calls == ["deepseek", "gemini", "groq"]


def test_planner_order_and_public_tool_bindings_match(monkeypatch):
    monkeypatch.setenv("USE_GROQ_PRIMARY", "true")
    for name in ("_deepseek_bound", "_primary_bound", "_groq_bound", "public_deepseek_llm", "public_gemini_llm", "public_groq_llm"):
        monkeypatch.setattr(planner, name, Mock())
    for identity_required in (False, True):
        assert [entry[0] for entry in planner.planner_candidates(identity_required)] == ["deepseek", "gemini", "groq"]
        assert planner.planner_candidates(identity_required)[0][1] == "deepseek-flash"
    monkeypatch.setattr(planner, "_deepseek_bound", None)
    assert [entry[0] for entry in planner.planner_candidates()] == ["gemini", "groq"]


def test_deepseek_balance_error_falls_back_and_is_recorded(monkeypatch):
    from src.graph import provider_calls
    import httpx
    monkeypatch.setattr(provider_calls, "_gates", {})
    deepseek = Mock()
    deepseek.invoke.side_effect = httpx.HTTPStatusError("Insufficient Balance", request=httpx.Request("POST", "https://provider.test"), response=httpx.Response(402))
    gemini = Mock()
    gemini.invoke.return_value = AIMessage(content="fixture response")
    groq = Mock()
    runtime = TurnRuntime("S000201", "S000201-T001", "2026-10-31", "fixture", time.perf_counter_ns())
    token = current_turn.set(runtime)
    try:
        result = list(call_model([("deepseek", "deepseek-flash", deepseek), ("gemini", "fixture", gemini), ("groq", "fixture", groq)], [HumanMessage(content="fixture")], []))
    finally:
        current_turn.reset(token)
    assert result[0].content == "fixture response"
    assert [event["provider"] for event in runtime.provider_events] == ["deepseek", "gemini"]
    assert runtime.provider_events[0]["code"] == "quota_exhausted"
    assert not groq.invoke.called


def test_tool_aliases_keep_canonical_names_and_handle_fragmented_stream():
    from src.services.deepseek_chat import _CanonicalTools
    from langchain_core.messages import AIMessageChunk, ToolMessage
    bound = Mock()
    bound.stream.return_value = iter([
        AIMessageChunk(content="", tool_call_chunks=[{"name": "inventory_", "args": '{"sku":"SKU-X"', "id": "call-fixture", "index": 0}]),
        AIMessageChunk(content="", tool_call_chunks=[{"name": "_check", "args": "}", "id": None, "index": 0}])])
    adapter = _CanonicalTools(bound, {"inventory__check": "inventory.check"})
    original = AIMessage(content="", tool_calls=[{"name": "inventory.check", "args": {"sku": "SKU-X"}, "id": "earlier"}])
    messages = [HumanMessage(content="fixture"), original, ToolMessage(content="{}", name="inventory.check", tool_call_id="earlier")]
    chunks = list(adapter.stream(messages))
    combined = chunks[0] + chunks[1]
    assert combined.tool_calls[0]["name"] == "inventory.check"
    assert combined.tool_calls[0]["args"] == {"sku": "SKU-X"}
    sent = bound.stream.call_args.args[0]
    assert sent[1].tool_calls[0]["name"] == "inventory__check" and sent[2].name == "inventory__check"
    assert original.tool_calls[0]["name"] == "inventory.check"


def test_tool_definition_and_forced_choice_use_wire_names(monkeypatch):
    from src.services.deepseek_chat import DeepSeekChatOpenAI, ChatOpenAI
    from langchain_core.tools import tool
    captured = {}
    @tool("inventory.check")
    def inventory(sku: str):
        """Fixture inventory lookup."""
        return sku
    def bind(self, tools, **kwargs):
        captured.update(tools=tools, **kwargs)
        return Mock()
    monkeypatch.setattr(ChatOpenAI, "bind_tools", bind)
    client = DeepSeekChatOpenAI(model="deepseek-flash", api_key="fixture-key", base_url="https://api.deepseek.com")
    client.bind_tools([inventory], tool_choice="inventory.check")
    assert captured["tools"][0]["function"]["name"] == "inventory__check"
    assert captured["tool_choice"] == "inventory__check"
    assert inventory.name == "inventory.check"
