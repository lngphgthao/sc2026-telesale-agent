"""Contract tests only. These do not constitute a real-agent benchmark smoke test."""
import argparse
import importlib.util
import json
from datetime import date
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langgraph.prebuilt import ToolNode
from langgraph.graph import MessagesState, StateGraph
from sqlalchemy import text

from src.eval.context import EvaluationScope, scope
from src.eval.environment import database_identity
from src.eval.trace_export import prepare_trace
from src.graph.tool_observer import observe_tool
from src.memory.working.postgres_store import PostgresMemoryStore

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("scenario_runner", ROOT / "eval/run_scenarios.py")
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def test_public_samples_dates_asr_and_operational_allowlist():
    plans = [runner.load_scenario(path, date(2026, 10, 15))
             for path in sorted((ROOT / "BTC-cap-nhat-11-2026/test_set/public_sample").glob("*.json"))]
    assert len(plans) == 7
    assert [call["call_date"] for call in plans[4]["calls"]] == ["2026-09-25", "2026-10-15"]
    original = json.loads((ROOT / "BTC-cap-nhat-11-2026/test_set/public_sample/SAMPLE-06.json").read_text(encoding="utf-8"))
    assert plans[5]["calls"][0]["turns"] == original["calls"]["call_1"]["customer_turns_asr"]
    assert plans[5]["calls"][1]["input_mode"] == "chat_teencode"
    assert plans[5]["calls"][1]["call_date"] == "2026-10-20"
    forbidden = {"success_if", "ground_truth_facts", "facts_established", "expected_outcome", "must_carry_over", "must_not_ask", "notes"}
    for plan in plans:
        assert not forbidden.intersection(plan)
        assert all(not forbidden.intersection(call) for call in plan["calls"])


def test_missing_dialogue_is_rejected_without_expected_answer_substitution():
    path = Path(__file__).with_name(f"scenario-{uuid4().hex}.json")
    try:
        path.write_text(json.dumps({"scenario_id": "TEST", "customer_phone": "0900000000", "customer_name": "Test",
                                    "calls": {"call_1": {"success_if": {"agent_must_say": "pretend success"}}}}), encoding="utf-8")
        with pytest.raises(ValueError, match="no complete customer-turn script"):
            runner.load_scenario(path, date(2026, 10, 15))
    finally:
        path.unlink(missing_ok=True)


