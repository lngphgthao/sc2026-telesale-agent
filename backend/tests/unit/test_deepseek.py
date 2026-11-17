"""DeepSeek configuration and deterministic fallback order, without network calls."""
import time
from unittest.mock import Mock
import pytest

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.runnables import RunnableLambda

from src import config
from src.graph.nodes import planner
from src.graph.runtime import TurnRuntime, current_turn
from src.graph.provider_calls import call_model


@pytest.fixture(autouse=True, params=[("openai", "deepseek"), ("deepseek", "openai")])
def provider_order(request, monkeypatch):
    order = config.parse_provider_order(",".join(request.param))
    monkeypatch.setattr(config, "PROVIDER_ORDER", order)
    monkeypatch.setattr(planner, "PROVIDER_ORDER", order)
    return order


@pytest.mark.parametrize("value", ["", "openai", "openai,openai", "openai,groq", "openai,deepseek,openai"])
def test_provider_order_rejects_invalid_configuration(value):
    with pytest.raises(ValueError, match="LLM_PROVIDER_ORDER"):
        config.parse_provider_order(value)


def test_provider_order_accepts_whitespace_and_case():
    assert config.parse_provider_order(" OpenAI , DeepSeek ") == ("openai", "deepseek")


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


def test_fallback_order_is_configurable(monkeypatch, provider_order):
    monkeypatch.setenv("USE_GROQ_PRIMARY", "true")
    calls = []
    def unavailable(name):
        def fail(_):
            calls.append(name)
            raise RuntimeError("fixture unavailable")
        return RunnableLambda(fail)
    first, second = provider_order
    final = RunnableLambda(lambda _: calls.append(second) or "fallback")
    clients = {first: unavailable(first), second: final}
    chain = config.with_provider_fallbacks(clients["deepseek"], clients["openai"])
    assert chain.invoke("fixture") == "fallback"
    assert calls == list(provider_order)
    assert tuple(calls) == config.PROVIDER_ORDER


def test_planner_order_uses_full_tool_bindings(monkeypatch, provider_order):
    monkeypatch.setenv("USE_GROQ_PRIMARY", "true")
    for name in ("_deepseek_bound", "_openai_bound"):
        monkeypatch.setattr(planner, name, Mock())
    assert [entry[0] for entry in planner.planner_candidates()] == list(provider_order)
    assert next(entry[1] for entry in planner.planner_candidates() if entry[0] == "deepseek") == "deepseek-flash"
    monkeypatch.setattr(planner, "_deepseek_bound", None)
    assert [entry[0] for entry in planner.planner_candidates()] == ["openai"]


