"""Resource lookup must work for editable and installed-wheel deployments."""
from pathlib import Path

import pytest

from vectoriis import paths


def test_editable_install_finds_checkout_from_unrelated_working_directory(monkeypatch, tmp_path):
    monkeypatch.delenv("VECTORIIS_ROOT", raising=False)
    monkeypatch.setattr(paths, "PACKAGE_ROOT", paths.REPO_ROOT / "apps/api/src/vectoriis")
    monkeypatch.chdir(tmp_path)
    root = paths.repository_root()
    assert (root / "config.env").is_file()
    assert (root / "reference/catalog/products.json").is_file()


def test_wheel_install_uses_explicit_resource_root(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "PACKAGE_ROOT", tmp_path / "site-packages" / "vectoriis")
    monkeypatch.setenv("VECTORIIS_ROOT", str(tmp_path))
    assert paths.repository_root() == tmp_path.resolve()


@pytest.mark.parametrize("configured", ["relative/path", "missing"])
def test_invalid_resource_root_fails_clearly(monkeypatch, tmp_path, configured):
    value = str(tmp_path / "missing") if configured == "missing" else configured
    monkeypatch.setenv("VECTORIIS_ROOT", value)
    with pytest.raises(RuntimeError, match="existing absolute directory"):
        paths.repository_root()


def test_wheel_without_resources_fails_with_setup_instruction(monkeypatch, tmp_path):
    monkeypatch.delenv("VECTORIIS_ROOT", raising=False)
    monkeypatch.setattr(paths, "PACKAGE_ROOT", tmp_path / "site-packages" / "vectoriis")
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match="set VECTORIIS_ROOT"):
        paths.repository_root()
