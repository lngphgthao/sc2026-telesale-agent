"""One Langfuse trace per customer turn. Off unless LANGFUSE_ENABLED=true."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from vectoriis.eval.trace_export import mask
from vectoriis.agent.guardrails.privacy import _ADDRESS_STREET

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_client: Any = None
_unavailable = False


def enabled() -> bool:
    return os.getenv("LANGFUSE_ENABLED", "").strip().lower() == "true"


def _mask_sdk(*, data: Any, **kwargs: Any) -> Any:
    return _mask_payload(data)


# Trace rời khỏi máy nên che chặt hơn file trace chấm điểm: mọi dãy 9-19 chữ số và địa chỉ có số nhà.
_LONG_DIGITS = re.compile(r"(?<![\w-])\d{9,19}(?![\w-])")
_ADDRESS_WARD = re.compile(
    r"(?i)(?<![\w/.,-])\d{1,5}[a-z]?(?:/\d{1,4}[a-z]?)*\s+[^\d\n.?!,;:{}\"]{2,40},\s*"
    r"(?:phường|phuong|xã|quận|quan|huyện|huyen)(?!\w)[^\n.?!{}\"]{0,80}"
)


def _mask_text(value: str) -> str:
    value = _ADDRESS_STREET.sub("[ADDRESS]", mask(value))
    value = _ADDRESS_WARD.sub("[ADDRESS]", value)
    return _LONG_DIGITS.sub("[ID]", value)


def _mask_payload(value: Any) -> Any:
    return _redact_confidential(mask(value))


def _redact_confidential(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if "price_floor" in str(key) else _redact_confidential(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_confidential(item) for item in value]
    if isinstance(value, str):
        return _mask_text(value)
    return value


def _mask_attribute(value: str) -> str:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return _mask_text(value)
    masked = _mask_payload(parsed)
    if masked == parsed:
        return value
    return json.dumps(masked, ensure_ascii=False)


def mask_exported_spans(*, params: Any) -> Any:
    """Redact PII on LangChain spans. The legacy mask hook never sees those attributes."""
    from langfuse.types import MaskOtelSpansResult, OtelSpanPatch

    patches = {}
    for identifier, span in params.spans.items():
        updates = {}
        for key, value in span.attributes.items():
            if not isinstance(value, str) or not value:
                continue
            try:
                masked = _mask_attribute(value)
            except Exception:
                logger.warning("Skipped Langfuse mask for attribute %s", key)
                continue
            if masked != value:
                updates[key] = masked
        if updates:
            patches[identifier] = OtelSpanPatch(set_attributes=updates)
    if not patches:
        return None
    return MaskOtelSpansResult(span_patches=patches)


def _tracing_client() -> Any:
    global _client, _unavailable
    if not enabled():
        return None
    if _client is not None or _unavailable:
        return _client
    with _lock:
        if _client is not None or _unavailable:
            return _client
        if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY") and os.getenv("LANGFUSE_BASE_URL")):
            _unavailable = True
            logger.warning("Langfuse tracing disabled: missing API key or base URL")
            return None
        try:
            from langfuse import Langfuse, get_client

            os.environ.setdefault(
                "LANGFUSE_TRACING_ENVIRONMENT",
                os.getenv("ENV", "development") or "development",
            )
            Langfuse(mask=_mask_sdk, mask_otel_spans=mask_exported_spans)
            client = get_client()
            if not client.auth_check():
                raise RuntimeError("authentication failed")
            _client = client
            return client
        except Exception as error:
            _unavailable = True
            logger.warning("Langfuse tracing disabled: %s", type(error).__name__)
            return None


def flush_traces() -> None:
    """Send the queued batch. Short-lived scripts and process shutdown need this."""
    if _client is None:
        return
    try:
        _client.flush()
    except Exception as error:
        logger.warning("Langfuse flush failed: %s", type(error).__name__)


def _safe_update(span: Any, **kwargs: Any) -> None:
    try:
        span.update(**kwargs)
    except Exception as error:
        logger.warning("Langfuse span update failed: %s", type(error).__name__)


@contextmanager
def customer_turn_trace(
    *,
    session_id: str,
    user_id: str | None,
    channel: str,
    user_message: str,
    turn_id: str,
) -> Iterator[dict[str, Any]]:
    """Yield ``{"config", "output"}``. ``config`` is None when tracing is off.

    The root observation is the customer turn. LangGraph nests under it via the callback.
    """
    slot: dict[str, Any] = {"config": None, "output": None}
    client = _tracing_client()
    if client is None:
        yield slot
        return

    from langfuse import propagate_attributes
    from langfuse.langchain import CallbackHandler

    user = user_id if isinstance(user_id, str) and user_id and user_id != "anonymous" else None
    try:
        observation = client.start_as_current_observation(
            as_type="agent",
            name="answer-customer",
            input=user_message,
        )
    except Exception as error:
        logger.warning("Langfuse trace setup failed: %s", type(error).__name__)
        yield slot
        return

    with observation as span:
        attributes: dict[str, Any] = {
            "trace_name": "answer-customer",
            "session_id": session_id,
            "tags": ["customer-turn", channel],
            "metadata": {"channel": channel, "turn_id": str(turn_id)},
        }
        if user:
            attributes["user_id"] = user
        try:
            propagator = propagate_attributes(**attributes)
        except Exception as error:
            logger.warning("Langfuse attribute setup failed: %s", type(error).__name__)
            yield slot
            return
        with propagator:
            slot["config"] = {
                "callbacks": [CallbackHandler()],
                "run_name": "handle-customer-message",
            }
            try:
                yield slot
            except Exception as error:
                _safe_update(span, output=slot["output"], level="ERROR", status_message=type(error).__name__)
                raise
            else:
                _safe_update(span, output=slot["output"])
