"""Đối chiếu manifest đã freeze. Pipeline mới không ghi freeze."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolve_reference(manifest: Path, value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else (manifest.parent / path).resolve()


def verify_frozen(path: Path) -> dict:
    """Chặn benchmark nếu split hoặc file đã đổi sau freeze."""
    frozen = json.loads(path.read_text(encoding="utf-8"))
    if "source_digest" in frozen or "code_digest" in frozen:
        raise ValueError("Freeze gắn digest của pipeline cũ. Sinh dataset mới rồi freeze lại.")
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
