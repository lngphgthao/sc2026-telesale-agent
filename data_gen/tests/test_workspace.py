"""Kiểm tra phân vùng đường dẫn và migration không mất dữ liệu."""

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from data_gen.migrate_workspace import archive_legacy, checked
from data_gen.workspace import Workspace


def test_workspace_separates_sources_artifacts_and_output(tmp_path: Path) -> None:
    workspace = Workspace(tmp_path / "work/briefs", tmp_path / "datasets/v1", tmp_path / "work")
    assert workspace.raw.is_relative_to(tmp_path / "work/artifacts")
    assert workspace.scenarios == tmp_path / "datasets/v1/c4-evaluation-scenarios/pending"
    assert workspace.accepted_transcripts == tmp_path / "datasets/v1/c1-conversations/accepted"
    assert not workspace.output.exists()
    with pytest.raises(ValueError):
        workspace.brief_path("../SC-001")


def test_legacy_zip_is_verified_and_can_be_reopened(tmp_path: Path) -> None:
    old = tmp_path / "generated/scenario-dataset/archive/example.json"
    old.parent.mkdir(parents=True)
    original = b'{"review_status":"pending_review"}'
    old.write_bytes(original)
    manifest = archive_legacy(tmp_path)
    assert not old.exists()
    with zipfile.ZipFile(tmp_path / "dataset-workspace/archive/legacy-datasets.zip") as archive:
        assert archive.read("example.json") == original
        assert manifest["files"]["example.json"] == hashlib.sha256(original).hexdigest()
        assert json.loads(archive.read("migration-manifest.json")) == manifest
    assert archive_legacy(tmp_path) == manifest
    with pytest.raises(ValueError):
        checked(tmp_path, tmp_path.parent)
