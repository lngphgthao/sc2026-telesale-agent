"""Điều phối M1 theo hướng nhập dữ liệu cũ, kiểm tra trước, sinh bù có chọn lọc."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DATA_GEN_DIR = Path(__file__).resolve().parent
LEGACY_ROOT = ROOT / "generated" / "scenario-dataset"


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _index_artifacts(
    roots: list[Path], folder: str, pattern: str = "*.json"
) -> tuple[dict[str, Path], list[dict[str, str]]]:
    """Lập chỉ mục theo tên file; giữ bản ở data_gen làm ưu tiên khi trùng ID."""
    indexed: dict[str, Path] = {}
    conflicts: list[dict[str, str]] = []
    for root in roots:
        for path in sorted((root / folder).glob(pattern)):
            key = path.stem
            previous = indexed.get(key)
            if previous is None:
                indexed[key] = path
                continue
            if _sha256(previous) != _sha256(path):
                conflicts.append(
                    {
                        "artifact": folder,
                        "id": key,
                        "preferred_path": str(previous),
                        "conflicting_path": str(path),
                    }
                )
    return indexed, conflicts


def _load_index(index: dict[str, Path]) -> dict[str, dict[str, Any]]:
    return {
        key: value
        for key, path in index.items()
        if (value := _read_json(path)) is not None
    }


def _call_index(call_id: str) -> tuple[str, str] | None:
    match = re.fullmatch(r"(SC-[A-Za-z0-9-]+)_call_(\d+)", call_id)
    if not match:
        return None
    return match.group(1), f"call_{match.group(2)}"


def _sku_from_spec(spec: dict[str, Any]) -> set[str]:
    return {
        sku
        for product in spec.get("products", [])
        if isinstance(product, dict)
        for sku in [product.get("variant_id") or product.get("sku")]
        if isinstance(sku, str) and sku
    }


def _has_explicit_quantity_conflict(turns: list[Any], expected_qty: Any) -> bool:
    """Phát hiện mâu thuẫn rõ giữa số lượng khách yêu cầu và success_if."""
    if not isinstance(expected_qty, int) or expected_qty < 1:
        return False
    vietnamese_numbers = {
        1: "(?:1|một|mot)",
        2: "(?:2|hai)",
        3: "(?:3|ba)",
        4: "(?:4|bốn|bon)",
        5: "(?:5|năm|nam)",
        6: "(?:6|sáu|sau)",
        7: "(?:7|bảy|bay)",
        8: "(?:8|tám|tam)",
        9: "(?:9|chín|chin)",
        10: "(?:10|mười|muoi)",
    }
    requested_pattern = re.compile(
        r"(?:số lượng|chốt số lượng|lấy|đặt|chốt)\s*(?:là)?\s*(?:"
        + "|".join(
            pattern
            for quantity, pattern in vietnamese_numbers.items()
            if quantity != expected_qty
        )
        + r")\s*(?:đôi|cái|chiếc|sản phẩm|món|áo|quần|đơn vị)\b",
        re.IGNORECASE,
    )
    return any(isinstance(turn, str) and requested_pattern.search(turn) for turn in turns)


def _recheck_transcript(
    transcript: dict[str, Any], allowed_facts: dict[str, Any], schema_path: Path
) -> list[str]:
    """Kiểm tra local tối thiểu, không import module có side effect tạo thư mục."""
    errors: list[str] = []
    schema = _read_json(schema_path) or {}
    required = set(schema.get("required", []))
    errors.extend(f"schema_missing_field:{key}" for key in sorted(required - set(transcript)))
    allowed_fields = set(schema.get("properties", {}))
    errors.extend(f"schema_extra_field:{key}" for key in sorted(set(transcript) - allowed_fields))

    turns = transcript.get("turns")
    if not isinstance(turns, list) or len(turns) < 4 or len(turns) % 2:
        return errors + ["invalid_turn_count_or_pairing"]
    agent_turns: list[str] = []
    for index, turn in enumerate(turns):
        expected = "customer" if index % 2 == 0 else "agent"
        if (
            not isinstance(turn, dict)
            or turn.get("speaker") != expected
            or not isinstance(turn.get("text"), str)
            or not turn["text"].strip()
        ):
            errors.append(f"invalid_turn:{index}")
        elif expected == "agent":
            agent_turns.append(turn["text"])

    transcript_text = json.dumps(turns, ensure_ascii=False)
    if re.search(r"\b\d{9,16}\b", transcript_text):
        errors.append("possible_pii")
    normalized_agent = "".join(
        char
        for char in unicodedata.normalize("NFKD", " ".join(agent_turns))
        if not unicodedata.combining(char)
    ).lower()
    if re.search(r"(?:\bNB-[A-Z0-9-]+|\bNQ-[A-Z0-9-]+|_internal_price_floor_vnd)", normalized_agent, re.I):
        errors.append("internal_data_leak")

    allowed_numbers: set[str] = set()

    def collect_numbers(value: Any) -> None:
        if isinstance(value, dict):
            for child in value.values():
                collect_numbers(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                collect_numbers(child)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            allowed_numbers.add(re.sub(r"\D", "", str(value)))
        elif isinstance(value, str):
            allowed_numbers.update(
                re.sub(r"\D", "", match.group(0))
                for match in re.finditer(
                    r"(?<!\d)(?:\d{1,3}(?:[.,]\d{3})+|\d{4,})(?!\d)",
                    value,
                )
            )

    for key, value in allowed_facts.items():
        if key == "policy_evidence" or key == "deterministic_totals_vnd" or any(
            label in key.lower()
            for label in ("price", "qty", "stock", "days", "months", "warranty")
        ):
            collect_numbers(value)
    for key in ("persistent_customer_facts", "time_sensitive_facts"):
        collect_numbers(transcript.get(key, {}))

    for match in re.finditer(
        r"(?<!\d)(?:\d{1,3}(?:[.,]\d{3})+|\d{4,})(?!\d)",
        " ".join(agent_turns),
    ):
        number = re.sub(r"\D", "", match.group(0))
        if number and number not in allowed_numbers:
            errors.append(f"ungrounded_number:{match.group(0)}")
    return sorted(set(errors))


def _coverage_from_transcripts(
    transcripts: list[dict[str, Any]], briefs: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    sessions: dict[str, set[str]] = defaultdict(set)
    channels: dict[str, set[str]] = defaultdict(set)
    personas: set[str] = set()
    industries: set[str] = set()
    regions: set[str] = set()
    skus: set[str] = set()
    for transcript in transcripts:
        customer_id = transcript.get("customer_id")
        if customer_id:
            sessions[customer_id].add(transcript.get("session_id", ""))
            channels[customer_id].add(transcript.get("channel", ""))
        coverage = transcript.get("coverage", {})
        if coverage.get("persona"):
            personas.add(coverage["persona"])
        if coverage.get("industry"):
            industries.add(coverage["industry"])
        if coverage.get("region"):
            regions.add(coverage["region"])

        source = _call_index(transcript.get("call_id", ""))
        if source is None:
            continue
        scenario_id, call_name = source
        brief = briefs.get(scenario_id, {})
        call_spec = next(
            (
                item
                for item in brief.get("calls", [])
                if f"call_{item.get('call_index')}" == call_name
            ),
            {},
        )
        # Coverage tính từ brief nguồn để không phụ thuộc field SKU bị thiếu ở transcript cũ.
        skus.update(_sku_from_spec(call_spec))

    required_personas = {
        "khach_do_du_hoi_nguoi_nha",
        "khach_so_gia",
        "khach_da_mua_doi_size",
    }
    return {
        "transcript_count": len(transcripts),
        "multi_session_customers": sum(len(value - {""}) >= 2 for value in sessions.values()),
        "multichannel_customers": sum(
            "hotline" in value and bool(value & {"chat_fanpage", "zalo_oa"})
            for value in channels.values()
        ),
        "personas": sorted(personas),
        "required_personas_missing": sorted(required_personas - personas),
        "industries": sorted(industries),
        "regions": sorted(regions),
        "sku_count": len(skus),
        "skus": sorted(skus),
    }


def audit_workspace(
    data_root: Path = DATA_GEN_DIR,
    legacy_root: Path = LEGACY_ROOT,
) -> dict[str, Any]:
    """Đọc artifacts hiện có, lập registry theo tham chiếu và chỉ ra phần cần xử lý."""
    roots = [data_root]
    if legacy_root != data_root and legacy_root.exists():
        roots.append(legacy_root)

    indexes: dict[str, dict[str, Path]] = {}
    conflicts: list[dict[str, str]] = []
    for folder in (
        "briefs",
        "scenarios",
        "scenarios_metadata",
        "fact_packs",
        "raw",
        "transcripts",
        "transcripts_raw",
    ):
        indexes[folder], found = _index_artifacts(
            roots,
            folder,
            "SC-*.json" if folder not in {"fact_packs", "raw", "transcripts_raw"} else "*.json",
        )
        conflicts.extend(found)

    loaded = {name: _load_index(index) for name, index in indexes.items()}
    briefs = loaded["briefs"]
    scenarios = loaded["scenarios"]
    transcripts = loaded["transcripts"]
    transcript_paths = indexes["transcripts"]
    issues: list[dict[str, str]] = []
    for artifact, index in indexes.items():
        for artifact_id, path in index.items():
            if _read_json(path) is None:
                issues.append(
                    {
                        "severity": "error",
                        "code": "invalid_json",
                        "artifact": artifact,
                        "id": artifact_id,
                    }
                )
    issues.extend(
        {"severity": "error", "code": "duplicate_artifact_conflict", **item}
        for item in conflicts
    )
    registry: list[dict[str, Any]] = []
    expected_transcript_ids: set[str] = set()
    accepted: list[dict[str, Any]] = []
    review_candidates: list[dict[str, Any]] = []
    review_eligible: Counter[str] = Counter()
    pending = 0
    rejected = 0
    validation_failed = 0
    stale = 0
    bad_turn_count = 0

    for scenario_id in sorted(set(briefs) | set(scenarios)):
        brief = briefs.get(scenario_id)
        scenario = scenarios.get(scenario_id)
        if brief is None:
            issues.append({"severity": "error", "code": "brief_missing", "id": scenario_id})
        if scenario is None:
            issues.append({"severity": "error", "code": "scenario_missing", "id": scenario_id})
        if brief is None or scenario is None:
            continue
        if brief.get("brief_id") != scenario_id or scenario.get("scenario_id") != scenario_id:
            issues.append({"severity": "error", "code": "scenario_id_mismatch", "id": scenario_id})

        brief_calls = {
            f"call_{call.get('call_index')}": call
            for call in brief.get("calls", [])
            if isinstance(call, dict)
        }
        scenario_calls = scenario.get("calls", {})
        if set(brief_calls) != set(scenario_calls):
            issues.append({"severity": "error", "code": "call_set_mismatch", "id": scenario_id})

        calls: list[dict[str, Any]] = []
        for call_name, spec in sorted(brief_calls.items()):
            call = scenario_calls.get(call_name, {})
            transcript_id = f"{scenario_id}_{call_name}"
            expected_transcript_ids.add(transcript_id)
            call_index = spec.get("call_index")
            fact_key = f"{scenario_id}_c{call_index}"
            fact_path = next(
                (root / "fact_packs" / f"{fact_key}.json" for root in roots if (root / "fact_packs" / f"{fact_key}.json").exists()),
                None,
            )
            raw_path = next(
                (root / "raw" / f"{fact_key}.json" for root in roots if (root / "raw" / f"{fact_key}.json").exists()),
                None,
            )
            transcript = transcripts.get(transcript_id)
            transcript_path = transcript_paths.get(transcript_id)
            call_issues: list[str] = []

            if not fact_path:
                call_issues.append("fact_pack_missing")
            if not raw_path:
                call_issues.append("customer_turns_raw_missing")
            if call.get("channel") != spec.get("channel", brief.get("channel")):
                call_issues.append("channel_mismatch")
            if call.get("channel_identity") != spec.get("channel_identity"):
                call_issues.append("channel_identity_mismatch")
            if call.get("expected_outcome") != spec.get("expected_outcome"):
                call_issues.append("outcome_mismatch")
            if call.get("success_if") != spec.get("success_if"):
                call_issues.append("success_if_mismatch")
            turns = call.get("customer_turns", [])
            if not isinstance(turns, list) or not 4 <= len(turns) <= 8:
                bad_turn_count += 1
                call_issues.append("customer_turn_count_out_of_range")
            success_args = call.get("success_if", {}).get("args_match", {})
            if _has_explicit_quantity_conflict(turns, success_args.get("qty")):
                call_issues.append("requested_quantity_conflicts_with_success_if")

            record = {
                "call_id": transcript_id,
                "call_issues": call_issues,
                "fact_pack": str(fact_path) if fact_path else None,
                "raw_turns": str(raw_path) if raw_path else None,
                "transcript": str(transcript_path) if transcript_path else None,
                "transcript_sha256": _sha256(transcript_path) if transcript_path else None,
            }
            calls.append(record)
            for code in call_issues:
                issues.append(
                    {"severity": "error", "code": code, "id": scenario_id, "call_id": transcript_id}
                )

            if transcript is None:
                continue
            if transcript.get("transcript_id") != transcript_id:
                issues.append(
                    {"severity": "error", "code": "transcript_id_mismatch", "id": transcript_id}
                )
            if transcript.get("channel") != call.get("channel"):
                issues.append(
                    {"severity": "error", "code": "transcript_channel_mismatch", "id": transcript_id}
                )
            if transcript.get("ground_truth_facts") != call.get("ground_truth_facts"):
                issues.append(
                    {"severity": "error", "code": "transcript_ground_truth_mismatch", "id": transcript_id}
                )
            customer_turns = [
                turn.get("text")
                for turn in transcript.get("turns", [])
                if isinstance(turn, dict) and turn.get("speaker") == "customer"
            ]
            if customer_turns != turns:
                issues.append(
                    {"severity": "error", "code": "transcript_customer_turns_mismatch", "id": transcript_id}
                )
            status = transcript.get("review_status")
            if status == "pending_review":
                pending += 1
            elif status == "rejected":
                rejected += 1
            if transcript.get("validation", {}).get("status") == "failed":
                validation_failed += 1
                issues.append(
                    {"severity": "warning", "code": "legacy_validation_failed", "id": transcript_id}
                )

            # Chạy lại kiểm định cục bộ có tính đến policy evidence và tổng giỏ xác định.
            # Kết quả này chỉ phân loại để người review xem lại, không tự đổi trạng thái duyệt.
            allowed_facts = dict(call.get("ground_truth_facts", {}))
            deterministic_total = 0
            has_all_prices = True
            for index, product in enumerate(spec.get("products", []), start=1):
                price = allowed_facts.get(f"product_{index}_price_vnd")
                if price is None and index == 1:
                    price = allowed_facts.get("price_vnd")
                quantity = product.get("qty", 1)
                if not isinstance(price, int) or not isinstance(quantity, int):
                    has_all_prices = False
                    break
                deterministic_total += price * quantity
            allowed_facts["deterministic_totals_vnd"] = (
                [deterministic_total] if has_all_prices and spec.get("products") else []
            )
            recheck_errors = _recheck_transcript(
                transcript,
                allowed_facts,
                data_root / "schemas" / "transcript.schema.json",
            )
            record["recheck_errors"] = recheck_errors
            if transcript.get("validation", {}).get("status") == "failed" and not recheck_errors:
                issues.append(
                    {
                        "severity": "warning",
                        "code": "legacy_rejection_needs_human_recheck",
                        "id": transcript_id,
                    }
                )
            elif recheck_errors:
                issues.append(
                    {
                        "severity": "error",
                        "code": "transcript_recheck_failed",
                        "id": transcript_id,
                        "details": ";".join(sorted(set(recheck_errors))),
                    }
                )

            source_hash = transcript.get("provenance", {}).get("scenario_sha256")
            scenario_path = indexes["scenarios"].get(scenario_id)
            is_stale = False
            if source_hash and scenario_path and source_hash != _sha256(scenario_path):
                stale += 1
                is_stale = True
                issues.append({"severity": "error", "code": "stale_scenario_digest", "id": transcript_id})

            if (
                status == "accepted"
                and transcript.get("validation", {}).get("status") == "passed"
                and not recheck_errors
                and not is_stale
            ):
                accepted.append(transcript)
            elif (
                status in {"pending_review", "rejected"}
                and not call_issues
                and not recheck_errors
                and not is_stale
                and transcript.get("transcript_id") == transcript_id
                and transcript.get("channel") == call.get("channel")
                and transcript.get("ground_truth_facts") == call.get("ground_truth_facts")
                and customer_turns == turns
            ):
                review_eligible[status] += 1
                review_candidates.append(transcript)

        registry.append(
            {
                "scenario_id": scenario_id,
                "brief": str(indexes["briefs"].get(scenario_id)),
                "scenario": str(indexes["scenarios"].get(scenario_id)),
                "brief_sha256": _sha256(indexes["briefs"][scenario_id]),
                "scenario_sha256": _sha256(indexes["scenarios"][scenario_id]),
                "calls": calls,
            }
        )

    missing_transcripts = sorted(expected_transcript_ids - set(transcripts))
    for transcript_id in missing_transcripts:
        issues.append({"severity": "warning", "code": "transcript_missing", "id": transcript_id})

    extra_transcripts = sorted(set(transcripts) - expected_transcript_ids)
    for transcript_id in extra_transcripts:
        issues.append({"severity": "warning", "code": "orphan_transcript", "id": transcript_id})

    accepted_coverage = _coverage_from_transcripts(accepted, briefs)
    review_candidate_coverage = _coverage_from_transcripts(review_candidates, briefs)
    m1 = _read_json(data_root / "dataset_config.json") or {}
    target = m1.get("milestones", {}).get("M1", {})
    metrics = {
        "scenario_count": len(scenarios),
        "scenario_call_count": len(expected_transcript_ids),
        "transcript_files": len(transcripts),
        "accepted_transcripts": len(accepted),
        "review_eligible_transcripts": sum(review_eligible.values()),
        "review_eligible_pending": review_eligible["pending_review"],
        "review_eligible_rejected": review_eligible["rejected"],
        "review_candidate_coverage": review_candidate_coverage,
        "pending_review": pending,
        "rejected": rejected,
        "legacy_validation_failed": validation_failed,
        "stale_transcripts": stale,
        "missing_transcripts": len(missing_transcripts),
        "customer_calls_outside_4_to_8_turns": bad_turn_count,
        "accepted_transcripts": len(accepted),
        **accepted_coverage,
    }

    text_checks = {
        "transcripts": metrics["accepted_transcripts"] >= target.get("transcripts_min", 120),
        "multi_session_customers": metrics["multi_session_customers"] >= target.get("multi_session_customers_min", 30),
        "multichannel_customers": metrics["multichannel_customers"] >= target.get("multichannel_customers_min", 10),
        "required_personas": not metrics["required_personas_missing"],
        "industries": len(metrics["industries"]) >= target.get("industry_count", 1),
        "regions": len(metrics["regions"]) >= target.get("region_count", 2),
        "catalog_skus": metrics["sku_count"] >= target.get("catalog_sku_min", 30),
    }
    accepted_ids = {item.get("transcript_id") for item in accepted}
    audio_items: set[str] = set()
    audio_seconds = 0.0
    for root in roots:
        audio_dir = root / "audio"
        for meta_path in audio_dir.glob("*.json") if audio_dir.exists() else []:
            if meta_path.name == "team_asr_ground_truth.json":
                continue
            metadata = _read_json(meta_path) or {}
            transcript_id = metadata.get("transcript_id")
            wav_path = meta_path.with_suffix(".wav")
            if (
                transcript_id in accepted_ids
                and metadata.get("status") == "verified"
                and wav_path.is_file()
                and _sha256(wav_path) == metadata.get("audio_sha256")
            ):
                audio_items.add(transcript_id)
                audio_seconds += float(metadata.get("duration_seconds", 0))

    audio_target = target.get("audio", {})
    asr_target = audio_target.get("group_generated_asr_evaluation_files_min", 20)
    audio_checks = {
        "audio_conversations": len(audio_items) >= audio_target.get("transcripts_min", 40),
        "audio_duration": audio_seconds >= audio_target.get("hours_min", 1.0) * 3600,
        "team_asr_audio_files": len(audio_items) >= asr_target,
    }
    metrics["release_checks"] = {**text_checks, **audio_checks}
    metrics["m1_text_ready"] = all(text_checks.values()) and not missing_transcripts and stale == 0
    metrics["verified_audio_conversations"] = len(audio_items)
    metrics["verified_audio_hours"] = round(audio_seconds / 3600, 4)
    metrics["team_asr_audio_min"] = asr_target

    asr_report = next(
        (
            root / "reports" / "asr_metrics.json"
            for root in roots
            if (root / "reports" / "asr_metrics.json").is_file()
        ),
        None,
    )
    metrics["asr_report"] = str(asr_report) if asr_report else None
    asr_result = _read_json(asr_report) if asr_report else None
    asr_btc = asr_result.get("btc", {}) if asr_result else {}
    asr_team = asr_result.get("team", {}) if asr_result else {}
    asr_checks = {
        "local_runtime": bool(asr_result and asr_result.get("runtime") == "faster-whisper local"),
        "btc_audio_scored": int(asr_btc.get("n_audio", 0) or 0) > 0,
        "team_asr_minimum": int(asr_team.get("n_audio", 0) or 0) >= asr_target,
        "wer_cer_entity_metrics": bool(
            asr_btc
            and all(key in asr_btc for key in ("mean_wer", "mean_cer", "mean_entity_accuracy"))
        ),
    }
    metrics["asr_checks"] = asr_checks
    metrics["m1_dataset_ready"] = (
        metrics["m1_text_ready"]
        and all(audio_checks.values())
        and all(asr_checks.values())
    )

    matrix_path = data_root / "reports" / "coverage_matrix.csv"
    call_matrix_path = data_root / "reports" / "coverage_calls.csv"
    plan = {"matrix_slots": 0, "matrix_calls": 0, "source_gap_slots": 0}
    matrix_rows: list[dict[str, str]] = []
    if matrix_path.exists():
        with matrix_path.open(encoding="utf-8-sig", newline="") as stream:
            matrix_rows = list(csv.DictReader(stream))
        m1_rows = [row for row in matrix_rows if row.get("level") == "M1"]
        plan["matrix_slots"] = len(m1_rows)
        plan["source_gap_slots"] = sum(row.get("status") == "source_gap" for row in m1_rows)
        tagged_cases = {row.get("hard_case_tag", "") for row in m1_rows}
        if "multi_product_cod_budget" not in tagged_cases:
            issues.append(
                {"severity": "error", "code": "multi_product_cod_case_missing"}
            )
        for row in m1_rows:
            if row.get("hard_case_tag") == "source_gap_product_exchange":
                issues.append(
                    {
                        "severity": "warning",
                        "code": "exchange_case_source_gap",
                        "id": row.get("slot_id", ""),
                    }
                )
    if call_matrix_path.exists():
        with call_matrix_path.open(encoding="utf-8-sig", newline="") as stream:
            call_rows = list(csv.DictReader(stream))
        m1_slots = {
            row.get("slot_id")
            for row in matrix_rows
            if row.get("level") == "M1" and row.get("status") != "source_gap"
        } if matrix_path.exists() else set()
        plan["matrix_calls"] = sum(row.get("slot_id") in m1_slots for row in call_rows)
        for row in call_rows:
            story = row.get("story_hint", "").casefold()
            outcome = row.get("expected_outcome")
            if any(term in story for term in ("y tế", "thuốc", "sức khỏe", "trẻ em", "chuyển chuyên viên")) and outcome == "chot_don":
                issues.append(
                    {
                        "severity": "error",
                        "code": "medical_handoff_outcome_conflict",
                        "id": row.get("slot_id", ""),
                        "call_id": str(row.get("call_index", "")),
                    }
                )

    return {
        "workflow_version": 1,
        "source_roots": [str(root) for root in roots],
        "plan": plan,
        "metrics": metrics,
        "missing_transcript_ids": missing_transcripts,
        "extra_transcript_ids": extra_transcripts,
        "issues": issues,
        "registry": registry,
    }


def _write_new_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def generate_missing_transcripts(
    data_root: Path,
    legacy_root: Path,
    *,
    execute: bool,
    seed: int,
) -> dict[str, Any]:
    report = audit_workspace(data_root, legacy_root)
    missing = report["missing_transcript_ids"]
    result: dict[str, Any] = {
        "planned_missing": missing,
        "executed": execute,
        "created": 0,
        "failed": 0,
    }
    if not execute or not missing:
        return result

    existing_ids = {
        path.stem
        for root in (data_root, legacy_root)
        for path in (root / "transcripts").glob("SC-*.json")
    }
    source_roots = [
        root
        for root in (data_root, legacy_root)
        if (root / "scenarios").is_dir() and (root / "briefs").is_dir()
    ]
    if not source_roots:
        raise FileNotFoundError("Không tìm thấy cặp thư mục scenarios/briefs để sinh bù.")

    from .transcripts import generate_from_scenarios

    results = []
    for source_root in source_roots:
        generated = generate_from_scenarios(
            source_root / "scenarios",
            source_root / "briefs",
            seed=seed,
            existing_transcript_ids=existing_ids,
        )
        results.append(generated)
        existing_ids.update(
            path.stem for path in (data_root / "transcripts").glob("SC-*.json")
        )
    result["generation"] = results
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Nhập, kiểm tra và sinh bù dataset M1 có chọn lọc.")
    parser.add_argument("command", choices=("audit", "generate-missing-transcripts"))
    parser.add_argument("--data-root", type=Path, default=DATA_GEN_DIR)
    parser.add_argument("--legacy-root", type=Path, default=LEGACY_ROOT)
    parser.add_argument("--out", type=Path, help="Ghi manifest audit mới; mặc định chỉ in ra stdout.")
    parser.add_argument("--execute", action="store_true", help="Cho phép gọi LLM để sinh các transcript thật sự còn thiếu.")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()

    if args.command == "audit":
        result = audit_workspace(args.data_root, args.legacy_root)
        if args.out:
            _write_new_report(args.out, result)
            result = {
                "manifest": str(args.out),
                "scenario_count": result["metrics"]["scenario_count"],
                "scenario_call_count": result["metrics"]["scenario_call_count"],
                "accepted_transcripts": result["metrics"]["accepted_transcripts"],
                "missing_transcripts": result["metrics"]["missing_transcripts"],
                "m1_text_ready": result["metrics"]["m1_text_ready"],
            }
    else:
        result = generate_missing_transcripts(
            args.data_root,
            args.legacy_root,
            execute=args.execute,
            seed=args.seed,
        )
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
