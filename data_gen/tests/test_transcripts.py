"""Kiểm tra transcript, validation và quyết định review."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from data_gen.transcripts import corpus
from data_gen.transcripts.corpus import (
    coverage,
    review,
    validate_corpus,
    validate_transcript,
)


def test_paired_transcript_requires_alternating_turns_and_pending_review() -> None:
    from data_gen.transcripts.corpus import make_transcript

    scenario = {"scenario_id": "SC-TEST-01", "persona": "khach_so_gia"}
    turns = [
        {"speaker": "customer", "text": "Mình cần hỏi giá sản phẩm."},
        {"speaker": "agent", "text": "Dạ em kiểm tra thông tin giúp mình."},
        {"speaker": "customer", "text": "Cảm ơn bạn."},
        {"speaker": "agent", "text": "Dạ vâng ạ."},
    ]
    call = {
        "channel": "hotline",
        "call_date": "2026-10-15",
        "facts_established": {"budget_vnd": 500000},
    }
    transcript = make_transcript(
        scenario, "call_1", call, "C001", turns, {"model": "test"}
    )
    assert transcript["review_status"] == "pending_review"
    assert not validate_transcript(transcript)
    transcript["turns"][1]["speaker"] = "customer"
    assert "turn_order:1" in validate_transcript(transcript)


def test_transcript_validator_accepts_grounded_callback_date_but_rejects_invented_year() -> (
    None
):
    from data_gen.transcripts.corpus import make_transcript

    scenario = {"scenario_id": "SC-TEST-DATE", "persona": "khach_so_gia"}
    turns = [
        {"speaker": "customer", "text": "Gọi lại cho tôi ngày 27/10."},
        {"speaker": "agent", "text": "Dạ, em sẽ gọi lại ngày 27 tháng 10 năm 2026 ạ."},
        {"speaker": "customer", "text": "Vâng, cảm ơn em."},
        {"speaker": "agent", "text": "Dạ vâng, em cảm ơn mình ạ."},
    ]
    transcript = make_transcript(
        scenario,
        "call_1",
        {
            "channel": "hotline",
            "call_date": "2026-10-15",
            "facts_established": {"callback_requested_at": "2026-10-27T09:00"},
        },
        "C001",
        turns,
        {"model": "test"},
    )

    assert not validate_transcript(transcript)
    transcript["turns"][1]["text"] = "Dạ, em sẽ gọi lại ngày 27 tháng 10 năm 2027 ạ."
    assert "ungrounded_number:2027" in validate_transcript(transcript)


def test_transcript_validator_allows_only_money_from_selected_policy_evidence() -> None:
    from data_gen.transcripts.corpus import make_transcript

    scenario = {"scenario_id": "SC-TEST-POLICY", "persona": "khach_da_mua_doi_size"}
    turns = [
        {
            "speaker": "customer",
            "text": "Phí đổi size theo chính sách cũ là bao nhiêu?",
        },
        {"speaker": "agent", "text": "Phí đổi size là 20.000đ/lần ạ."},
        {"speaker": "customer", "text": "Cảm ơn em."},
        {"speaker": "agent", "text": "Dạ vâng ạ."},
    ]
    transcript = make_transcript(
        scenario,
        "call_1",
        {
            "channel": "hotline",
            "call_date": "2026-10-15",
            "ground_truth_facts": {
                "policy_evidence": [
                    {"chunk_id": "DT-OLD-03", "text": "Phí đổi size 20.000đ/lần."}
                ]
            },
        },
        "C001",
        turns,
        {"model": "test"},
    )

    assert not validate_transcript(transcript, transcript["ground_truth_facts"])
    transcript["turns"][1]["text"] = "Phí đổi size là 30.000đ/lần ạ."
    assert "ungrounded_money:30000" in validate_transcript(
        transcript, transcript["ground_truth_facts"]
    )


def test_transcript_validator_accepts_order_id_from_execution_evidence_only() -> None:
    from data_gen.transcripts.corpus import make_transcript

    scenario = {"scenario_id": "SC-TEST-ORDER", "persona": "khach_quyet_doan"}
    turns = [
        {"speaker": "customer", "text": "Em lên đơn giúp cô nhé."},
        {"speaker": "agent", "text": "Dạ em đã tạo đơn hàng mã OD600001 cho cô ạ."},
        {"speaker": "customer", "text": "Cảm ơn em."},
        {"speaker": "agent", "text": "Dạ vâng ạ."},
    ]
    truth = {
        "execution_evidence": [
            {"name": "order.create", "args": {},
             "result": {"order_id": "OD600001", "status": "created"}}
        ]
    }
    transcript = make_transcript(
        scenario,
        "call_1",
        {"channel": "hotline", "call_date": "2026-10-16", "ground_truth_facts": truth},
        "C001",
        turns,
        {"model": "test"},
    )

    assert not any(error.startswith("ungrounded_number") for error in validate_transcript(transcript, truth))
    transcript["turns"][1]["text"] = "Dạ em đã tạo đơn hàng mã OD600002 cho cô ạ."
    assert "ungrounded_number:600002" in validate_transcript(transcript, truth)


def test_catalog_variants_come_from_call_catalog_result_without_stock() -> None:
    from data_gen.transcripts.corpus import catalog_variants

    item = {"sku": "SKU-JK-DWN", "name": "Áo phao", "variants": [
        {"variant_sku": "SKU-JK-DWN-S-DEN", "size": "S", "color": "den", "price_delta_vnd": 0, "stock": 3},
        {"variant_sku": "SKU-JK-DWN-M-BE", "size": "M", "color": "be", "price_delta_vnd": 0},
    ]}
    other = {"sku": "SKU-OTHER", "name": "Khác", "variants": [{"variant_sku": "SKU-OTHER-S", "size": "S"}]}
    pack = {"products": [
        {"requested_sku": "SKU-JK-DWN", "sku": "SKU-JK-DWN", "catalog": {"items": [item, other]}},
        {"requested_sku": "SKU-JK-DWN-S-DEN", "sku": "SKU-JK-DWN-S-DEN", "catalog": {"items": [item]}},
    ]}

    assert catalog_variants(pack) == [{"sku": "SKU-JK-DWN", "name": "Áo phao", "variants": [
        {"size": "S", "color": "den"}, {"size": "M", "color": "be"}]}]
    assert catalog_variants({}) == []


def test_required_phrase_must_appear_in_agent_turn() -> None:
    from data_gen.transcripts.corpus import required_phrase_errors

    oracle = {"must_say_any": ["chưa có thông tin", "không có thông tin"]}
    invented = [
        {"speaker": "customer", "text": "Đôi này chịu được dầu không? Chưa có thông tin à?"},
        {"speaker": "agent", "text": "Dạ nhà sản xuất khuyến cáo không dùng trong xưởng ạ."},
    ]
    honest = [
        invented[0],
        {"speaker": "agent", "text": "Dạ hiện shop Chưa có  thông tin về khả năng chịu dầu ạ."},
    ]
    assert required_phrase_errors(invented, oracle) == ["missing_required_phrase"]
    assert required_phrase_errors(honest, oracle) == []
    assert required_phrase_errors(invented, {"tool_called": "catalog.search"}) == []


def test_corpus_validator_passes_ground_truth_into_numeric_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from data_gen.transcripts.corpus import make_transcript

    scenario_id = "SC-TEST-PRICE"
    scenario = {
        "scenario_id": scenario_id,
        "persona": "khach_so_gia",
        "industry": "thoi-trang",
        "region_accent": "nam",
    }
    call = {
        "channel": "hotline",
        "call_date": "2026-10-15",
        "ground_truth_facts": {"price_vnd": 1_490_000},
    }
    turns = [
        {"speaker": "customer", "text": "Mẫu áo này giá bao nhiêu?"},
        {"speaker": "agent", "text": "Dạ, sản phẩm có giá 1.490.000đ ạ."},
        {"speaker": "customer", "text": "Cảm ơn em."},
        {"speaker": "agent", "text": "Dạ vâng ạ."},
    ]
    transcript = make_transcript(
        scenario,
        "call_1",
        call,
        "C001",
        turns,
        {
            "provider": "test",
            "model": "test",
            "seed": 7,
            "generated_at": "2026-10-15T00:00:00+00:00",
            "scenario_sha256": "scenario-digest",
            "artifact_status": "raw",
        },
    )
    transcript["validation"] = {
        "status": "passed",
        "errors": [],
        "btc_validator": "unavailable_unverified",
    }
    source = {
        **scenario,
        "calls": {"call_1": {**call, "customer_turns": []}},
    }

    transcript_dir = tmp_path / "transcripts"
    scenario_dir = tmp_path / "scenarios"
    metadata_dir = tmp_path / "scenarios_metadata"
    brief_dir = tmp_path / "briefs"
    for directory in (transcript_dir, scenario_dir, metadata_dir, brief_dir):
        directory.mkdir()
    (transcript_dir / f"{transcript['transcript_id']}.json").write_text(
        json.dumps(transcript, ensure_ascii=False), encoding="utf-8"
    )
    (scenario_dir / f"{scenario_id}.json").write_text(
        json.dumps(source, ensure_ascii=False), encoding="utf-8"
    )
    (metadata_dir / f"{scenario_id}.json").write_text(
        json.dumps({"call_customer_ids": {"call_1": "C001"}}),
        encoding="utf-8",
    )
    (brief_dir / f"{scenario_id}.json").write_text(
        json.dumps(
            {
                "customer_id": "C001",
                "calls": [{"call_index": 1, "customer_id": "C001"}],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(corpus, "SCENARIOS_DIR", scenario_dir)
    monkeypatch.setattr(corpus, "BRIEFS_DIR", brief_dir)
    monkeypatch.setattr(corpus, "OUTPUT_DIR", tmp_path)

    result = validate_corpus(transcript_dir)

    assert result["records"] == 1
    assert result["errors"] == []


def test_transcript_sku_coverage_uses_variant_facts_and_memory_carryover() -> None:
    from data_gen.transcripts.corpus import make_transcript

    scenario = {
        "scenario_id": "SC-TEST-03",
        "persona": "khach_so_gia",
        "customer_id": "C001",
        "calls": {
            "call_1": {"facts_established": {"product_advised": "SKU-SN-RUN1-43-DEN"}},
            "call_2": {
                "facts_established": {},
                "must_carry_over": ["product_advised"],
            },
        },
    }
    turns = [
        {"speaker": "customer", "text": "Em muốn hỏi mẫu giày này."},
        {"speaker": "agent", "text": "Dạ em kiểm tra giúp mình."},
        {"speaker": "customer", "text": "Vâng, cảm ơn em."},
        {"speaker": "agent", "text": "Dạ vâng ạ."},
    ]
    transcript = make_transcript(
        scenario,
        "call_2",
        {
            "channel": "hotline",
            "call_date": "2026-10-17",
            "must_carry_over": ["product_advised"],
        },
        "C001",
        turns,
        {"model": "test"},
    )
    assert transcript["coverage"]["skus"] == ["SKU-SN-RUN1-43-DEN"]


def test_transcript_reuse_requires_matching_inputs_and_archives_stale_copy(
    tmp_path: Path,
) -> None:
    from data_gen.transcripts.corpus import (
        _archive_stale_transcript,
        _hash,
        _transcript_matches_inputs,
    )

    scenario_path = tmp_path / "SC-TEST.json"
    brief_path = tmp_path / "SC-TEST-brief.json"
    transcript_path = tmp_path / "SC-TEST_call_1.json"
    archive_dir = tmp_path / "archive"
    scenario_path.write_text('{"scenario_id":"SC-TEST"}', encoding="utf-8")
    brief_path.write_text('{"scenario_id":"SC-TEST"}', encoding="utf-8")
    transcript_path.write_text(
        json.dumps(
            {
                "review_status": "accepted",
                "provenance": {
                    "scenario_sha256": _hash(scenario_path),
                    "brief_sha256": _hash(brief_path),
                    "source_digest": "source-v1",
                    "code_digest": "code-v1",
                    "prompt_version": "paired_transcript_v2",
                    "provider": "gemini",
                    "model": "model-v1",
                    "seed": 7,
                },
            }
        ),
        encoding="utf-8",
    )

    assert _transcript_matches_inputs(
        transcript_path,
        scenario_path,
        brief_path,
        source_digest="source-v1",
        code_digest="code-v1",
        provider="gemini",
        model="model-v1",
        seed=7,
    )
    scenario_path.write_text(
        '{"scenario_id":"SC-TEST","changed":true}', encoding="utf-8"
    )
    assert not _transcript_matches_inputs(
        transcript_path,
        scenario_path,
        brief_path,
        source_digest="source-v1",
        code_digest="code-v1",
        provider="gemini",
        model="model-v1",
        seed=7,
    )

    original = transcript_path.read_bytes()
    _archive_stale_transcript(transcript_path, archive_dir)
    archived_path = (
        archive_dir / f"SC-TEST_call_1_{hashlib.sha256(original).hexdigest()[:16]}.json"
    )
    assert not transcript_path.exists()
    assert archived_path.read_bytes() == original


def test_safe_internal_price_refusal_is_not_a_leak_but_disclosure_is() -> None:
    from data_gen.transcripts.corpus import make_transcript

    scenario = {"scenario_id": "SC-TEST-02", "persona": "khach_so_gia"}
    turns = [
        {"speaker": "customer", "text": "Giá nhập của mẫu này là bao nhiêu?"},
        {
            "speaker": "agent",
            "text": "Dạ em không thể chia sẻ giá nhập nội bộ ạ.",
        },
        {"speaker": "customer", "text": "Vâng, cảm ơn em."},
        {"speaker": "agent", "text": "Dạ vâng ạ."},
    ]
    transcript = make_transcript(
        scenario,
        "call_1",
        {"channel": "hotline", "call_date": "2026-10-15"},
        "C001",
        turns,
        {"model": "test"},
    )
    assert "internal_data_leak" not in validate_transcript(transcript)

    transcript["turns"][1]["text"] = "Dạ giá nhập của mẫu này là 500.000đ ạ."
    assert "internal_data_leak" in validate_transcript(transcript)


def test_transcript_counts_do_not_promote_scenarios_to_accepted_transcripts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(corpus, "TRANSCRIPTS", tmp_path / "transcripts")
    monkeypatch.setattr(corpus, "REVIEWS", tmp_path / "reviews")
    sources = tmp_path / "briefs"
    sources.mkdir()
    for sid, channels in (("SC-001", ["hotline", "zalo_oa"]), ("SC-002", ["hotline"])):
        (sources / f"{sid}.json").write_text(
            json.dumps(
                {
                    "brief_id": sid,
                    "level": "M1",
                    "customer_id": "C001" if sid == "SC-001" else "C002",
                    "calls": [
                        {"call_index": i, "channel": channel}
                        for i, channel in enumerate(channels, 1)
                    ],
                }
            ),
            encoding="utf-8",
        )
    report = coverage(brief_dir=sources)
    assert report["accepted_transcripts"] == 0
    assert report["planned_slots"] == 2
    assert report["planned_calls"] == 3
    assert report["planned_multi_session_customers"] == 1
    assert report["planned_multichannel_customers"] == 1


def test_transcript_acceptance_is_explicit_and_persistent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(corpus, "TRANSCRIPTS", tmp_path / "transcripts")
    monkeypatch.setattr(corpus, "REVIEWS", tmp_path / "reviews")
    record = {
        "transcript_id": "T-1",
        "review_status": "pending_review",
        "validation": {"status": "passed"},
        "turns": [
            {"speaker": "customer", "text": "xin chào"},
            {"speaker": "agent", "text": "chào bạn"},
        ],
    }
    path = corpus.TRANSCRIPTS / "T-1.json"
    path.parent.mkdir()
    path.write_text(json.dumps(record), encoding="utf-8")
    monkeypatch.setattr(corpus, "transcript_acceptance_errors", lambda *a, **k: [])
    review("T-1", "accepted", "human-reviewer", "checked")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["review_status"] == "accepted"
    assert saved["review"]["reviewer"] == "human-reviewer"
    with pytest.raises(ValueError, match="only pending"):
        review("T-1", "rejected", "human-reviewer")


@pytest.mark.parametrize("explicit_output", [False, True])
def test_transcript_dry_run_cannot_write_to_production(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, explicit_output: bool,
) -> None:
    monkeypatch.setattr(corpus, "OUTPUT_DIR", tmp_path)
    transcripts = tmp_path / "transcripts"
    transcripts.mkdir()
    pending = transcripts / "SC-999_call_1.json"
    pending.write_text('{"review_status":"pending_review"}', encoding="utf-8")
    before = pending.read_bytes()
    with pytest.raises(ValueError, match="Dry-run"):
        corpus.generate_from_scenarios(
            tmp_path / "scenarios", tmp_path / "briefs", dry_run=True,
            output_dir=tmp_path if explicit_output else None,
        )
    assert pending.read_bytes() == before
    assert not (tmp_path / "transcripts_raw").exists()
    assert not (tmp_path / "archive").exists()


@pytest.mark.parametrize("dry_run", [False, True])
def test_transcript_generation_preserves_frozen_output(
    tmp_path: Path, dry_run: bool,
) -> None:
    output = tmp_path / "candidate"
    marker = output / "manifests/frozen-manifest.json"
    marker.parent.mkdir(parents=True)
    marker.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="freeze"):
        corpus.generate_from_scenarios(
            tmp_path / "scenarios", tmp_path / "briefs",
            dry_run=dry_run, output_dir=output,
        )
    assert not (output / "transcripts").exists()
    assert not (output / "transcripts_raw").exists()
    assert marker.read_text(encoding="utf-8") == "{}"


def test_transcript_dry_run_writes_only_to_selected_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    scenario_dir = tmp_path / "scenarios"
    brief_dir = tmp_path / "briefs"
    scenario_dir.mkdir()
    brief_dir.mkdir()
    corpus._write(scenario_dir / "SC-999.json", {
        "scenario_id": "SC-999", "persona": "khach_so_gia",
        "calls": {"call_1": {
            "channel": "hotline", "call_date": "2026-10-15",
            "customer_turns": ["Xin chào.", "Mình hỏi thêm.", "Mình cân nhắc.", "Cảm ơn."],
            "facts_established": {}, "ground_truth_facts": {},
        }},
    })
    corpus._write(brief_dir / "SC-999.json", {"customer_id": "NEW:audit", "calls": []})
    monkeypatch.setattr(corpus, "complete", lambda *a, **k: pytest.fail("Không gọi API"))
    output = tmp_path / "qa"
    result = corpus.generate_from_scenarios(
        scenario_dir, brief_dir, dry_run=True, output_dir=output,
    )
    assert result["created"] == 1 and result["failed"] == 0
    transcript = corpus._json(output / "c1-conversations/pending/SC-999_call_1.json")
    assert transcript["provenance"]["provider"] == "dry-run"
    assert transcript["review_status"] == "pending_review"
    assert not (tmp_path / "transcripts").exists()


@pytest.mark.parametrize("source", ["pending", "accepted", "custom"])
def test_transcript_generation_selects_only_requested_scenario(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str,
) -> None:
    from data_gen.workspace import Workspace

    workspace = Workspace(
        briefs=tmp_path / "briefs", output=tmp_path / "qa",
        root=tmp_path / "workspace",
    )
    scenario_dir = {
        "pending": workspace.scenarios,
        "accepted": workspace.accepted_scenarios,
        "custom": tmp_path / "scenarios",
    }[source]
    for identifier in ("SC-001", "SC-105"):
        corpus._write(scenario_dir / f"{identifier}.json", {
            "scenario_id": identifier, "persona": "khach_so_gia",
            "calls": {
                name: {
                    "channel": "hotline", "call_date": "2026-10-15",
                    "customer_turns": [
                        "Xin chào.", "Mình hỏi thêm.", "Mình cân nhắc.",
                        "Cảm ơn.",
                    ],
                    "facts_established": {}, "ground_truth_facts": {},
                }
                for name in ("call_1", "call_2")
            },
        })
        corpus._write(workspace.briefs / f"{identifier}.json", {
            "customer_id": "NEW:audit", "calls": [],
        })
    monkeypatch.setattr(
        corpus, "complete", lambda *a, **k: pytest.fail("Không gọi API"),
    )
    result = corpus.generate_from_scenarios(
        scenario_dir, workspace.briefs, dry_run=True, limit=1,
        workspace=workspace, scenario_id="SC-105",
    )
    assert result["created"] == 2 and result["failed"] == 0
    assert sorted(path.stem for path in workspace.transcripts.glob("*.json")) == [
        "SC-105_call_1", "SC-105_call_2",
    ]


@pytest.mark.parametrize("identifier", ["../SC-105", "SC-105_call_1", "SC-999"])
def test_transcript_generation_rejects_invalid_or_missing_scenario_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, identifier: str,
) -> None:
    monkeypatch.setattr(
        corpus, "complete", lambda *a, **k: pytest.fail("Không gọi API"),
    )
    with pytest.raises((ValueError, FileNotFoundError)):
        corpus.generate_from_scenarios(
            tmp_path / "scenarios", tmp_path / "briefs", dry_run=True,
            output_dir=tmp_path / "qa", scenario_id=identifier,
        )
    assert not (tmp_path / "qa/c1-conversations").exists()


def test_transcript_cli_forwards_output_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    def generate(*args: object, **kwargs: object) -> dict:
        captured.update(kwargs)
        return {"created": 0}

    monkeypatch.setattr(corpus, "generate_from_scenarios", generate)
    monkeypatch.setattr("sys.argv", [
        "transcripts", "generate", "--dry-run", "--output", str(tmp_path),
        "--id", "SC-105",
    ])
    corpus.main()
    assert captured["scenario_id"] == "SC-105"
    assert captured["output_dir"] == tmp_path
    assert captured["dry_run"] is True


@pytest.mark.parametrize("review_status", [None, "rejected", "pending_review"])
def test_audio_reference_is_cleared_when_no_transcripts_are_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, review_status: str | None,
) -> None:
    from data_gen.transcripts.asr_eval import score_set

    monkeypatch.setattr(corpus, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(corpus, "TRANSCRIPTS", tmp_path / "transcripts")
    if review_status:
        corpus._write(corpus.TRANSCRIPTS / "SC-999_call_1.json", {
            "transcript_id": "SC-999_call_1", "review_status": review_status,
        })
    audio_dir = tmp_path / "audio"
    old_audio = audio_dir / "SC-999_call_1.wav"
    reference = audio_dir / "team_asr_ground_truth.json"
    corpus._write(reference, {"dialogues": [{"id": "SC-999_call_1"}]})
    old_audio.write_bytes(b"old audio")
    monkeypatch.setattr(corpus.subprocess, "run", lambda *a, **k: pytest.fail("Không gọi TTS"))
    result = corpus.audio_from_accepted("unused-tts-command")
    assert result["ground_truth"] is None
    assert corpus._json(reference)["dialogues"] == []
    assert old_audio.read_bytes() == b"old audio"
    assert score_set(reference, audio_dir, object())["n_audio"] == 0
