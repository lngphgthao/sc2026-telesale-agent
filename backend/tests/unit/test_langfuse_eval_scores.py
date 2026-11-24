from contextlib import contextmanager

from src.graph.langfuse_eval import btc_scores, publish_btc_scores


def _report():
    return {
        "n_scenarios": 2,
        "system": {
            "repeat_question_rate": {"value": 10},
            "context_carryover_rate": {"value": None},
            "task_success_rate": {"value": 80, "hard_cases": {"value": 50}},
            "hallucination_rate": {"value": 0, "price_promo_only": {"value": 0}},
            "guardrail_violations": {"total": 1},
            "avg_turns_per_call": 4.5,
            "calls_to_close": {"value": None},
            "latency": {"ttft": {"p95_ms": 1200}, "total": {}, "call_brief": {"p95_ms": 400}},
        },
        "baseline": {"repeat_question_rate": {"value": 20}, "context_carryover_rate": {}, "task_success_rate": {"value": 40}},
        "comparison": {"rqr_relative_reduction_pct": 50},
        "thresholds": {"tsr_pct": {"operator": ">=", "target": 70, "verdict": "provisional"}},
        "qualification": {"qualified_for_metrics": False, "reasons": ["labels need audit"]},
    }


def test_btc_scores_keep_measured_numbers_only():
    names = {row["name"]: row for row in btc_scores(_report())}
    assert names["btc_rqr_pct"]["value"] == 10
    assert names["btc_tsr_pct"]["comment"] == "target >= 70; verdict provisional"
    assert names["btc_qualified"] == {"name": "btc_qualified", "value": 0.0, "data_type": "BOOLEAN", "comment": "labels need audit"}
    assert "btc_ccr_pct" not in names
    assert "btc_calls_to_close" not in names
    assert "btc_total_p95_ms" not in names


def test_publish_skips_when_tracing_is_off(monkeypatch):
    monkeypatch.setenv("LANGFUSE_ENABLED", "false")
    assert publish_btc_scores(_report(), run_id="run-1") is None


def test_publish_writes_scores_on_one_eval_trace(monkeypatch):
    recorded = []

    class Span:
        def score_trace(self, **kwargs):
            recorded.append(kwargs)

    @contextmanager
    def observation(**kwargs):
        recorded.append(("observation", kwargs))
        yield Span()

    class Client:
        def create_trace_id(self, *, seed):
            assert seed == "btc-eval:run-1"
            return "abc"

        def start_as_current_observation(self, **kwargs):
            return observation(**kwargs)

    monkeypatch.setattr("src.graph.langfuse_tracing._tracing_client", lambda: Client())
    monkeypatch.setattr("src.graph.langfuse_tracing.flush_traces", lambda: recorded.append("flush"))
    assert publish_btc_scores(_report(), run_id="run-1") == "abc"
    scores = [item for item in recorded if isinstance(item, dict)]
    assert {item["name"] for item in scores} == {row["name"] for row in btc_scores(_report())}
    assert recorded[-1] == "flush"
