"""Exercise the actual capture/review/index/regression loop without external services."""
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, messages_to_dict
import pytest

from src.knowledge_gap.capture import record_turn, record_outcome
from src.knowledge_gap.store import GapStore
from src.knowledge_gap.evaluation import check_regression, export_scenario
from src.knowledge_gap.__main__ import main

QUESTION = "Túi vận chuyển thú cưng có được mang vào cửa hàng không?"
ANSWER = "Khách có thể mang thú cưng trong túi vận chuyển đóng kín vào khu tiếp đón."
CHECKS = {"required_patterns": ["thú cưng", "túi.*đóng kín", "khu tiếp đón"], "forbidden_patterns": ["miễn phí"]}


@pytest.fixture(autouse=True)
def local_gap_test_backend(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_GAP_BACKEND", "sqlite")


def capture(store, question=QUESTION, reply="Em chưa có thông tin về điều này ạ.", sections=None, status="success", turn="S000001-T001", **state):
    messages = [HumanMessage(content=question), AIMessage(content="", tool_calls=[{
        "id": "lookup", "name": "policy.lookup", "args": {"topic": "faq", "query": question}}]),
        ToolMessage(content=json.dumps({"status": status, "sections": sections or []}), tool_call_id="lookup", name="policy.lookup"),
        AIMessage(content=reply)]
    payload = {"messages": messages_to_dict(messages),
               "tool_calls": [{"id": "lookup", "name": "policy.lookup", "args": {"topic": "faq"}}],
               "tool_results": [{"tool_call_id": "lookup", "name": "policy.lookup", "result": {"status": status, "sections": sections or []}}],
               "identity": {"phone": "0901234567", "name": "Lan"}}
    return record_turn({"session_id": "S000001", "turn_id": turn, **state}, payload, store)


def approved(store):
    gap_id = capture(store)
    store.review(gap_id, "approve", "reviewer", answer=ANSWER, source="Verified shop accessibility document", checks=CHECKS)
    return gap_id


def test_existing_database_accepts_multiple_gap_questions_in_one_turn(tmp_path):
    store = GapStore(tmp_path)
    first_id = capture(store)
    with sqlite3.connect(store.db) as connection:
        connection.executescript("""
            ALTER TABLE observations RENAME TO observations_current;
            CREATE TABLE observations (gap_id TEXT NOT NULL, session_ref TEXT NOT NULL,
                turn_ref TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(session_ref, turn_ref));
            INSERT INTO observations SELECT * FROM observations_current;
            DROP TABLE observations_current;
        """)
    second = "Có chỗ để xe đạp không?"
    order = "Đơn hàng của tôi đang ở đâu?"
    lookups = [{"args": {"topic": "faq"}, "result": {"status": "success"}}]
    unanswered = [
        {"question": {"query": second, "kind": "policy"}, "lookups": lookups, "kind": "missing_knowledge"},
        {"question": {"query": order, "kind": "order"}, "lookups": [], "kind": "lookup_missing"},
    ]
    ids = capture(store, lookup_questions=[item["question"] for item in unanswered],
                  unanswered_lookup_questions=unanswered)
    rows = {gap["id"]: gap for gap in store.list()}
    assert {key: rows[key]["observations"][0]["question"] for key in [first_id, *ids]} == {
        first_id: QUESTION, ids[0]: second, ids[1]: order,
    }
    with pytest.raises(ValueError):
        store.review(ids[1], "approve", "reviewer", answer=ANSWER, source="doc", checks=CHECKS)


def test_complete_loop_keeps_unapproved_knowledge_invisible_and_deduplicates(tmp_path):
    store = GapStore(tmp_path)
    gap_id = capture(store)
    assert store.search(QUESTION, "faq") == []
    assert capture(store, turn="S000001-T002") == gap_id
    assert capture(store, turn="S000001-T002") == gap_id
    gap = store.list()[0]
    assert len(gap["observations"]) == 2
    store.review(gap_id, "approve", "reviewer", answer=ANSWER, source="Verified document", checks=CHECKS)
    assert store.search(QUESTION, "faq") == []
    case = store.apply(gap_id)
    assert store.search(QUESTION, "faq")[0]["id"] == gap_id
    assert store.search("Bao giờ được giao máy lọc nước?", "faq") == []
    assert store.search(QUESTION, "delivery") == []
    store.apply(gap_id)
    assert store.policy_path.read_text(encoding="utf-8").count("## [" + gap_id + "]") == 1
    assert len(list((store.root / "regression").glob("*.json"))) == 1
    exported = export_scenario(case, tmp_path / "scenarios")
    scenario = json.loads(exported.read_text(encoding="utf-8"))
    assert scenario["calls"]["call_1"]["customer_turns"] == [QUESTION]
    assert ANSWER not in exported.read_text(encoding="utf-8")
    record_outcome("S000001", "hen_goi_lai", store)
    assert store.list()[0]["feedback"][0]["source"] == "outcome"


@pytest.mark.parametrize("question", ["Shop có giá sàn bao nhiêu?", "Nhà cung cấp là ai?", "Máy có chữa bệnh không?"])
def test_restricted_questions_are_not_gaps(tmp_path, question):
    store = GapStore(tmp_path)
    assert capture(store, question=question) is None
    assert not store.db.exists()


def test_real_capture_masks_identity_and_does_not_promote_technical_failures(tmp_path):
    store = GapStore(tmp_path)
    gap_id = capture(store, question="Lan hỏi thú cưng, gọi 0901234567 nhé?", status="unavailable")
    raw = json.dumps(store.list(), ensure_ascii=False)
    assert "0901234567" not in raw and '"Lan ' not in raw
    assert store.list()[0]["kind"] == "technical_error"
    with pytest.raises(ValueError, match="Infrastructure"):
        store.review(gap_id, "approve", "reviewer", answer=ANSWER, source="doc", checks=CHECKS)


def test_call_attribution_keeps_customer_private_and_eval_references(tmp_path):
    from types import SimpleNamespace
    from src.graph.runtime import current_turn
    store = GapStore(tmp_path)
    token = current_turn.set(SimpleNamespace(eval_metadata={
        "scenario_id": "SAMPLE-01", "call": "call_2", "turn": 3,
        "run_id": "round-1", "config": "full", "customer_phone": "0901234567",
    }))
    try:
        capture(store, customer_id="private-customer-123", turn_number=3)
        capture(store, customer_id="private-customer-123", turn_number=4, turn="T004")
        capture(store, customer_id="private-customer-456", turn_number=5, turn="T005")
    finally:
        current_turn.reset(token)
    observations = store.list()[0]["observations"]
    contexts = [item["call_context"] for item in observations]
    assert contexts[0]["customer_ref"] == contexts[1]["customer_ref"]
    assert contexts[0]["customer_ref"] != contexts[2]["customer_ref"]
    assert contexts[0]["scenario_id"] == "SAMPLE-01"
    assert contexts[0]["turn_number"] == 3
    assert observations[0]["session_ref"] == "S000001"
    raw = json.dumps(observations)
    assert "private-customer-123" not in raw and "0901234567" not in raw


def test_failed_publication_stays_approved_and_can_be_retried(tmp_path, monkeypatch):
    store = GapStore(tmp_path)
    gap_id = approved(store)
    import src.knowledge_gap.store as module
    original = module.atomic_json
    monkeypatch.setattr(module, "atomic_json", lambda *_a: (_ for _ in ()).throw(OSError("disk failure")))
    with pytest.raises(OSError):
        store.apply(gap_id)
    assert store.list()[0]["status"] == "approved"
    assert store.search(QUESTION, "faq") == []
    monkeypatch.setattr(module, "atomic_json", original)
    store.apply(gap_id)
    assert store.list()[0]["status"] == "applied"


def test_sku_and_effective_date_filters(tmp_path):
    store = GapStore(tmp_path)
    gap_id = capture(store)
    store.review(gap_id, "approve", "reviewer", answer=ANSWER, source="doc", checks=CHECKS,
                 sku="SKU-1", valid_from="2026-11-01", valid_to="2026-12-01")
    store.apply(gap_id)
    assert store.search(QUESTION, "faq", "SKU-1", "2026-11-13")
    assert not store.search(QUESTION, "faq", "SKU-2", "2026-11-13")
    assert not store.search(QUESTION, "faq", "SKU-1", "2026-10-31")


def test_reopening_withdraws_old_knowledge_and_keeps_audit(tmp_path):
    store = GapStore(tmp_path)
    gap_id = approved(store)
    store.apply(gap_id)
    store.review(gap_id, "open", "reviewer", reason="Recheck public source")
    assert not store.search(QUESTION, "faq")
    assert gap_id not in store.policy_path.read_text(encoding="utf-8")
    assert ANSWER in json.dumps(store.list()[0]["history"], ensure_ascii=False)


def test_verification_uses_agent_text_and_actual_retrieval_not_expected_answer(tmp_path):
    store = GapStore(tmp_path)
    gap_id = approved(store)
    case = store.apply(gap_id)
    tools = [{"name": "policy.lookup", "result": {"sections": store.search(QUESTION, "faq")}}]
    assert not check_regression(case, [{"agent_text": "Em chưa có thông tin", "tool_calls": tools}])["passed"]
    assert not check_regression(case, [{"agent_text": ANSWER}])["passed"]
    assert check_regression(case, [{"agent_text": ANSWER, "tool_calls": tools}])["passed"]
    before = tmp_path / "before.jsonl"
    after = tmp_path / "after.jsonl"
    before.write_text(json.dumps({"scenario_id": gap_id, "customer_text": QUESTION, "agent_text": "Em chưa có thông tin"}), encoding="utf-8")
    after.write_text(json.dumps({"scenario_id": gap_id, "customer_text": QUESTION, "agent_text": ANSWER, "tool_calls": tools}), encoding="utf-8")
    assert main(["--directory", str(tmp_path), "verify", gap_id, "--before", str(before), "--after", str(after), "--out", str(tmp_path / "verification.json")]) == 0
    assert store.list()[0]["status"] == "verified"


def test_policy_lookup_consumes_reviewed_supplement(tmp_path, monkeypatch):
    from src.tools import tool_repository as tools
    monkeypatch.setenv("KNOWLEDGE_GAP_DIR", str(tmp_path))
    monkeypatch.setattr(tools, "_policy_sections_from_qdrant", lambda _t, _f, sections: (sections, "fixture"))
    store = GapStore(tmp_path)
    gap_id = approved(store)
    original = tools.policy_lookup.invoke({"topic": "faq", "query": QUESTION})
    assert not any(s["id"] == gap_id for s in original["sections"])
    store.apply(gap_id)
    result = tools.policy_lookup.invoke({"topic": "faq", "query": QUESTION})
    assert any(s["id"] == gap_id for s in result["sections"])
    assert result["knowledge_gap_sha256"] != original["knowledge_gap_sha256"]


def test_staff_api_uses_eval_gap_and_persists_review_for_policy_lookup(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.api.dependencies import require_internal_token
    from src.api.errors import install_error_handlers
    from src.api.routers.knowledge_gaps import router
    from src.tools import tool_repository as tools

    store = GapStore(tmp_path)
    monkeypatch.setenv("KNOWLEDGE_GAP_DIR", str(tmp_path))
    monkeypatch.setenv("KNOWLEDGE_GAP_POLICY_PATH", str(store.policy_path))
    monkeypatch.setenv("KNOWLEDGE_GAP_SUPPLEMENTS_ENABLED", "true")
    monkeypatch.setenv("BACKEND_INTERNAL_TOKEN", "fixture-internal-token")
    monkeypatch.setattr(tools, "_policy_sections_from_qdrant", lambda _t, _f, sections: (sections, "fixture"))
    gap_id = store.record(QUESTION, "faq", "missing_knowledge", {
        "session_ref": "eval", "turn_ref": "T001", "source": "evaluation_execution",
    })
    app = FastAPI()
    install_error_handlers(app)
    from fastapi import Depends
    app.include_router(router, prefix="/api", dependencies=[Depends(require_internal_token)])
    client = TestClient(app)
    root = "/api/knowledge-gaps"
    assert client.get(root).status_code == 401
    headers = {"X-Internal-Token": "fixture-internal-token"}
    item, = client.get(root, headers=headers).json()["data"]
    assert item["sources"] == ["evaluation_execution"] and item["status"] == "open"
    assert "observations" not in item
    endpoint = f"{root}/{gap_id}/review"
    decision = {"decision": "approve", "expected_updated_at": item["updated_at"],
                "answer": ANSWER, "source": "Confirmed store document", "required_phrases": ["thú cưng"]}
    with monkeypatch.context() as failure:
        def fail_publish(*_args, **_kwargs):
            raise OSError("simulated write failure")
        failure.setattr(GapStore, "publish_document", fail_publish)
        response = client.post(endpoint, headers=headers, json=decision).json()
    assert response["apply_error"] and response["gap"]["status"] == "approved"
    assert not store.search(QUESTION, "faq")
    assert client.post(endpoint, headers=headers, json=decision).status_code == 409
    applied = client.post(endpoint, headers=headers, json={
        "decision": "apply", "expected_updated_at": response["gap"]["updated_at"],
    }).json()
    assert applied["gap"]["status"] == "applied"
    detail = client.get(f"{root}/{gap_id}", headers=headers).json()
    assert detail["review"]["reviewer"] == "Workspace"
    assert (tmp_path / "regression" / f"{gap_id}.json").is_file()
    assert gap_id in store.policy_path.read_text(encoding="utf-8")
    result = tools.policy_lookup.invoke({"topic": "faq", "query": QUESTION})
    assert any(section["id"] == gap_id for section in result["sections"])


def test_parallel_observations_do_not_duplicate_gap(tmp_path):
    store = GapStore(tmp_path)
    with ThreadPoolExecutor(max_workers=3) as pool:
        ids = list(pool.map(lambda i: capture(store, turn=f"S000001-T{i:03}"), range(1, 4)))
    assert len(set(ids)) == 1
    assert len(store.list()[0]["observations"]) == 3


def test_persisted_real_turn_automatically_captures_gap(tmp_path, monkeypatch):
    from src.graph.nodes import persistence_nodes
    monkeypatch.setenv("KNOWLEDGE_GAP_DIR", str(tmp_path))
    monkeypatch.setattr("src.graph.evidence.reusable_evidence", lambda _state: [])
    class Store:
        def append_turn(self, **_kwargs):
            return 1
    monkeypatch.setattr(persistence_nodes, "get_working_memory_store", lambda: Store())
    messages = [HumanMessage(content=QUESTION), AIMessage(content="", tool_calls=[{
        "id": "p", "name": "policy.lookup", "args": {"topic": "faq", "query": QUESTION}}]),
        ToolMessage(content='{"status":"success","sections":[]}', tool_call_id="p", name="policy.lookup"),
        AIMessage(content="Em chưa có thông tin về điều này ạ.")]
    result = persistence_nodes.persist_turn_node({"session_id": "S000001", "turn_id": "S000001-T001", "messages": messages})
    assert result["turn_number"] == 1
    assert GapStore(tmp_path).list()[0]["question"] == QUESTION
    assert GapStore(tmp_path).list()[0]["observations"][0]["call_context"]["turn_number"] == 1


def test_golden_comparison_reveals_regression_hidden_by_unchanged_total(tmp_path):
    import hashlib
    from src.knowledge_gap.evaluation import compare_rounds
    golden = tmp_path / "golden"
    golden.mkdir()
    hashes = []
    for sid in ("A", "B"):
        path = golden / f"{sid}.json"
        scenario = {"scenario_id": sid, "calls": {"call_1": {"customer_turns": ["Câu hỏi công khai"],
                    "success_if": {"tool_called": "policy.lookup"}}}}
        path.write_text(json.dumps(scenario), encoding="utf-8")
        hashes.append({"scenario_id": sid, "scenario_sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    def trace(path, winner):
        rows = [{"scenario_id": sid, "call": "call_1", "turn": 1, "config": "full", "run_id": path.stem,
                 "customer_text": "Câu hỏi công khai", "agent_text": "fixture", "questions": [], "claims": [],
                 "facts_used": [], "memory_writes": [], "latency": {"total_ms": 10, "ttft_ms": 5},
                 "tool_calls": [{"name": "policy.lookup", "args": {}}] if sid == winner else []} for sid in ("A", "B")]
        path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    before, after = tmp_path / "b.jsonl", tmp_path / "a.jsonl"
    trace(before, "A")
    trace(after, "B")
    manifest = {"status": "completed", "scenarios": hashes, "backend": {
        "models": {"name": "fixture"}, "execution": {"temperature": 0},
        "application_sha256": "fixture-code", "reference_runtime_sha256": "fixture-data", "knowledge_gap_sha256": "fixture-overlay"}}
    result = compare_rounds(golden, before, after, manifest, manifest)
    assert result["before"]["task_success_rate"]["value"] == result["after"]["task_success_rate"]["value"] == 50
    assert len(result["changed_cases"]) == 2
    assert result["regressions"][0]["scenario"] == "A"
    scenario_path = golden / "A.json"
    scenario_path.write_text(scenario_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(ValueError, match="files differ"):
        compare_rounds(golden, before, after, manifest, manifest)