def test_transport_retry_preserves_the_exact_logical_request(monkeypatch):
    requests = []
    def transport(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            raise httpx.ReadTimeout("unknown outcome", request=request)
        return httpx.Response(200, json={"cached": True})
    client = runner.Backend("http://127.0.0.1:8010", "token", 10, 1)
    client.client.close()
    client.client = httpx.Client(base_url="http://127.0.0.1:8010", transport=httpx.MockTransport(transport))
    monkeypatch.setattr(runner.time, "sleep", lambda _: None)
    body = {"retry_key": runner.retry_key("run", "full", "SAMPLE-01", "call_1", 1), "message": "actual input"}
    try:
        assert client.request("POST", "/api/chat", body) == {"cached": True}
        assert len(requests) == 2 and requests[0] == requests[1] == body
    finally:
        client.close()


def test_output_refuses_overwrite_before_calling_backend():
    path = Path(__file__).with_name(f"trace-{uuid4().hex}.jsonl")
    path.write_text("original\n", encoding="utf-8")
    args = argparse.Namespace(out=path, run_id="test", config="full", timeout=1,
                              transport_retries=0, scenario=None, scenarios=ROOT / "BTC-cap-nhat-11-2026/test_set/public_sample", overwrite=False)
    try:
        with pytest.raises(FileExistsError):
            runner.run(args)
        assert path.read_text(encoding="utf-8") == "original\n"
        assert not path.with_suffix(".run.json").exists()
    finally:
        path.unlink(missing_ok=True)


def test_pretty_json_existing_file_is_not_overwritten(tmp_path):
    path = tmp_path / "full.json"
    path.write_text('[{"existing": true}]', encoding="utf-8")
    args = argparse.Namespace(out=path, run_id="test", config="full", timeout=1,
                              transport_retries=0, scenario=None, scenarios=ROOT / "BTC-cap-nhat-11-2026/test_set/public_sample", overwrite=False)
    with pytest.raises(FileExistsError):
        runner.run(args)
    assert json.loads(path.read_text(encoding="utf-8")) == [{"existing": True}]
    assert not path.with_suffix(".jsonl").exists()
    assert not path.with_suffix(".jsonl.lock").exists()


def test_partial_run_keeps_readable_trace_and_evidence(monkeypatch, tmp_path):
    from src.eval.environment import reference_digest
    scenario_path = tmp_path / "scenarios"
    scenario_path.mkdir()
    (scenario_path / "contract.json").write_text(json.dumps({
        "scenario_id": "CONTRACT", "customer_phone": "0900000000", "customer_name": "Fixture",
        "calls": {"call_1": {"customer_turns": ["first fixture turn", "second fixture turn"]}}}), encoding="utf-8")
    class ContractBackend:
        def __init__(self, *args):
            pass
        def request(self, method, path, payload=None):
            if path == "/api/eval/status":
                return {"protocol": 1, "isolated_storage": True,
                        "environment": {"reference_sha256": reference_digest()},
                        "capabilities": dict.fromkeys(("full_graph", "baseline_memory_gate", "at_most_once_turns", "trace_from_same_execution"), True)}
            if path == "/api/eval/scenarios":
                return {"context_id": "fixture"}
            if path == "/api/eval/calls":
                return {"session_id": "S000099"}
            metadata = payload["eval_metadata"]
            if metadata["turn"] == 2:
                raise RuntimeError("contract fixture failure")
            row = {**{key: metadata[key] for key in ("run_id", "config", "scenario_id", "call", "turn")},
                   "customer_text": payload["message"], "agent_text": "fixture answer",
                   "questions": [], "claims": [], "facts_used": [], "tool_calls": [], "memory_writes": [],
                   "latency": {"ttft_ms": 1, "total_ms": 2}}
            evidence = {"customer_input_sha256": runner.digest(payload["message"]),
                        "response_text_sha256": runner.digest("fixture answer"), "tool_calls_sha256": runner.digest([]),
                        "executed_tool_count": 0, "graph_completed": True, "tools_match_database": True,
                        "prior_episode_session_ids": [], "profile_source_session_ids": [], "profile_fact_keys": [],
                        "customer_fingerprint": "fixture", "finalized": False}
            return {"reply": "fixture answer", "eval_trace": row, "eval_evidence": evidence}
        def close(self):
            pass
    monkeypatch.setattr(runner, "Backend", ContractBackend)
    monkeypatch.setenv("SC2026_EVAL_TOKEN", "fixture-token")
    args = argparse.Namespace(out=tmp_path / "full.json", run_id="contract", config="full", timeout=1,
                              transport_retries=0, scenario=None, scenarios=scenario_path, overwrite=False,
                              backend="http://127.0.0.1:8000", env_file=tmp_path / "missing.env", compare_to=None)
    assert runner.run(args) == 2
    rows = json.loads((tmp_path / "full.json").read_text(encoding="utf-8"))
    assert len(rows) == 1 and rows[0]["agent_text"] == "fixture answer"
    diagnostics = [json.loads(line) for line in (tmp_path / "full.diagnostics.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(diagnostics) == 2
    assert diagnostics[0]["category"] == "execution"
    assert diagnostics[1]["category"] == "infrastructure"
    report = json.loads((tmp_path / "full.run.json").read_text(encoding="utf-8"))
    assert report["status"] == "incomplete" and report["successful_turns"] == 1


def test_tool_observer_captures_actual_threaded_execution_and_call_date(monkeypatch):
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "false")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    @tool("inventory.check")
    def observed_inventory(sku: str, on: str | None = None) -> dict:
        """A local unit-test tool that echoes its actual invocation."""
        return {"sku": sku, "on": on, "in_stock": True}
    current = EvaluationScope("context", "full", ("C051",), "S000010", "2026-10-17")
    token = scope.set(current)
    try:
        node = ToolNode([observe_tool(observed_inventory)])
        unit_graph = StateGraph(MessagesState)
        unit_graph.add_node("tools", node)
        unit_graph.set_entry_point("tools")
        unit_graph.set_finish_point("tools")
        result = unit_graph.compile().invoke({"messages": [AIMessage(content="", tool_calls=[{
            "id": "inv-1", "name": "inventory.check", "args": {"sku": "SKU-TEST", "on": "2099-01-01"}}])]})
        output = json.loads(result["messages"][-1].content)
        assert output["on"] == "2026-10-17"
        assert current.executed_tools[0]["result"] == output
        assert current.executed_tools[0]["args"]["on"] == "2026-10-17"
        assert current.executed_tools[0]["duration_ms"] >= 0
    finally:
        scope.reset(token)


def test_baseline_blocks_prior_memory_and_preserves_same_session_events():
    store = PostgresMemoryStore("sqlite://")
    try:
        with store.engine.begin() as connection:
            for sql in (
                "CREATE TABLE conversation_sessions(session_id TEXT PRIMARY KEY, customer_id TEXT, channel TEXT, call_date TEXT, ended_at TEXT)",
                "CREATE TABLE episodes(episode_id TEXT PRIMARY KEY, session_id TEXT, customer_id TEXT, summary_masked TEXT, useful_context TEXT, generated_at TEXT)",
                "CREATE TABLE profile_facts(fact_id TEXT PRIMARY KEY, customer_id TEXT, profile_key TEXT, current_value TEXT, status TEXT, updated_at TEXT)",
                "CREATE TABLE profile_fact_versions(version_id TEXT, fact_id TEXT, source_turn_id TEXT, value TEXT, source_kind TEXT, accepted BOOLEAN, recorded_at TEXT)",
                "CREATE TABLE turns(turn_id TEXT, session_id TEXT, customer_id TEXT, turn_number INTEGER, created_at TEXT, trace_json TEXT)",
                "INSERT INTO conversation_sessions VALUES ('S000001','C051','hotline','2026-10-15','2026-10-15')",
                "INSERT INTO episodes VALUES ('EP000001','S000001','C051','actual prior summary','{}','2026-10-15')",
                "INSERT INTO profile_facts VALUES ('PF000001','C051','size','39','active','2026-10-15')",
                "INSERT INTO turns VALUES ('S000002-T001','S000002','C051',1,'2026-10-17','{}')",
            ):
                connection.execute(text(sql))
        full = scope.set(EvaluationScope("context", "full", ("C051",), "S000002", "2026-10-17"))
        try:
            assert store.get_profile_facts("C051") == {"size": 39}
            assert store.get_recent_episodes("C051")[0]["session_id"] == "S000001"
        finally:
            scope.reset(full)
        baseline = scope.set(EvaluationScope("context", "baseline_no_memory", ("C051",), "S000002", "2026-10-17"))
        try:
            assert store.get_profile_facts("C051") == {}
            assert store.get_recent_episodes("C051") == []
            assert len(store.get_session_events("S000002")) == 1
        finally:
            scope.reset(baseline)
    finally:
        store.close()


def test_shared_database_uses_private_search_path_without_public_fallback(monkeypatch):
    from src.eval import environment
    from sqlalchemy.engine import make_url
    monkeypatch.setattr(environment, "dotenv_values", lambda _: {"SUPABASE_DATABASE_URL": "postgresql://prod:secret@db.live.supabase.co/postgres", "SUPABASE_URL": "https://live.supabase.co", "SUPABASE_KEY": "key"})
    monkeypatch.setenv("SC2026_EVAL_ENABLED", "true")
    monkeypatch.setenv("SC2026_EVAL_DATABASE_URL", "postgresql://other:secret@db.live.supabase.co/postgres")
    monkeypatch.setenv("SC2026_EVAL_TOKEN", "a" * 30)
    monkeypatch.setenv("SC2026_EVAL_ENVIRONMENT_ID", "test")
    monkeypatch.setenv("SC2026_EVAL_SCHEMA", "sc2026_eval_data")
    for name in ("DATABASE_URL", "SUPABASE_POOLER_URL", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING"):
        monkeypatch.setenv(name, environment.os.getenv(name, ""))
    monkeypatch.setenv("SUPABASE_DATABASE_URL", "postgresql://prod:secret@db.live.supabase.co/postgres")
    monkeypatch.setenv("SUPABASE_URL", "https://live.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "key")
    monkeypatch.delenv("SC2026_EVAL_SUPABASE_URL", raising=False)
    monkeypatch.delenv("SC2026_EVAL_SUPABASE_KEY", raising=False)
    monkeypatch.setattr(environment, "_storage_override", __import__("contextvars").ContextVar("test_storage", default=False))
    environment.configure_test_environment()
    configured = make_url(environment.os.environ["SUPABASE_DATABASE_URL"])
    assert "options" not in configured.query
    assert environment.storage_schema() == "sc2026_eval_data"
    assert database_identity(str(configured)) == database_identity("postgresql://prod:secret@db.live.supabase.co/postgres")
    monkeypatch.setenv("SC2026_EVAL_SCHEMA", "public")
    with pytest.raises(RuntimeError, match="private sc2026_eval"):
        environment.configure_test_environment()
    assert database_identity("postgresql://postgres.live:p@aws-0-x.pooler.supabase.com/postgres") == database_identity("postgresql://postgres:p@db.live.supabase.co/postgres")


def test_reference_import_rewrites_every_table_to_private_schema():
    import sys
    sys.path.insert(0, str(ROOT))
    from scripts.database.import_reference_data import ImportPlan, apply_plan
    statements = []
    class RecordingConnection:
        def execute(self, statement, *args, **kwargs):
            statements.append(str(statement))
    apply_plan(RecordingConnection(), ImportPlan(), schema="sc2026_eval_data")
    assert statements
    assert all("public." not in statement for statement in statements)
    assert any("INSERT INTO sc2026_eval_data.products" in statement for statement in statements)


def test_trace_keeps_tool_names_and_redacts_customer_identity():
    row = {"run_id": "run", "config": "full", "scenario_id": "sample", "call": "call_1", "turn": 1,
           "customer_text": "Tôi là Hoa, 0901234567", "agent_text": "Chào Hoa", "questions": [], "claims": [],
           "facts_used": [], "memory_writes": [], "latency": {"ttft_ms": 1, "total_ms": 1},
           "tool_calls": [{"name": "crm.get_customer", "args": {"phone": "0901234567"},
                           "result": {"customer_id": "C051", "name": "Hoa", "phone": "0901234567"}}]}
    trace = prepare_trace(row, pii_values=("Hoa",))
    assert trace["tool_calls"][0]["name"] == "crm.get_customer"
    assert trace["tool_calls"][0]["result"]["name"] == "[REDACTED]"
    assert trace["tool_calls"][0]["args"]["phone"] == "0901234567"  # executed args are the system channel
    spoken = {**trace, "tool_calls": trace["tool_calls"][0]["result"]}
    assert "Hoa" not in json.dumps(trace) and "0901234567" not in json.dumps(spoken)


def test_at_most_once_claim_replays_only_completed_results():
    from fastapi import HTTPException
    from src.eval.service import replay_or_reject
    completed = {"request_hash": "hash", "state": "succeeded", "response_json": {"reply": "actual cached response"}, "error": None}
    assert replay_or_reject(completed, "hash") == completed["response_json"]
    for state in ("running", "failed_indeterminate"):
        with pytest.raises(HTTPException) as raised:
            replay_or_reject({**completed, "state": state}, "hash")
        assert raised.value.status_code == 409
        assert raised.value.detail["state"] == state
    with pytest.raises(HTTPException):
        replay_or_reject(completed, "different-payload")


def test_capture_uses_actual_api_input_instead_of_internal_retry_feedback():
    from src.eval.trace_capture import capture_turn
    state = {"messages": [HumanMessage(content="actual ASR input"),
                           HumanMessage(content="internal guardrail feedback"),
                           AIMessage(content="Actual final answer")],
             "session_id": "S000001", "session_ended": False}
    metadata = {"run_id": "run", "config": "full", "scenario_id": "test", "call": "call_1", "turn": 1}
    row, evidence = capture_turn(state, metadata, 10_000_000, 15_000_000, customer_text="actual ASR input")
    assert row["customer_text"] == "actual ASR input"
    assert row["agent_text"] == "Actual final answer"
    assert row["latency"] == {"ttft_ms": 5, "total_ms": 5}
    assert evidence["customer_input_sha256"] == runner.digest("actual ASR input")


def test_capture_uses_first_model_token_not_the_buffered_release():
    from src.eval.trace_capture import capture_turn
    from src.graph.runtime import TurnRuntime, current_turn
    runtime = TurnRuntime("S000001", "S000001-T001", "2026-10-15", "fixture", 10_000_000)
    runtime.first_token_ns = 12_000_000
    runtime.first_answer_ns = 15_000_000
    token = current_turn.set(runtime)
    try:
        state = {"messages": [HumanMessage(content="actual ASR input"), AIMessage(content="Actual final answer")],
                 "session_id": "S000001", "session_ended": False}
        metadata = {"run_id": "run", "config": "full", "scenario_id": "test", "call": "call_1", "turn": 1}
        row, _evidence = capture_turn(state, metadata, 10_000_000, 15_000_000, customer_text="actual ASR input")
    finally:
        current_turn.reset(token)
    assert row["latency"] == {"ttft_ms": 2, "total_ms": 5}


def test_shared_phone_new_caller_must_not_inherit_previous_persons_memory():
    evidence = {"prior_episode_session_ids": [], "profile_source_session_ids": [], "profile_fact_keys": [],
                "customer_fingerprint": "caller-two", "identity_resolution": {"status": "resolved", "different_caller_declared": True}}
    assert runner.continuity_errors(evidence, "S000001", "caller-one", "full") == []
    leaked = {**evidence, "prior_episode_session_ids": ["S000001"]}
    assert "Loaded another caller's memory on a shared phone" in runner.continuity_errors(leaked, "S000001", "caller-one", "full")
    unverified = {**evidence, "identity_resolution": {"status": "ambiguous", "different_caller_declared": True}}
    assert runner.continuity_errors(unverified, "S000001", "caller-one", "full") == []
    assert "Previous call memory was not loaded" in runner.continuity_errors({**evidence, "customer_fingerprint": "caller-one"}, "S000001", "caller-one", "full")
