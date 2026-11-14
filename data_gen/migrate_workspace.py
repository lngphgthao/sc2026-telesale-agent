"""Di chuyển dataset cũ có đối chiếu hash; mặc định chỉ kiểm kê."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path

from .config import ROOT


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked(root: Path, path: Path) -> Path:
    """Mọi nguồn và đích phải nằm trong repo, kể cả sau khi resolve symlink."""
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()) or resolved == root.resolve():
        raise ValueError(f"Đường dẫn vượt phạm vi migration: {path}")
    return resolved


def verify_archive(path: Path) -> dict:
    """Đọc lại cả manifest và mọi member, kể cả lần chạy lại không còn nguồn."""
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("migration-manifest.json"))
        names = [item.filename for item in archive.infolist() if not item.is_dir()
                 and item.filename != "migration-manifest.json"]
        if len(names) != len(set(names)) or set(names) != set(manifest["files"]):
            raise ValueError("ZIP thiếu, dư hoặc trùng file so với manifest")
        if archive.testzip() is not None:
            raise ValueError("ZIP không vượt qua kiểm tra CRC")
        for name, expected in manifest["files"].items():
            if hashlib.sha256(archive.read(name)).hexdigest() != expected:
                raise ValueError(f"ZIP sai hash: {name}")
    return manifest


def archive_legacy(root: Path) -> dict:
    source = checked(root, root / "generated/scenario-dataset/archive")
    target = checked(root, root / "dataset-workspace/archive/legacy-datasets.zip")
    paths = sorted(path for path in source.rglob("*") if path.is_file())
    if not paths:
        if target.exists():
            return verify_archive(target)
        return {"files": {}}
    manifest = {"files": {
        path.relative_to(source).as_posix(): digest(checked(root, path))
        for path in paths
    }}
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".zip.tmp")
    if target.exists():
        with zipfile.ZipFile(target) as archive:
            previous = json.loads(archive.read("migration-manifest.json"))
            if any(previous["files"].get(key) != value
                   for key, value in manifest["files"].items()):
                raise FileExistsError("Gói ZIP đã có nhưng nguồn lịch sử khác hash")
            manifest = previous
    else:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in paths:
                archive.write(path, path.relative_to(source).as_posix())
            archive.writestr("migration-manifest.json", json.dumps(manifest, indent=2))
        os.replace(temporary, target)
    verify_archive(target)
    for path in paths:
        if digest(path) != manifest["files"][path.relative_to(source).as_posix()]:
            raise ValueError("Nguồn thay đổi trong khi đóng gói")
        checked(root, path).unlink()
    return manifest


def mappings(root: Path) -> list[tuple[Path, Path]]:
    source = root / "generated/scenario-dataset"
    work = root / "dataset-workspace"
    output = root / "datasets/text-v2"
    pairs = [
        (root / "data_gen/briefs", work / "briefs"),
        (root / "data_gen/dataset_config.json", work / "config/dataset-config.json"),
        (root / "data_gen/pilot_text.json", work / "config/pilot.json"),
        (root / "data_gen/docs/CASE_CATALOG.md", work / "reports/text-v2/case-catalog.md"),
        (root / "tasks/plan.md", work / "reports/text-v2/migration-tasks.md"),
    ]
    for base, version, run in (
        (source, "text-v2", "generation"),
        (source / "pilot_text", "migrated-pilot", "pilot"),
    ):
        artifact = work / "artifacts" / f"{version}-{run}"
        dataset = output if version == "text-v2" else root / "datasets" / version
        for old, new in (
            ("fact_packs", artifact / "fact-packs"),
            ("raw", artifact / "customer-turns"),
            ("transcripts_raw", artifact / "agent-replies"),
            ("scenarios_metadata", artifact / "metadata"),
            ("reports", work / "reports" / version),
            ("reviews", work / "reviews" / version),
            ("scenarios", dataset / "c4-evaluation-scenarios/pending"),
            ("transcripts", dataset / "c1-conversations/pending"),
        ):
            pairs.append((base / old, new))
    result = []
    for old, new in pairs:
        if old.is_file():
            result.append((old, new))
        elif old.is_dir():
            result.extend((path, new / path.relative_to(old))
                          for path in sorted(old.rglob("*")) if path.is_file())
    # Manifest sinh là artifact; báo cáo chỉ tham chiếu nó.
    return [(old, (work / "artifacts/text-v2-generation/generation.jsonl"
                   if old == source / "reports/manifest.jsonl" else new))
            for old, new in result]


def migrate(root: Path, *, apply: bool = False) -> dict:
    """Cho phép chạy lại sau gián đoạn mà không ghi đè đích khác nội dung."""
    moves = mappings(root)
    records = []
    for old, new in moves:
        checked(root, old)
        checked(root, new)
        sha = digest(old)
        if new.exists() and digest(new) != sha:
            raise FileExistsError(f"Đích khác nội dung: {new.relative_to(root)}")
        records.append({"from": old.relative_to(root).as_posix(),
                        "to": new.relative_to(root).as_posix(), "sha256": sha})
    archive_files = list((root / "generated/scenario-dataset/archive").rglob("*"))
    report = {"mode": "apply" if apply else "inventory", "moves": records,
              "archive_files": sum(path.is_file() for path in archive_files)}
    if not apply:
        return report
    archive = archive_legacy(root)
    report["archive_files"] = len(archive["files"])
    for (old, new), record in zip(moves, records):
        new.parent.mkdir(parents=True, exist_ok=True)
        if not new.exists():
            descriptor, name = tempfile.mkstemp(dir=new.parent, suffix=".migration.tmp")
            temporary = Path(name)
            try:
                with old.open("rb") as source, os.fdopen(descriptor, "wb") as target:
                    target.write(source.read())
                    target.flush()
                    os.fsync(target.fileno())
                os.link(temporary, new)
            finally:
                temporary.unlink(missing_ok=True)
        if digest(new) != record["sha256"] or digest(old) != record["sha256"]:
            raise ValueError(f"Hash không khớp khi di chuyển: {record['from']}")
        checked(root, old).unlink()
    for folder in (root / "generated/scenario-dataset", root / "data_gen/briefs",
                   root / "data_gen/coverage_matrix"):
        checked(root, folder)
        if folder.exists():
            for path in sorted(folder.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                if path.is_file() and "__pycache__" in path.parts:
                    checked(root, path).unlink()
                elif path.is_dir() and not any(path.iterdir()):
                    checked(root, path).rmdir()
            if not any(folder.iterdir()):
                folder.rmdir()
    audit = root / "dataset-workspace/reports/text-v2/migration.json"
    previous = json.loads(audit.read_text(encoding="utf-8")) if audit.exists() else {}
    archive_path = root / "dataset-workspace/archive/legacy-datasets.zip"
    archive_hash = digest(archive_path) if archive_path.exists() else None
    if previous.get("archive_sha256") and previous["archive_sha256"] != archive_hash:
        raise ValueError("ZIP khác hash migration đã ghi")
    report["archive_sha256"] = archive_hash
    unique = {item["from"]: item for item in previous.get("moves", []) + records}
    report["moves"] = list(unique.values())
    tracked = subprocess.run(
        ["git", "ls-files", "generated/scenario-dataset"], cwd=root,
        check=True, capture_output=True, text=True,
    )
    report["previously_tracked_outputs"] = tracked.stdout.splitlines()
    audit.parent.mkdir(parents=True, exist_ok=True)
    audit.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    report = migrate(ROOT, apply=args.apply)
    print(json.dumps({"mode": report["mode"], "moves": len(report["moves"]),
                      "archived_files": report["archive_files"]}))


if __name__ == "__main__":
    main()