def test_openai_config_uses_own_endpoint_and_no_deepseek_options(monkeypatch):
    captured = {}
    monkeypatch.setattr(config, "ChatOpenAI", lambda **kwargs: captured.update(kwargs) or object())
    for name in ("OPENAI_BASE_URL", "OPENAI_REQUEST_TIMEOUT_SECONDS", "LLM_REQUEST_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    config._build_openai_llm("gpt-4.1-mini", "fixture-key")
    assert captured == {
        "model": "gpt-4.1-mini", "api_key": "fixture-key",
        "base_url": "https://api.openai.com/v1", "temperature": 0.3,
        "max_retries": 0, "timeout": 15., "stream_usage": True, "use_responses_api": False,
    }
    assert config._build_openai_llm("gpt-4.1-mini", None) is None


def test_planner_unbound_candidates_skip_missing_keys(monkeypatch):
    monkeypatch.setattr(planner, "deepseek_llm", None)
    monkeypatch.setattr(planner, "openai_llm", Mock())
    assert [entry[0] for entry in planner.planner_candidates(with_tools=False)] == ["openai"]
    assert config.with_provider_fallbacks(None, None) is None


@pytest.mark.parametrize("succeed_at", range(2))
@pytest.mark.parametrize("flow", ["review", "handoff", "advised", "summary"])
def test_auxiliary_flows_follow_provider_order(monkeypatch, succeed_at, flow):
    from src.graph.nodes import safety_nodes, persistence_nodes

    replies = {"review": '{"pass": true}', "handoff": '{"handoff": true}',
               "advised": '{"advised_skus": ["SKU-X"]}', "summary": "Fixture session summary."}
    calls = []
    def client(index, provider):
        def invoke(_messages):
            calls.append(provider)
            if index != succeed_at:
                raise RuntimeError("fixture provider unavailable")
            return AIMessage(content=replies[flow])
        return RunnableLambda(invoke)
    for attribute in ("llm", "groq_llm"):
        monkeypatch.setattr(config, attribute, Mock())
    for index, provider in enumerate(config.PROVIDER_ORDER):
        monkeypatch.setattr(config, provider + "_llm", client(index, provider))
    if flow == "review":
        assert safety_nodes.review_output({"reply": "fixture"})["pass"] is True
    elif flow == "handoff":
        assert safety_nodes.customer_needs_human({}) is True
    elif flow == "advised":
        assert persistence_nodes.advise_products("Fixture", [{"sku": "SKU-X"}]) == {"SKU-X"}
    else:
        events = [{"payload": {"current_call_context": {"original_text": "Fixture"}}}]
        assert persistence_nodes.summarize_session(events) == replies[flow]
    assert calls == list(config.PROVIDER_ORDER[:succeed_at + 1])


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("openai_available", [False, True])
def test_planner_fallback_and_provider_evidence(monkeypatch, streaming, openai_available, provider_order):
    from src.graph import provider_calls
    import httpx
    monkeypatch.setattr(provider_calls, "_gates", {})
    deepseek = Mock()
    balance_error = httpx.HTTPStatusError("Insufficient Balance", request=httpx.Request("POST", "https://provider.test"), response=httpx.Response(402))
    deepseek.invoke.side_effect = balance_error
    deepseek.stream.side_effect = balance_error
    openai = Mock()
    if openai_available:
        openai.invoke.return_value = AIMessage(content="fixture response")
        openai.stream.return_value = iter([AIMessageChunk(content="fixture response")])
    else:
        openai.invoke.side_effect = RuntimeError("fixture unavailable")
        openai.stream.side_effect = RuntimeError("fixture unavailable")
    for attribute, model in zip(("_deepseek_bound", "_openai_bound"), (deepseek, openai)):
        monkeypatch.setattr(planner, attribute, model)
    runtime = TurnRuntime("S000201", "S000201-T001", "2026-10-31", "fixture", time.perf_counter_ns())
    token = current_turn.set(runtime)
    try:
        if openai_available:
            result = list(call_model(planner.planner_candidates(), [HumanMessage(content="fixture")], [], streaming=streaming))
            assert result[0].content == "fixture response"
        else:
            with pytest.raises(provider_calls.ProviderFailure):
                list(call_model(planner.planner_candidates(), [HumanMessage(content="fixture")], [], streaming=streaming))
    finally:
        current_turn.reset(token)
    expected = ["openai"] if provider_order[0] == "openai" and openai_available else list(provider_order)
    assert [event["provider"] for event in runtime.provider_events] == expected
    deepseek_events = [event for event in runtime.provider_events if event["provider"] == "deepseek"]
    assert all(event["code"] == "quota_exhausted" for event in deepseek_events)


def test_tool_aliases_keep_canonical_names_and_handle_fragmented_stream():
    from src.services.api_chat import _CanonicalTools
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
    from src.services.api_chat import APIChatOpenAI, ChatOpenAI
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
    client = APIChatOpenAI(model="deepseek-flash", api_key="fixture-key", base_url="https://api.deepseek.com")
    client.bind_tools([inventory], tool_choice="inventory.check")
    assert captured["tools"][0]["function"]["name"] == "inventory__check"
    assert captured["tool_choice"] == "inventory__check"
    assert inventory.name == "inventory.check"
