"""W7: the Knowledge Gap loop reports its backlog honestly and records who really reviewed.

* track: planner, infrastructure and tool-owned gaps are not counted as missing knowledge;
* reviewer: a shared ("Workspace") or tool identity cannot approve; the web API records the signed-in
  staff account and the CLI is recorded as an unverified ``cli`` review;
* verify: a pass needs repeated runs on both sides and a before-run that could not answer.
"""
import json

import pytest
from vectoriis.api.errors import ApiError
from vectoriis.api.routers import knowledge_gaps
from vectoriis.modules.knowledge.gaps import __main__ as gap_cli
from vectoriis.modules.knowledge.gaps.evaluation import ledger_report
from vectoriis.modules.knowledge.gaps.store import GapStore, check_reviewer, track

QUESTION = "Đổi hàng có cần hộp nguyên vẹn không?"
CHECKS = {"required_patterns": ["hộp"]}


def _observation(n=1):
    return {"session_ref": f"S{n}", "turn_ref": f"T{n}", "source": "conversation"}


@pytest.fixture()
def store(tmp_path):
    return GapStore(tmp_path / "gaps")


def _gap(store, question=QUESTION, topic="returns", kind="missing_knowledge", n=1):
    return store.record(question, topic, kind, _observation(n))


def _approve(store, gap_id, reviewer="Nguyễn An", kind="cli"):
    store.review(gap_id, "approve", reviewer, answer="Cần còn hộp và tem.", source="chinh-sach-doi-tra.md#DT-02",
                 checks=CHECKS, reviewer_kind=kind)
    store.apply(gap_id)


# --------------------------------------------------------------------------- track

@pytest.mark.parametrize("kind,topic,expected", [
    ("missing_knowledge", "returns", "knowledge"),
    ("retrieval_review", "warranty", "knowledge"),
    ("lookup_missing", "returns", "planner"),
    ("lookup_missing", "price", "planner"),
    ("technical_error", "returns", "engineering"),
    ("missing_knowledge", "price", "out_of_scope"),
    ("missing_knowledge", "stock", "out_of_scope"),
])
def test_track(kind, topic, expected):
    assert track(kind, topic) == expected


# --------------------------------------------------------------------------- reviewer

@pytest.mark.parametrize("reviewer,kind", [
    ("Workspace", "cli"), ("assistant", "cli"), ("Claude", "cli"), ("  ", "cli"),
    ("staff:alice", "cli"),            # the CLI cannot claim a signed-in account
    ("alice", "staff"),                # a staff review carries the forwarded account
    ("staff:Workspace", "staff"),
    ("Nguyễn An", "robot"),
])
def test_unattributable_reviewers_are_refused(reviewer, kind):
    with pytest.raises(ValueError):
        check_reviewer(reviewer, kind)


def test_named_reviewers_are_accepted():
    assert check_reviewer("staff:alice", "staff") == "staff:alice"
    assert check_reviewer("Nguyễn An", "cli") == "Nguyễn An"


def test_review_records_the_reviewer_kind(store):
    gap_id = _gap(store)
    _approve(store, gap_id, "staff:alice", "staff")
    review = store.list(gap_id=gap_id)[0]["review"]
    assert review["reviewer"] == "staff:alice" and review["reviewer_kind"] == "staff"


def test_workspace_can_no_longer_approve(store):
    gap_id = _gap(store)
    with pytest.raises(ValueError, match="named person"):
        store.review(gap_id, "approve", "Workspace", answer="x", source="y", checks=CHECKS)


# --------------------------------------------------------------------------- web API

