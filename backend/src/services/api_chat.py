"""Wire-safe chat requests for DeepSeek and OpenAI; keep application tool names."""
from __future__ import annotations

from copy import deepcopy
import re

from langchain_openai import ChatOpenAI
from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage, convert_to_messages
from langchain_core.runnables import Runnable
from langchain_core.utils.function_calling import convert_to_openai_tool


class _CanonicalTools(Runnable):
    def __init__(self, bound, aliases):
        self.bound, self.aliases = bound, aliases
        self.wire_names = {value: key for key, value in aliases.items()}

    def _messages(self, value):
        messages = value.to_messages() if hasattr(value, "to_messages") else convert_to_messages(value) if not isinstance(value, str) else convert_to_messages([value])
        result = []
        for message in messages:
            if isinstance(message, AIMessage):
                calls = [{**call, "name": self.wire_names.get(call["name"], call["name"])} for call in message.tool_calls]
                additional = deepcopy(message.additional_kwargs)
                for call in additional.get("tool_calls", []):
                    function = call.get("function") or {}
                    if function.get("name") in self.wire_names:
                        function["name"] = self.wire_names[function["name"]]
                message = message.model_copy(update={"tool_calls": calls, "additional_kwargs": additional})
            elif isinstance(message, ToolMessage) and message.name:
                message = message.model_copy(update={"name": self.wire_names.get(message.name, message.name)})
            result.append(message)
        return result

    def invoke(self, input, config=None, **kwargs):
        response = self.bound.invoke(self._messages(input), config=config, **kwargs)
        calls = [{**call, "name": self.aliases.get(call["name"], call["name"])} for call in response.tool_calls]
        additional = deepcopy(response.additional_kwargs)
        for call in additional.get("tool_calls", []):
            function = call.get("function") or {}
            if function.get("name") in self.aliases:
                function["name"] = self.aliases[function["name"]]
        return response.model_copy(update={"tool_calls": calls, "additional_kwargs": additional})

    def stream(self, input, config=None, **kwargs):
        pending, emitted = {}, set()
        for chunk in self.bound.stream(self._messages(input), config=config, **kwargs):
            calls = []
            for call in chunk.tool_call_chunks:
                call = dict(call)
                index = call.get("index")
                if call.get("name"):
                    pending[index] = pending.get(index, "") + call["name"]
                    name = pending[index]
                    if index not in emitted and name in self.aliases:
                        call["name"] = self.aliases[name]
                        emitted.add(index)
                    elif index not in emitted and any(alias.startswith(name) for alias in self.aliases):
                        call["name"] = ""
                calls.append(call)
            data = chunk.model_dump(exclude={"type", "tool_calls", "invalid_tool_calls", "tool_call_chunks"})
            yield AIMessageChunk(**data, tool_call_chunks=calls)


class APIChatOpenAI(ChatOpenAI):
    def _get_request_payload(self, input_, *, stop=None, **kwargs):
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        # History can still contain tool calls when no new tools are bound.
        # Normalize at the request boundary so invoke/stream and async share it.
        messages = deepcopy(payload.get("messages", []))
        for message in messages:
            for call in message.get("tool_calls", []):
                function = call.get("function") or {}
                if function.get("name"):
                    function["name"] = re.sub(r"[^a-zA-Z0-9_-]", "__", function["name"])
            if message.get("role") == "tool" and message.get("name"):
                message["name"] = re.sub(r"[^a-zA-Z0-9_-]", "__", message["name"])
        payload["messages"] = messages
        return payload

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        definitions, aliases = [], {}
        for tool in tools:
            definition = deepcopy(convert_to_openai_tool(tool))
            original = definition["function"]["name"]
            wire = re.sub(r"[^a-zA-Z0-9_-]", "__", original)
            if len(wire) > 64 or wire in aliases and aliases[wire] != original:
                raise ValueError("Tool names cannot be mapped uniquely to the chat API's function contract")
            aliases[wire] = original
            definition["function"]["name"] = wire
            definitions.append(definition)
        names = {value: key for key, value in aliases.items()}
        if isinstance(tool_choice, str):
            tool_choice = names.get(tool_choice, tool_choice)
        elif isinstance(tool_choice, dict):
            tool_choice = deepcopy(tool_choice)
            function = tool_choice.get("function") or {}
            if function.get("name") in names:
                function["name"] = names[function["name"]]
        return _CanonicalTools(super().bind_tools(definitions, tool_choice=tool_choice, **kwargs), aliases)
