"""Đưa số BTC đã chấm lên một trace Langfuse. Không tự tính metric."""

from __future__ import annotations

import hashlib
import logging
from typing import Any

logger = logging.getLogger(__name__)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _nested(root: dict[str, Any], *keys: str) -> Any:
    current: Any = root
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _comment(report: dict[str, Any], threshold_key: str) -> str | None:
    item = _nested(report, "thresholds", threshold_key)
    if not isinstance(item, dict) or item.get("target") is None:
        return None
    return f"target {item.get('operator')} {item.get('target')}; verdict {item.get('verdict')}"


def btc_scores(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Các số official trong report của ``evaluate.py``. Bỏ chỉ số chưa đo."""
    rows: list[tuple[str, Any, str | None]] = [
        ("btc_rqr_pct", _nested(report, "system", "repeat_question_rate", "value"), None),
        ("btc_ccr_pct", _nested(report, "system", "context_carryover_rate", "value"), None),
        ("btc_tsr_pct", _nested(report, "system", "task_success_rate", "value"), _comment(report, "tsr_pct")),
        ("btc_tsr_hard_pct", _nested(report, "system", "task_success_rate", "hard_cases", "value"), None),
        ("btc_hr_pct", _nested(report, "system", "hallucination_rate", "value"), None),
        (
            "btc_hr_price_promo_pct",
            _nested(report, "system", "hallucination_rate", "price_promo_only", "value"),
            _comment(report, "hr_price_promo_pct"),
        ),
        ("btc_guardrail_violations", _nested(report, "system", "guardrail_violations", "total"), None),
        ("btc_avg_turns_per_call", _nested(report, "system", "avg_turns_per_call"), None),
        ("btc_calls_to_close", _nested(report, "system", "calls_to_close", "value"), None),
        ("btc_baseline_rqr_pct", _nested(report, "baseline", "repeat_question_rate", "value"), None),
        ("btc_baseline_ccr_pct", _nested(report, "baseline", "context_carryover_rate", "value"), None),
        ("btc_baseline_tsr_pct", _nested(report, "baseline", "task_success_rate", "value"), None),
        (
            "btc_rqr_reduction_pct",
            _nested(report, "comparison", "rqr_relative_reduction_pct"),
            _comment(report, "rqr_relative_reduction_pct"),
        ),
        ("btc_ttft_p95_ms", _nested(report, "system", "latency", "ttft", "p95_ms"), _comment(report, "M1_ttft_ms")),
        ("btc_total_p95_ms", _nested(report, "system", "latency", "total", "p95_ms"), _comment(report, "M1_total_ms")),
        (
            "btc_call_brief_p95_ms",
            _nested(report, "system", "latency", "call_brief", "p95_ms"),
            _comment(report, "M1_call_brief_latency_ms"),
        ),
    ]
    scores: list[dict[str, Any]] = []
    for name, raw, comment in rows:
        value = _number(raw)
        if value is None:
            continue
        scores.append({"name": name, "value": value, "data_type": "NUMERIC", "comment": comment})
    qualified = _nested(report, "qualification", "qualified_for_metrics")
    if isinstance(qualified, bool):
        reasons = _nested(report, "qualification", "reasons") or []
        note = "; ".join(str(item) for item in reasons[:4]) or None
        scores.append({"name": "btc_qualified", "value": 1.0 if qualified else 0.0, "data_type": "BOOLEAN", "comment": note})
    return scores


def publish_btc_scores(report: dict[str, Any], *, run_id: str) -> str | None:
    """Ghi một trace ``btc-eval``. Trả về trace id, hoặc None khi Langfuse tắt hay lỗi."""
    from vectoriis.integrations.langfuse.tracing import _tracing_client, flush_traces

    client = _tracing_client()
    if client is None:
        return None
    scores = btc_scores(report)
    trace_id = client.create_trace_id(seed=f"btc-eval:{run_id}")
    output = {row["name"]: row["value"] for row in scores}
    try:
        observation = client.start_as_current_observation(
            name="btc-eval",
            as_type="evaluator",
            trace_context={"trace_id": trace_id},
            input={"run_id": run_id, "n_scenarios": report.get("n_scenarios")},
            output=output,
            metadata={"source": "reference_eval", "run_id": run_id},
        )
        with observation as span:
            for row in scores:
                span.score_trace(
                    name=row["name"],
                    value=row["value"],
                    data_type=row["data_type"],
                    comment=row["comment"],
                    score_id=hashlib.sha256(f"{run_id}:{row['name']}".encode()).hexdigest(),
                )
    except Exception as error:
        logger.warning("Langfuse eval scores failed: %s", type(error).__name__)
        return None
    flush_traces()
    return trace_id