@pytest.fixture()
def api_store(tmp_path, monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_GAP_DIR", str(tmp_path / "api-gaps"))
    return GapStore()


def _review_request(store, gap_id, decision="approve"):
    gap = store.list(gap_id=gap_id)[0]
    return knowledge_gaps.ReviewRequest(
        decision=decision, expected_updated_at=gap["updated_at"], answer="Cần còn hộp và tem.",
        source="chinh-sach-doi-tra.md#DT-02", required_phrases=["hộp"])


def test_api_review_without_a_signed_in_staff_account_is_refused(api_store):
    gap_id = _gap(api_store)
    with pytest.raises(ApiError) as error:
        knowledge_gaps.review_gap(gap_id, _review_request(api_store, gap_id), x_staff_user=None)
    assert error.value.status_code == 403
    assert api_store.list(gap_id=gap_id)[0]["status"] == "open"


def test_api_review_records_the_forwarded_staff_account(api_store):
    gap_id = _gap(api_store)
    gap = knowledge_gaps.review_gap(gap_id, _review_request(api_store, gap_id), x_staff_user="tr%C3%BAc")["gap"]
    assert gap["status"] == "applied" and gap["reviewer_kind"] == "staff" and gap["track"] == "knowledge"
    assert api_store.list(gap_id=gap_id)[0]["review"]["reviewer"] == "staff:trúc"


# --------------------------------------------------------------------------- report

def test_report_separates_tracks_and_reviewer_provenance(store):
    knowledge = _gap(store)
    _gap(store, "Còn hàng không?", "returns", "lookup_missing", 2)
    _gap(store, "Giá bao nhiêu?", "price", "missing_knowledge", 3)
    _gap(store, "Lỗi hệ thống", "returns", "technical_error", 4)
    staff_gap = _gap(store, "Đổi size mất bao lâu?", "returns", "missing_knowledge", 5)
    _gap(store, "Bảo hành pin bao lâu?", "warranty", "missing_knowledge", 6)
    _approve(store, knowledge, "Nguyễn An", "cli")
    _approve(store, staff_gap, "staff:alice", "staff")

    report = ledger_report(store.list())
    assert report["total"] == 6
    assert report["open_knowledge_gaps"] == 1
    assert report["by_track"]["planner"] == {"open": 1}
    assert report["by_track"]["out_of_scope"] == {"open": 1}
    assert report["by_track"]["engineering"] == {"open": 1}
    assert report["reviews"] == {"staff": 1, "cli": 1, "unattributed": 0}


def test_reviews_from_before_reviewer_kind_are_unattributed():
    gap = {"kind": "missing_knowledge", "topic": "returns", "status": "applied",
           "review": {"reviewer": "Workspace"}, "feedback": []}
    assert ledger_report([gap])["reviews"]["unattributed"] == 1


# --------------------------------------------------------------------------- verify

def _trace(path, gap_id, text, cites=True):
    sections = [{"id": gap_id, "text": "Cần còn hộp và tem."}] if cites else []
    row = {"scenario_id": gap_id, "customer_text": QUESTION, "agent_text": text,
           "tool_calls": [{"name": "policy.lookup", "result": {"sections": sections}}]}
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _verify(tmp_path, store, gap_id, before_texts, after_texts, *extra):
    before = [_trace(tmp_path / f"b{i}.jsonl", gap_id, text, cites=False) for i, text in enumerate(before_texts)]
    after = [_trace(tmp_path / f"a{i}.jsonl", gap_id, text) for i, text in enumerate(after_texts)]
    out = tmp_path / "verdict.json"
    code = gap_cli.main(["--directory", str(store.root), "verify", gap_id, "--before", *map(str, before),
                         "--after", *map(str, after), "--out", str(out), *extra])
    return code, json.loads(out.read_text(encoding="utf-8")), store.list(gap_id=gap_id)[0]["status"]


ABSTAINED = "Dạ em chưa có thông tin về việc này ạ."
ANSWERED = "Dạ sản phẩm cần còn hộp và tem ạ."


def test_verify_passes_only_with_repeated_discriminating_runs(tmp_path, store):
    gap_id = _gap(store)
    _approve(store, gap_id)
    code, verdict, status = _verify(tmp_path, store, gap_id, [ABSTAINED] * 3, [ANSWERED] * 3)
    assert code == 0 and verdict["passed"] and verdict["discriminating"] and status == "verified"


def test_verify_with_one_run_is_not_evidence(tmp_path, store):
    gap_id = _gap(store)
    _approve(store, gap_id)
    code, verdict, status = _verify(tmp_path, store, gap_id, [ABSTAINED], [ANSWERED])
    assert code == 1 and not verdict["passed"] and "Fewer than 3" in verdict["qualification"] and status == "applied"


def test_verify_fails_when_the_agent_already_answered_without_the_supplement(tmp_path, store):
    gap_id = _gap(store)
    _approve(store, gap_id)
    code, verdict, _ = _verify(tmp_path, store, gap_id, [ABSTAINED, ANSWERED, ABSTAINED], [ANSWERED] * 3)
    assert code == 1 and not verdict["discriminating"] and verdict["before_already_met_answer_checks"]
    assert ledger_report(store.list())["verification"] == {"runs": 1, "passed": 0, "non_discriminating": 1}


def test_verify_fails_when_one_after_run_misses(tmp_path, store):
    gap_id = _gap(store)
    _approve(store, gap_id)
    code, verdict, _ = _verify(tmp_path, store, gap_id, [ABSTAINED] * 3, [ANSWERED, ABSTAINED, ANSWERED])
    assert code == 1 and verdict["after_pass_count"] == 2


def test_planner_cases_name_the_skipped_lookup(store):
    _gap(store, "Đơn của chị tới đâu rồi?", "order", "lookup_missing", 1)
    price = _gap(store, "Máy này giá bao nhiêu?", "price", "lookup_missing", 2)
    store.record("Máy này giá bao nhiêu?", "price", "lookup_missing", _observation(3))
    _gap(store, QUESTION)  # knowledge track: not a planner case
    from vectoriis.modules.knowledge.gaps.evaluation import planner_cases
    cases = planner_cases(store.list())
    assert [(case["topic"], case["expected_tool"]) for case in cases] == [
        ("price", "pricing.get_quote"), ("order", "order.status")]
    assert cases[0]["gap_id"] == price and cases[0]["observations"] == 2
