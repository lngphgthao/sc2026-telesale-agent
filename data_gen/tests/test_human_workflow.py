"""Kiểm tra hành vi luồng brief → kiểm tra → duyệt → sinh."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from data_gen.generation import gen_dialogue
from data_gen.tests.helpers import load_fixture_brief
from data_gen.workflow import Workspace


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    from data_gen.workflow import write_json

    source = tmp_path / "briefs"
    brief = load_fixture_brief("SC-002")
    brief["calls"] = brief["calls"][:1]
    brief["case_ids"] = ["B07"]
    brief["hard_case_tags"] = []
    write_json(source / "SC-002.json", brief)
    return Workspace(source, tmp_path / "output")


def answer_review_questions(monkeypatch: pytest.MonkeyPatch, yes: bool = True) -> None:
    answers = iter(
        (["y"] * 5 if yes else ["n"] * 5) + ["call_1: caller_identity đúng CRM"]
    )
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))


def test_draft_never_guesses_source_or_overwrites(workspace: Workspace) -> None:
    from data_gen.workflow import draft, read_json

    path = draft(workspace, "H06", "SC-003")
    value = read_json(path)
    assert value["customer_id"] == "TODO"
    assert value["calls"][0]["expected_outcome"] == "TODO"
    with pytest.raises(FileExistsError):
        draft(workspace, "H06", "SC-003")
    with pytest.raises(ValueError):
        draft(workspace, "H06", "../SC-004")


def test_check_and_status_do_not_change_source_or_call_llm(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow

    before = workflow.digest(workspace.brief_path("SC-002"))
    monkeypatch.setattr(
        workflow, "generate_turns", lambda *a, **k: pytest.fail("Không được gọi LLM")
    )
    result = workflow.check(workspace, "SC-002")
    state = workflow.status(workspace)
    assert not result["design_errors"]
    assert state["rows"][0]["state"] == "draft"
    assert workflow.digest(workspace.brief_path("SC-002")) == before
    card = Path(result["card"]).read_text(encoding="utf-8")
    assert "0958421083" not in card
    assert "_internal_price_floor_vnd" not in card


def test_generation_requires_current_human_design(workspace: Workspace) -> None:
    from data_gen.workflow import generate_one

    with pytest.raises(ValueError, match="Thiết kế"):
        generate_one(workspace, "SC-002")
    assert not (workspace.output / "raw").exists()


def test_frozen_output_is_not_regenerated(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    workflow.write_json(
        workspace.output / "reports/frozen_manifest.json", {"frozen": True}
    )
    monkeypatch.setattr(
        workflow, "generate_turns", lambda *a, **k: pytest.fail("Không được gọi LLM")
    )
    with pytest.raises(ValueError, match="freeze"):
        workflow.generate_one(workspace, "SC-002")


def test_design_review_stales_when_btc_sources_change(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    record = workflow.review(workspace, "SC-002", "design", "unit-test")
    assert record["decision"] == "accepted"
    assert workflow.approved(workspace, "SC-002", "design")
    monkeypatch.setattr(workflow, "source_digest", lambda: "nguồn BTC đã đổi")
    assert not workflow.approved(workspace, "SC-002", "design")


def test_rejected_review_does_not_restore_old_acceptance(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    answer_review_questions(monkeypatch, False)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    assert not workflow.approved(workspace, "SC-002", "design")


def test_tracker_shows_latest_decision_and_stale_review(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bảng giữ quyết định cuối và phân biệt rejected với review đã cũ."""
    from data_gen import workflow
    from data_gen.tracking import write_tracker

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "reviewer | 0912345678")
    ledger_before = workspace.ledger.read_bytes()
    path = write_tracker(workspace)
    text = path.read_text(encoding="utf-8")
    assert "brief 1/1, scenario 0/1, transcript 0/1" in text
    assert "Phụ trách" not in text
    assert "--reviewer" not in text
    assert "SC-002.json" in text and "Chưa sinh" in text
    assert "reviewer &#124; ******5678" in text
    assert "0912345678" not in text
    assert "call_1" in text and "UTC+7" in text
    assert workspace.ledger.read_bytes() == ledger_before

    answer_review_questions(monkeypatch, False)
    workflow.review(workspace, "SC-002", "design", "reviewer-2")
    text = write_tracker(workspace).read_text(encoding="utf-8")
    assert "Cần sửa" in text and "brief 0/1" in text
    assert "reviewer-2" in text and "reviewer &#124;" not in text

    source = workflow.read_json(workspace.brief_path("SC-002"))
    source["calls"][0]["story_hint"] += " Khách cân nhắc thêm."
    workflow.write_json(workspace.brief_path("SC-002"), source)
    text = write_tracker(workspace).read_text(encoding="utf-8")
    assert "| Duyệt lại | rejected | reviewer-2 |" in text


