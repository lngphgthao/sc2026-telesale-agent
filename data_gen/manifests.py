"""Manifest nghiệm thu chỉ xuất bản file accepted có quyết định còn khớp nguồn."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from .reference_data import workspace_sources
from .reference_data import source_scope
from .storage import dataset_lock, write_json
from .workspace import Workspace


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve_reference(manifest: Path, value: str) -> Path:
    """Đường dẫn manifest tương đối với file chứa nó, giữ tương thích đường dẫn tuyệt đối."""
    path = Path(value)
    return path if path.is_absolute() else (manifest.parent / path).resolve()


def sku_evidence(transcript: dict) -> dict[str, list[int]]:
    """SKU biến thể cần tên sản phẩm cùng size/màu hoặc mã SKU trong lời thoại."""
    from .transcripts.corpus import _ascii_fold
    from .generation.gen_dialogue import COLOR_LABELS

    turns = transcript.get("turns", [])
    found = {}
    for product in transcript.get("ground_truth_facts", {}).get("products", []):
        sku = product["sku"]
        name = _ascii_fold(str(product.get("name") or ""))
        size, color = product.get("size"), product.get("color")
        color_text = _ascii_fold(COLOR_LABELS.get(color, str(color or "")))
        evidence = []
        for index, turn in enumerate(turns, 1):
            text = _ascii_fold(turn.get("text", ""))
            literal_sku = re.search(r"(?<![\w-])" + re.escape(sku.casefold()) + r"(?![\w-])", text)
            named = name and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text)
            sized = size is None or re.search(r"(?<!\w)" + re.escape(str(size).casefold()) + r"(?!\w)", text)
            colored = not color or re.search(r"(?<!\w)" + re.escape(color_text) + r"(?!\w)", text)
            if literal_sku or named and sized and colored:
                evidence.append(turn.get("idx", index))
        if evidence:
            found[sku] = evidence
    return found


@workspace_sources
def build_manifests(workspace: Workspace, *, freeze: bool = False) -> dict:
    """Ghi bốn split và handoff audio, freeze chốt hash của toàn bộ bundle."""
    from .transcripts.corpus import coverage, transcript_acceptance_errors
    from .workflow import approved, production_current, latest_review

    with dataset_lock(workspace.output):
        if workspace.frozen.exists():
            frozen = json.loads(workspace.frozen.read_text(encoding="utf-8"))
            verify_frozen(workspace.frozen)
            return frozen
        manifests, audio = {}, []
        manifest_directory = workspace.output / "manifests"
        relative = lambda path: Path(os.path.relpath(path, manifest_directory)).as_posix()
        benchmarks_path = workspace.root / "config/benchmarks.json"
        benchmarks = json.loads(benchmarks_path.read_text(encoding="utf-8")) if benchmarks_path.exists() else {}
        for stage, folder in (("scenario", workspace.accepted_scenarios),
                              ("transcript", workspace.accepted_transcripts)):
            for level in ("M1", "M2"):
                rows = []
                for path in sorted(folder.glob("SC-*.json")):
                    item = json.loads(path.read_text(encoding="utf-8"))
                    identifier = path.stem
                    sid = identifier.split("_call_")[0]
                    brief_path = workspace.brief_path(sid)
                    brief = json.loads(brief_path.read_text(encoding="utf-8"))
                    if level == "M1" and brief.get("level", "M1") != "M1":
                        continue
                    if not approved(workspace, identifier, stage) or not production_current(workspace, sid):
                        continue
                    if stage == "transcript" and transcript_acceptance_errors(
                        path, workspace.scenarios, workspace.briefs, workspace=workspace,
                    ):
                        continue
                    row = {"id": identifier, "path": relative(path), "sha256": file_hash(path),
                           "stage": stage, "review_record": latest_review(workspace, identifier, stage),
                           "level": brief.get("level", "M1"), "brief": relative(brief_path),
                           "brief_sha256": file_hash(brief_path), "artifact_run": relative(workspace.artifacts),
                           "review_ledger": relative(workspace.ledger),
                           "metadata": relative(workspace.metadata / f"{sid}.json"),
                           "metadata_sha256": file_hash(workspace.metadata / f"{sid}.json")}
                    if stage == "transcript":
                        row["sku_evidence"] = sku_evidence(item)
                        row["scenario_sha256"] = file_hash(workspace.scenario_path(sid))
                        row["scenario_path"] = relative(workspace.scenario_path(sid))
                        if level == "M2":
                            audio.append({**row, "region": item.get("region_accent"),
                                          "turns": [{"turn_id": turn.get("idx", index),
                                                     "speaker": turn["speaker"], "text": turn["text"],
                                                     "entities": turn.get("entities", {})}
                                                    for index, turn in enumerate(item["turns"], 1)],
                                          "ground_truth_facts": item.get("ground_truth_facts", {})})
                    rows.append(row)
                key = f"{'c1' if stage == 'transcript' else 'c4'}-{level.lower()}"
                target = workspace.output / "manifests" / f"{key}.json"
                write_json(target, {"dataset_version": workspace.output.name, "milestone": level,
                                    "cumulative": level == "M2", "samples": rows,
                                    "benchmark_config": benchmarks if stage == "scenario" else None})
                manifests[key] = {"path": target.name, "sha256": file_hash(target), "samples": len(rows)}
        write_json(workspace.reports / "audio-handoff.json", {
            "samples": audio, "requirements": {"M1": {"calls": 40, "hours": 1, "regions": 2},
            "M2": {"calls": 100, "hours": 3, "regions": 3, "noisy_fraction": 0.2}},
            "status": "text_only_audio_pending", "paths_relative_to": str(manifest_directory.resolve()),
        })
        result = {"dataset_version": workspace.output.name, "manifests": manifests,
                  "coverage": {level: coverage(workspace=workspace, milestone=level) for level in ("M1", "M2")}}
        if freeze:
            if not manifests["c4-m2"]["samples"]:
                raise ValueError("Cần scenario accepted trước khi freeze")
            from .generation.provenance import code_digest, source_digest
            result.update(workspace=relative(workspace.root), code_digest=code_digest(), source_digest=source_digest())
            write_json(workspace.frozen, result)
        return result


def verify_frozen(path: Path) -> dict:
    """Chặn benchmark nếu split hoặc file đã đổi sau freeze."""
    frozen = json.loads(path.read_text(encoding="utf-8"))
    if "source_digest" in frozen:
        from .generation.provenance import code_digest, source_digest
        with source_scope(resolve_reference(path, frozen["workspace"])):
            if frozen["source_digest"] != source_digest() or frozen["code_digest"] != code_digest():
                raise ValueError("Code/contract/fixture đã đổi sau freeze")
    ledgers: dict[Path, dict] = {}
    for entry in frozen["manifests"].values():
        manifest = resolve_reference(path, entry["path"])
        if file_hash(manifest) != entry["sha256"]:
            raise ValueError("Manifest đã thay đổi sau freeze")
        for item in json.loads(manifest.read_text(encoding="utf-8"))["samples"]:
            if item.get("review_record"):
                ledger = resolve_reference(manifest, item["review_ledger"])
                if ledger not in ledgers:
                    records = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
                    ledgers[ledger] = {(record.get("id"), record.get("stage")): record for record in records}
                current = ledgers[ledger].get((item["id"], item["stage"]))
                if current != item["review_record"] or current.get("decision") != "accepted":
                    raise ValueError(f"Quyết định review đã đổi sau freeze: {item['id']}")
            for path_key, hash_key in (("path", "sha256"), ("brief", "brief_sha256"), ("metadata", "metadata_sha256")):
                if file_hash(resolve_reference(manifest, item[path_key])) != item[hash_key]:
                    raise ValueError(f"Nguồn đã đổi sau freeze: {item['id']}")
            if item.get("scenario_path") and file_hash(resolve_reference(manifest, item["scenario_path"])) != item["scenario_sha256"]:
                raise ValueError(f"Scenario nguồn đã đổi sau freeze: {item['id']}")
    return frozen
