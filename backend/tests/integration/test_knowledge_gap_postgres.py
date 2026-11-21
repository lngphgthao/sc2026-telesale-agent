"""Opt-in Supabase tests: changes to feature-owned tables are always rolled back."""
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import text

from src.knowledge_gap.store import GapStore, ROOT
from src.knowledge_gap.postgres_store import PostgresGapStore
from src.knowledge_gap.migrate import ensure_schema, import_snapshot, schema_signature

pytestmark = pytest.mark.skipif(os.getenv("KNOWLEDGE_GAP_TEST_POSTGRES") != "true",
                                reason="Set KNOWLEDGE_GAP_TEST_POSTGRES=true for rollback-only Supabase tests")


@pytest.fixture
def cloud():
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    engine = PostgresGapStore().engine
    with engine.connect() as c:
        tx = c.begin()
        before = schema_signature(c)
        try:
            c.execute(text("SELECT pg_advisory_xact_lock(14022026, 1)"))
            ensure_schema(c)
            yield PostgresGapStore(connection=c)
            assert schema_signature(c) == before
        finally:
            tx.rollback()


def observe(store, question="Cửa hàng có bàn thử KGROLLBACK không?", topic="faq", kind="missing_knowledge"):
    return store.record(question, topic, kind, {
        "session_ref": "KG-TEST-ROLLBACK", "turn_ref": "T001", "source": "evaluation_execution",
        "question": question, "reply": "Em chưa có thông tin ạ.",
        "call_context": {"customer_ref": "KH-TEST", "scenario_id": "KG-ROLLBACK"},
    })


def test_cloud_record_review_apply_search_and_stale_edit(cloud):
    gap_id = observe(cloud)
    assert observe(cloud) == gap_id
    row = cloud.list(gap_id=gap_id)[0]
    assert len(row["observations"]) == 1
    assert row["observations"][0]["call_context"]["scenario_id"] == "KG-ROLLBACK"
    assert cloud.search(row["question"], "faq") == []
    revision = cloud.review(gap_id, "approve", "Test reviewer", answer="Khách dùng bàn thử KGROLLBACK tại khu vực phía trước cửa hàng.",
                            source="Test public document", checks={"required_patterns": ["bàn thử KGROLLBACK"]},
                            expected_updated_at=row["updated_at"])
    with pytest.raises(ValueError, match="Gap changed"):
        cloud.review(gap_id, "reject", "Other reviewer", expected_updated_at=row["updated_at"])
    case = cloud.apply(gap_id, expected_updated_at=revision)
    assert cloud.regression_case(gap_id) == case
    assert cloud.list(gap_id=gap_id)[0]["status"] == "applied"
    assert cloud.search(row["question"], "faq")[0]["id"] == gap_id
    assert cloud.search(row["question"], "faq")[0]["source"].startswith("supabase:public.knowedge_gap_supplements#")
    assert cloud.search("Giao hàng quận khác có miễn phí không?", "faq") == []
    snapshot = cloud.snapshot()
    cloud.feedback(gap_id, "evaluator", "test-report", {"passed": True})
    cloud.feedback(gap_id, "evaluator", "test-report", {"passed": False})
    assert len(cloud.list(gap_id=gap_id)[0]["feedback"]) == 1
    assert cloud.snapshot() == snapshot
    cloud.review(gap_id, "open", "Test reviewer")
    assert cloud.search(row["question"], "faq") == []
    assert cloud.snapshot() != snapshot


def test_cloud_import_is_idempotent_and_does_not_overwrite(cloud, tmp_path):
    local = GapStore(tmp_path)
    gap_id = observe(local, question="Cửa hàng có hỗ trợ bơm xe đạp không?")
    with local.read() as c:
        snapshot = {table: [dict(row) for row in c.execute("SELECT * FROM " + table)]
                    for table in ("gaps", "observations", "feedback", "history", "supplements")}
    snapshot["regression_cases"] = []
    assert import_snapshot(cloud, snapshot) == import_snapshot(cloud, snapshot)
    assert cloud.list(gap_id=gap_id)[0]["question"] == local.list()[0]["question"]
    snapshot["gaps"][0]["question"] = "Changed question"
    with pytest.raises(ValueError, match="Cloud import conflict"):
        import_snapshot(cloud, snapshot)
    assert cloud.list(gap_id=gap_id)[0]["question"] != "Changed question"


def test_cloud_blocks_business_and_technical_approval_and_filters_scope(cloud):
    for question, topic, kind in (("Giá máy bao nhiêu?", "price", "lookup_missing"),
                                   ("Shop có chỗ sạc xe không?", "faq", "technical_error")):
        gap_id = observe(cloud, question, topic, kind)
        with pytest.raises(ValueError):
            cloud.review(gap_id, "approve", "Tester", answer="Không thu phí.", source="Test",
                         checks={"required_patterns": ["phí"]})
    gap_id = observe(cloud, "Có tặng túi đựng giày không?")
    cloud.review(gap_id, "approve", "Tester", answer="Có tặng túi đựng giày.", source="Test",
                 checks={"required_patterns": ["túi"]}, sku="SKU-KG-TEST", valid_from="2026-11-01", valid_to="2026-11-30")
    cloud.apply(gap_id)
    assert cloud.search("Có tặng túi đựng giày không?", "faq", sku="SKU-KG-TEST", on="2026-11-14")
    assert not cloud.search("Có tặng túi đựng giày không?", "faq", sku="OTHER", on="2026-11-14")
    assert not cloud.search("Có tặng túi đựng giày không?", "faq", sku="SKU-KG-TEST", on="2026-12-01")


def test_cloud_api_uses_same_store_and_returns_revision_conflict(cloud, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.api.routers import knowledge_gaps
    from src.api.errors import install_error_handlers
    gap_id = observe(cloud, "Có quầy hỗ trợ khách tại cửa hàng không?")
    monkeypatch.setattr(knowledge_gaps, "GapStore", lambda: cloud)
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(knowledge_gaps.router, prefix="/api")
    with TestClient(app) as client:
        row = client.get(f"/api/knowledge-gaps/{gap_id}").json()
        decision = {"decision": "approve", "expected_updated_at": row["updated_at"],
                    "answer": "Có quầy hỗ trợ khách tại cửa hàng.", "source": "Test public document",
                    "required_phrases": ["quầy hỗ trợ"]}
        result = client.post(f"/api/knowledge-gaps/{gap_id}/review", json=decision)
        assert result.status_code == 200, result.text
        assert result.json()["gap"]["status"] == "applied"
        assert client.post(f"/api/knowledge-gaps/{gap_id}/review", json=decision).status_code == 409
        assert client.get(f"/api/knowledge-gaps/{gap_id}").json()["review"]["answer"] == decision["answer"]