def test_tracker_marks_unclassified_briefs_without_assigning_cases(
    workspace: Workspace,
) -> None:
    """Mục tiêu chưa được chọn phải hiện rõ để reviewer quyết định."""
    from data_gen.tracking import write_tracker
    from data_gen.workflow import read_json, write_json

    path = workspace.brief_path("SC-002")
    brief = read_json(path)
    brief.pop("case_ids", None)
    brief["hard_case_tags"] = []
    write_json(path, brief)
    before = path.read_bytes()
    text = write_tracker(workspace).read_text(encoding="utf-8")
    assert "| Chưa gán |" in text
    assert "kết hợp nhiều B và H" in text
    assert path.read_bytes() == before


def test_review_cli_uses_single_reviewer(
    workspace: Workspace,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Lệnh duyệt chạy trực tiếp với ID và stage, tự ghi reviewer mặc định."""
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    workflow.main(
        [
            "--briefs",
            str(workspace.briefs),
            "--output",
            str(workspace.output),
            "review",
            "--id",
            "SC-002",
            "--stage",
            "design",
        ]
    )
    assert json.loads(capsys.readouterr().out)["reviewer"] == "human"
    assert workflow.latest_review(workspace, "SC-002", "design")["reviewer"] == "human"
    assert workflow.approved(workspace, "SC-002", "design")


def test_transcript_review_cli_uses_single_reviewer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLI transcript chuyển ghi chú đúng chỗ khi bỏ argument reviewer."""
    from data_gen.transcripts import corpus

    calls = []
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "transcripts",
            "review",
            "SC-002_call_1",
            "--decision",
            "rejected",
            "--notes",
            "Cần sửa lời khách",
        ],
    )
    monkeypatch.setattr(
        corpus, "review", lambda *args, **kwargs: calls.append((args, kwargs))
    )
    corpus.main()
    assert calls == [(("SC-002_call_1", "rejected"), {"notes": "Cần sửa lời khách"})]


