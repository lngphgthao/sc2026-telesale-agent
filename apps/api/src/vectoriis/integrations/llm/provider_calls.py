"""Bounded provider calls with explicit failures, usage and shared throttling."""
from __future__ import annotations

import json
import math
import os
import re
import time
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from threading import Lock

from langchain_core.messages import messages_to_dict
from langchain_core.utils.function_calling import convert_to_openai_tool

from vectoriis.agent.runtime import current_turn

_gates = {}
_gate_lock = Lock()


class ProviderFailure(RuntimeError):
    def __init__(self, diagnostic):
        self.diagnostic = diagnostic
        super().__init__(diagnostic["code"])


class ResetStream:
    """Discard an uncommitted provider prefix before a bounded retry/fallback."""


def input_budget(messages, tools):
    payload = {"messages": messages_to_dict(messages), "tools": [convert_to_openai_tool(tool) for tool in tools]}
    size = len(json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"))
    return {"estimated_input_tokens": math.ceil(size / 3), "input_bytes": size,
            "token_estimation": "utf8_bytes_div_3_including_tools", "tool_schema_count": len(tools)}


def diagnostic(error, provider, model):
    from vectoriis.eval.trace_export import mask
    chain = []
    item = error
    while item is not None and item not in chain:
        chain.append(item)
        item = item.__cause__ or item.__context__
    message = "; ".join(str(item) for item in chain)
    status = None
    response = next((getattr(item, "response", None) for item in chain if getattr(item, "response", None) is not None), None)
    if response is not None:
        response_status = getattr(response, "status_code", None)
        status = response_status if isinstance(response_status, int) and response_status >= 400 else None
    for item in chain:
        value = getattr(item, "status_code", None) or getattr(item, "code", None)
        if status is None and isinstance(value, int) and 100 <= value <= 599:
            status = value
            break
    if status is None:
        match = re.search(r"\b(400|401|403|404|408|413|429|500|502|503|504)\b", message)
        status = int(match[1]) if match else None
    lowered = message.lower()
    if status == 413 or any(term in lowered for term in ("too large", "context length", "maximum context", "too many tokens")):
        code = "request_too_large"
    elif status == 402 or any(term in lowered for term in ("insufficient_quota", "insufficient balance", "billing not enabled", "payment required", "credit balance", "no credits", "daily quota", "per day", "perday")):
        code = "quota_exhausted"
    elif status == 429 or any(term in lowered for term in ("rate_limit", "resource_exhausted", "itpm", "quota exceeded")):
        code = "rate_limit"
    elif any("timeout" in type(item).__name__.lower() or "timed out" in str(item).lower() for item in chain) or status in {408, 504}:
        code = "timeout"
    elif status and status >= 500 or any(term in lowered for term in ("connection error", "connecterror", "connection refused")):
        code = "provider_unavailable"
    else:
        code = "provider_request_invalid"
    headers = getattr(response, "headers", {}) or {}
    retry_after = headers.get("retry-after")
    try:
        retry_after = float(retry_after)
    except (ValueError, TypeError):
        try:
            retry_after = max(0., (parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            match = re.search(r"(?:retryDelay[\"': ]+|try again in\s+)([\d.]+)s", message, re.I)
            retry_after = float(match[1]) if match else None
    return {"provider": provider, "model": model, "code": code, "http_status": status,
            "provider_code": next((str(getattr(item, "code")) for item in chain if getattr(item, "code", None) is not None), None),
            "request_id": headers.get("x-request-id") or headers.get("x-goog-request-id") or getattr(error, "request_id", None),
            "retry_after_seconds": retry_after, "message": mask(message)[:1200]}


def _gate(provider, model):
    with _gate_lock:
        return _gates.setdefault((provider, model), {"lock": Lock(), "history": deque(), "cooldown": 0.})


def _reserve(gate, provider, estimate, runtime):
    now = time.monotonic()
    while gate["history"] and now - gate["history"][0][0] >= 60:
        gate["history"].popleft()
    rpm = int(os.getenv(f"LLM_{provider.upper()}_RPM", "0"))
    tpm = int(os.getenv(f"LLM_{provider.upper()}_TPM", "0"))
    if tpm and estimate > tpm:
        raise ProviderFailure({"provider": provider, "code": "request_too_large", "http_status": None,
                               "message": "Input exceeds configured provider TPM; reduce input or correct the configured limit"})
    wait = max(0., gate["cooldown"] - now)
    if rpm and len(gate["history"]) >= rpm:
        wait = max(wait, 60 - (now - gate["history"][0][0]))
    if tpm:
        used = sum(value for _, value in gate["history"])
        for stamp, value in gate["history"]:
            if used + estimate <= tpm:
                break
            wait = max(wait, 60 - (now - stamp))
            used -= value
    if wait:
        if runtime and wait + 1 >= runtime.remaining():
            raise ProviderFailure({"provider": provider, "code": "rate_limit", "http_status": None,
                                   "retry_after_seconds": wait, "message": "Provider admission would exceed remaining planning budget"})
        time.sleep(wait)
    gate["history"].append((time.monotonic(), estimate))
    return wait * 1000


def hedge_seconds() -> float:
    """LLM_HEDGE_AFTER_SECONDS: send a duplicate request after this delay; 0 disables hedging."""
    try:
        return max(0., float(os.getenv("LLM_HEDGE_AFTER_SECONDS", "3.0")))
    except ValueError:
        return 0.


def _hedged_invoke(model, messages, hedge_after, event):
    """Send the same request again when the first has not answered after `hedge_after` seconds.

    Provider latency has a long tail (most calls 1-2 s, a few 9-10 s). The first response to
    arrive wins; a failed one waits for the other. Only slow calls are duplicated.
    """
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    from contextvars import copy_context
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        first = pool.submit(copy_context().run, model.invoke, messages)
        done, _ = wait([first], timeout=hedge_after)
        if done:
            return first.result()
        event["hedged"] = True
        second = pool.submit(copy_context().run, model.invoke, messages)
        pending = {first, second}
        error = None
        while pending:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                if future.exception() is None:
                    event["hedge_winner"] = "second" if future is second else "first"
                    return future.result()
                error = future.exception()
        raise error
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def call_model(candidates, messages, tools, streaming=False, *, langfuse_prompt=None):
    """Retry only before public output; reset uncommitted prefixes explicitly."""
    from vectoriis.agent.prompts.langfuse_prompts import link_prompt, pop_prompt

    if langfuse_prompt is None:
        langfuse_prompt = pop_prompt()
    runtime = current_turn.get()
    budget = input_budget(messages, tools)
    retry_used = False
    for index, (provider, model_name, model) in enumerate(candidates):
        for attempt in range(2):
            event = {"provider": provider, "model": model_name, "attempt": attempt + 1,
                     "fallback": index > 0, "wait_ms": 0, "usage": None, **budget}
            started = time.perf_counter()
            yielded = False
            gate = _gate(provider, model_name)
            acquired = False
            try:
                if runtime and runtime.remaining() <= 0:
                    raise ProviderFailure({"provider": provider, "model": model_name, "code": "timeout", "http_status": None,
                                           "message": "Planning budget exhausted before provider call"})
                maximum = int(os.getenv("LLM_MAX_INPUT_TOKENS", "0"))
                if maximum > 0 and budget["estimated_input_tokens"] > maximum:
                    raise ProviderFailure({"provider": provider, "model": model_name, "code": "request_too_large",
                                           "http_status": None, "message": "Estimated input including tool schemas exceeds configured input budget"})
                acquired = gate["lock"].acquire(timeout=runtime.remaining() if runtime else 60)
                if not acquired:
                    raise ProviderFailure({"provider": provider, "model": model_name, "code": "timeout", "http_status": None,
                                           "message": "Provider admission lock timed out"})
                event["wait_ms"] = round((time.perf_counter() - started) * 1000 + _reserve(gate, provider, budget["estimated_input_tokens"], runtime))
                hedge_after = hedge_seconds()
                with link_prompt(langfuse_prompt):
                    if not streaming and provider != "test" and hedge_after > 0:
                        # Hedged invoke cắt đuôi 9-10 s của provider. Stream không hedge: không thay thế stream đã phát một phần.
                        responses = [_hedged_invoke(model, messages, hedge_after, event)]
                    else:
                        responses = model.stream(messages) if streaming else [model.invoke(messages)]
                    for response in responses:
                        usage = getattr(response, "usage_metadata", None)
                        if usage:
                            from langchain_core.messages.ai import add_usage
                            event["usage"] = add_usage(event["usage"], usage)
                        metadata = getattr(response, "response_metadata", {}) or {}
                        event["request_id"] = metadata.get("request_id") or event.get("request_id")
                        yielded = True
                        yield response
                event.update(status="succeeded", code=None, http_status=200)
                event["usage_status"] = "reported" if event["usage"] and event["usage"].get("total_tokens", 0) > 0 else "unavailable"
                if event["usage_status"] == "unavailable":
                    event["usage"] = None
                if event["usage"] and gate["history"]:
                    actual = event["usage"].get("input_tokens")
                    if isinstance(actual, int):
                        gate["history"][-1] = (gate["history"][-1][0], actual)
                if runtime:
                    runtime.fallback_provider = provider
                return
            except Exception as error:
                details = error.diagnostic if isinstance(error, ProviderFailure) else diagnostic(error, provider, model_name)
                event.update(details, status="failed")
                retryable = event["code"] in {"rate_limit", "timeout", "provider_unavailable"}
                delay = event.get("retry_after_seconds") or 1.
                if event["code"] == "rate_limit":
                    gate["cooldown"] = time.monotonic() + delay
                unpublished = not yielded or runtime is not None and not runtime.emitted_segments
                can_retry = (unpublished and not (runtime and runtime.emitted_segments) and retryable and not retry_used
                             and (not runtime or delay + 1 < runtime.remaining()))
                if can_retry:
                    if yielded:
                        yield ResetStream()
                    retry_used = True
                    if event["code"] != "rate_limit":
                        time.sleep(delay)
                        event["wait_ms"] += round(delay * 1000)
                    continue
                if not unpublished or runtime and runtime.emitted_segments or index == len(candidates) - 1:
                    raise ProviderFailure(event) from error
                if yielded:
                    yield ResetStream()
                break
            finally:
                if acquired:
                    gate["lock"].release()
                event["duration_ms"] = round((time.perf_counter() - started) * 1000)
                if runtime:
                    runtime.provider_events.append(event)
