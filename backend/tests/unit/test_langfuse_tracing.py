import json

from langfuse.types import MaskOtelSpansParams, OtelSpanData, OtelSpanIdentifier

from src.graph.langfuse_tracing import customer_turn_trace, mask_exported_spans


def test_customer_turn_trace_stays_off(monkeypatch):
    monkeypatch.setenv("LANGFUSE_ENABLED", "false")
    with customer_turn_trace(
        session_id="S1",
        user_id="C1",
        channel="web_chat",
        user_message="alo 0901234567",
        turn_id="T1",
    ) as traced:
        assert traced["config"] is None
        traced["output"] = "ignored"


def test_export_mask_redacts_phone_and_price_floor():
    identifier = OtelSpanIdentifier(trace_id="ab" * 16, span_id="cd" * 8)
    raw = json.dumps(
        {"customer_phone": "0901234567", "_internal_price_floor_vnd": 1000, "note": "còn hàng"},
        ensure_ascii=False,
    )
    span = OtelSpanData(
        trace_id=identifier.trace_id,
        span_id=identifier.span_id,
        parent_span_id=None,
        name="handle-customer-message",
        instrumentation_scope_name="langfuse-sdk",
        instrumentation_scope_version=None,
        attributes={"langfuse.observation.input": raw, "langfuse.observation.metadata.channel": '"web_chat"'},
        resource_attributes={},
    )
    result = mask_exported_spans(params=MaskOtelSpansParams(spans={identifier: span}))
    patched = result.span_patches[identifier].set_attributes
    body = patched["langfuse.observation.input"]
    assert "0901234567" not in body
    assert "1000" not in body
    assert "[REDACTED]" in body
    assert "langfuse.observation.metadata.channel" not in patched