@pytest.mark.parametrize("json_output", [False, True])
def test_status_cli_refreshes_tracker_for_reviewers(
    workspace: Workspace, json_output: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    """Status thường tạo bảng, chế độ JSON giữ đầu ra máy đọc độc lập."""
    from data_gen.workflow import main

    args = [
        "--briefs",
        str(workspace.briefs),
        "--output",
        str(workspace.output),
        "status",
    ]
    main(args + (["--json"] if json_output else []))
    tracker = workspace.output / "reports/REVIEW_TRACKER.md"
    assert tracker.exists() is (not json_output)
    output = capsys.readouterr()
    if json_output:
        assert json.loads(output.out)["scenarios"]["planned"] == 1
    else:
        assert str(tracker) in output.err


def test_dry_run_never_counts_as_generated_or_accepted(workspace: Workspace) -> None:
    from data_gen.workflow import generate_one, review, status

    generate_one(workspace, "SC-002", dry_run=True)
    result = status(workspace)
    assert result["scenarios"]["generated"] == result["scenarios"]["accepted"] == 0
    with pytest.raises(ValueError, match="design approval"):
        review(workspace, "SC-002", "scenario", "unit-test")


def test_generation_failure_records_manifest_and_marks_output_stale(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")

    def broken(*args, **kwargs):
        raise RuntimeError("daily quota exhausted")

    monkeypatch.setattr(workflow, "generate_turns", broken)
    with pytest.raises(RuntimeError, match="quota"):
        workflow.generate_one(workspace, "SC-002")
    entries = workflow.latest_manifest_entries(
        workspace.output / "reports/manifest.jsonl"
    )
    assert entries["SC-002"]["status"] == "failed"
    assert not workflow.production_current(workspace, "SC-002")


def test_transcript_acceptance_rechecks_missing_source_not_cached_validation(
    tmp_path: Path,
) -> None:
    from data_gen.transcripts.corpus import review

    path = tmp_path / "SC-002_call_1.json"
    path.write_text(
        json.dumps(
            {
                "transcript_id": path.stem,
                "review_status": "pending_review",
                "source_scenario_id": "SC-002",
                "validation": {"status": "passed"},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="missing_source"):
        review(
            path.stem,
            "accepted",
            "unit-test",
            directory=tmp_path,
            scenario_dir=tmp_path / "scenarios",
            brief_dir=tmp_path / "briefs",
        )
    assert (
        json.loads(path.read_text(encoding="utf-8"))["review_status"]
        == "pending_review"
    )


def mock_customer_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mock tại boundary API, giữ nguyên generation/assembly/validation thật."""
    turns = [
        "Tôi muốn hỏi áo khoác lông vũ để đi ngoài trời.",
        "Tôi tên Loan, gọi lại hỏi lựa chọn này.",
        "Tôi chưa đặt, muốn cân nhắc thêm.",
        "Gọi lại cho tôi ngày 21/11/2026 lúc 09:00 nhé.",
    ]
    monkeypatch.setattr(gen_dialogue, "complete", lambda *a, **k: json.dumps(turns))


def test_review_roundtrip_and_accepted_output_cannot_be_replaced(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    mock_customer_generation(monkeypatch)
    output = workflow.generate_one(workspace, "SC-002")
    assert workflow.production_current(workspace, "SC-002")
    assert not workflow.check(workspace, "SC-002")["artifact_errors"]
    monkeypatch.setattr(
        workflow,
        "generate_turns",
        lambda *a, **k: pytest.fail("Không sinh lại raw đang current"),
    )
    assert workflow.generate_one(workspace, "SC-002") == output
    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "scenario", "unit-test")
    assert workflow.status(workspace)["scenarios"]["accepted"] == 1
    artifact = workflow.read_json(output)
    artifact["notes"] += " nội dung bị đổi"
    workflow.write_json(output, artifact)
    assert workflow.status(workspace)["scenarios"]["accepted"] == 0
    with pytest.raises(ValueError, match="quyết định review"):
        workflow.generate_one(workspace, "SC-002")


def test_review_code_change_reassembles_without_another_llm_call(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    mock_customer_generation(monkeypatch)
    workflow.generate_one(workspace, "SC-002")
    monkeypatch.setattr(workflow, "code_digest", lambda: "review-report-code-changed")
    monkeypatch.setattr(
        workflow,
        "generate_turns",
        lambda *a, **k: pytest.fail("Payload và generation code không đổi"),
    )
    workflow.generate_one(workspace, "SC-002")
    assert workflow.production_current(workspace, "SC-002")


def test_input_mode_change_does_not_reuse_clean_only_raw(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    mock_customer_generation(monkeypatch)
    workflow.generate_one(workspace, "SC-002")
    path = workspace.brief_path("SC-002")
    source = workflow.read_json(path)
    source["calls"][0]["input_mode"] = "asr_transcript"
    workflow.write_json(path, source)
    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    monkeypatch.setattr(
        gen_dialogue,
        "make_asr_turns",
        lambda turns, **kwargs: [turn.lower() for turn in turns],
    )
    workflow.generate_one(workspace, "SC-002")
    raw = workflow.read_json(workspace.output / "raw/SC-002_c1.json")
    assert raw["generation_meta"]["input_mode"] == "asr_transcript"
    assert len(raw["customer_turns_asr"]) == len(raw["customer_turns"])


def test_transcript_routing_review_and_source_staleness(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow
    from data_gen.transcripts import corpus

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    mock_customer_generation(monkeypatch)
    workflow.generate_one(workspace, "SC-002")
    monkeypatch.setattr(
        corpus,
        "complete",
        lambda *a, **k: json.dumps(
            [
                "Dạ, em sẽ kiểm tra thông tin sản phẩm cho cô.",
                "Dạ, em ghi nhận tên cô để xác nhận đúng người.",
                "Dạ, cô có thể cân nhắc thêm trước khi quyết định.",
                "Dạ, em ghi nhận thời gian cô yêu cầu để kiểm tra lịch.",
            ]
        ),
    )
    result = corpus.generate_from_scenarios(
        workspace.output / "scenarios", workspace.briefs, output_dir=workspace.output
    )
    assert result["created"] == 1 and result["failed"] == 0
    path = workspace.output / "transcripts/SC-002_call_1.json"
    assert path.exists()
    assert not corpus.transcript_acceptance_errors(
        path, workspace.output / "scenarios", workspace.briefs
    )
    answer_review_questions(monkeypatch)
    workflow.review(workspace, path.stem, "transcript", "unit-test")
    assert workflow.status(workspace)["transcripts"]["accepted_current"] == 1
    from data_gen.tracking import write_tracker

    text = write_tracker(workspace).read_text(encoding="utf-8")
    assert "transcript 1/1" in text
    assert "| SC-002_call_1 | Transcript | Đã duyệt | accepted | unit-test |" in text
    source = workflow.read_json(workspace.brief_path("SC-002"))
    source["calls"][0]["story_hint"] += " Khách có thêm thắc mắc."
    workflow.write_json(workspace.brief_path("SC-002"), source)
    assert workflow.status(workspace)["transcripts"]["accepted_current"] == 0
    assert corpus.transcript_acceptance_errors(
        path, workspace.output / "scenarios", workspace.briefs
    )
    text = write_tracker(workspace).read_text(encoding="utf-8")
    assert "transcript 0/1" in text
    assert "| SC-002_call_1 | Transcript | Duyệt lại | accepted | unit-test |" in text


def test_no_evidence_never_accepts_design(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen.workflow import review

    answers = iter(["y"] * 5 + [""])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert review(workspace, "SC-002", "design", "unit-test")["decision"] == "rejected"


def test_malformed_brief_does_not_hide_other_status_rows(workspace: Workspace) -> None:
    from data_gen.workflow import check, status

    workspace.brief_path("SC-003").write_text('{"broken":', encoding="utf-8")
    result = status(workspace)
    assert len(result["rows"]) == 2
    assert (
        next(row for row in result["rows"] if row["id"] == "SC-003")["state"]
        == "blocked"
    )
    assert check(workspace, "SC-003")["design_errors"]
