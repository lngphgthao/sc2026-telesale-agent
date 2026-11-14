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


def test_publish_retry_keeps_one_review_and_counts_only_accepted_file(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "member")
    mock_customer_generation(monkeypatch)
    workflow.generate_one(workspace, "SC-002")
    replace = workflow.os.replace

    def fail_publish(source: Path, target: Path) -> None:
        if Path(target).parent == workspace.accepted_scenarios:
            raise OSError("Lỗi publish được mô phỏng")
        replace(source, target)

    monkeypatch.setattr(workflow.os, "replace", fail_publish)
    answer_review_questions(monkeypatch)
    with pytest.raises(OSError, match="publish"):
        workflow.review(workspace, "SC-002", "scenario", "member")
    assert workflow.status(workspace)["scenarios"]["accepted"] == 0
    before = workspace.ledger.read_bytes()
    monkeypatch.setattr(workflow.os, "replace", replace)
    monkeypatch.setattr("builtins.input", lambda _: pytest.fail("Retry dùng quyết định đã ghi"))
    workflow.review(workspace, "SC-002", "scenario", "member")
    assert workspace.ledger.read_bytes() == before
    assert workflow.status(workspace)["scenarios"]["accepted"] == 1


def test_frozen_bundle_links_four_splits_and_detects_source_changes(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from data_gen import workflow
    from data_gen.config import DATASET_CONFIG
    from data_gen.manifests import build_manifests, verify_frozen

    config = workspace.root / "config/dataset-config.json"
    config.parent.mkdir(parents=True)
    config.write_bytes(DATASET_CONFIG.read_bytes())
    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "member")
    mock_customer_generation(monkeypatch)
    workflow.generate_one(workspace, "SC-002")
    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "scenario", "member")
    bundle = build_manifests(workspace, freeze=True)
    assert set(bundle["manifests"]) == {"c1-m1", "c1-m2", "c4-m1", "c4-m2"}
    assert bundle["manifests"]["c4-m1"]["samples"] == 1
    assert verify_frozen(workspace.frozen) == bundle
    assert build_manifests(workspace, freeze=True) == bundle
    ledger_bytes = workspace.ledger.read_bytes()
    record = workflow.latest_review(workspace, "SC-002", "scenario")
    workflow.append_record(workspace.ledger, {**record, "decision": "rejected"})
    with pytest.raises(ValueError, match="review đã đổi"):
        verify_frozen(workspace.frozen)
    workspace.ledger.write_bytes(ledger_bytes)
    path = workspace.brief_path("SC-002")
    source = workflow.read_json(path)
    source["calls"][0]["story_hint"] += " Câu hỏi mới."
    workflow.write_json(path, source)
    with pytest.raises(ValueError, match="đổi sau freeze"):
        verify_frozen(workspace.frozen)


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
    assert not (workspace.raw).exists()


def test_frozen_output_is_not_regenerated(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    workflow.write_json(
        workspace.frozen, {"frozen": True}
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
    assert calls[0][0] == ("SC-002_call_1", "rejected")
    assert calls[0][1]["notes"] == "Cần sửa lời khách"
    assert isinstance(calls[0][1]["workspace"], Workspace)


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
    tracker = workspace.reports / "REVIEW_TRACKER.md"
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
        workspace.manifest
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
    output = workspace.scenario_path("SC-002")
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


def test_revalidate_rebinds_reviewed_output_only_when_rebuild_is_identical(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    mock_customer_generation(monkeypatch)
    workflow.generate_one(workspace, "SC-002")
    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "scenario", "unit-test")
    original_assemble = workflow.assemble_scenario
    monkeypatch.setattr(workflow, "code_digest", lambda: "code-changed")
    assert not workflow.production_current(workspace, "SC-002")

    monkeypatch.setattr(workflow, "assemble_scenario",
                        lambda *a: {**original_assemble(*a), "notes": "code mới đổi output"})
    with pytest.raises(ValueError, match="khác bản cũ"):
        workflow.revalidate(workspace, "SC-002")
    monkeypatch.setattr(workflow, "assemble_scenario", original_assemble)

    assert workflow.revalidate(workspace, "SC-002")["result"] == "revalidated"
    assert workflow.production_current(workspace, "SC-002")
    assert not workflow.approved(workspace, "SC-002", "scenario")
    assert workflow.revalidate(workspace, "SC-002")["result"] == "already_current"


def test_revalidate_refuses_edited_output(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    mock_customer_generation(monkeypatch)
    output = workflow.generate_one(workspace, "SC-002")
    artifact = workflow.read_json(output)
    artifact["notes"] += " sửa tay"
    workflow.write_json(output, artifact)
    monkeypatch.setattr(workflow, "code_digest", lambda: "code-changed")
    with pytest.raises(ValueError, match="file scenario"):
        workflow.revalidate(workspace, "SC-002")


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
    raw = workflow.read_json(workspace.raw / "SC-002_c1.json")
    assert raw["generation_meta"]["input_mode"] == "asr_transcript"
    assert len(raw["customer_turns_asr"]) == len(raw["customer_turns"])


def test_text_style_change_invalidates_variant_cache(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from data_gen import workflow

    source = workflow.read_json(workspace.brief_path("SC-002"))
    source["calls"][0].update(input_mode="chat_teencode", teencode_level="light", text_style="unaccented")
    workflow.write_json(workspace.brief_path("SC-002"), source)
    observed = []

    def variant(turns: list[str], **kwargs: object) -> list[str]:
        observed.append(kwargs["text_style"])
        return [str(kwargs["text_style"]) + " " + turn for turn in turns]

    mock_customer_generation(monkeypatch)
    monkeypatch.setattr(gen_dialogue, "make_asr_turns", variant)
    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "member")
    workflow.generate_one(workspace, "SC-002")
    source["calls"][0]["text_style"] = "vi_en"
    workflow.write_json(workspace.brief_path("SC-002"), source)
    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "member")
    workflow.generate_one(workspace, "SC-002")
    assert observed == ["unaccented", "vi_en"]
    assert workflow.read_json(workspace.raw / "SC-002_c1.json")["generation_meta"]["text_style"] == "vi_en"


def test_transcript_routing_review_and_source_staleness(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen import workflow
    from data_gen.transcripts import corpus

    answer_review_questions(monkeypatch)
    workflow.review(workspace, "SC-002", "design", "unit-test")
    mock_customer_generation(monkeypatch)
    workflow.generate_one(workspace, "SC-002")
    def completion(system, user, **kwargs):
        payload = json.loads(user)
        reply = "Dạ, em ghi nhận yêu cầu của cô để kiểm tra thêm."
        def annotation(text):
            return {"intent": "consult", "objection_type": "none", "handling": None,
                    "sentiment": "neutral", "commitments": [], "evidence": text}
        return json.dumps({"reply": reply,
                           "customer_annotation": annotation(payload["current_customer_message"]),
                           "agent_annotation": annotation(reply)})
    monkeypatch.setattr(corpus, "complete", completion)
    result = corpus.generate_from_scenarios(
        workspace.scenarios, workspace.briefs, output_dir=workspace.output
    )
    assert result["created"] == 1 and result["failed"] == 0
    path = workspace.transcript_path("SC-002_call_1")
    assert path.exists()
    assert not corpus.transcript_acceptance_errors(
        path, workspace.scenarios, workspace.briefs, workspace=workspace
    )
    answer_review_questions(monkeypatch)
    workflow.review(workspace, path.stem, "transcript", "unit-test")
    path = workspace.transcript_path(path.stem)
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
        path, workspace.scenarios, workspace.briefs, workspace=workspace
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
