"""Runner cũ phải dừng trước khi sửa nhầm schema đang phục vụ backend."""

import importlib.util
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest


@pytest.fixture
def runner() -> ModuleType:
    path = Path(__file__).resolve().parents[3] / "scripts/database/run_migration.py"
    spec = importlib.util.spec_from_file_location("migration_runner", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("tables", [
    {"customers", "turns", "episodes"},
    {"customers", "turns", "working_events"},
])
def test_target_schema_is_rejected_before_any_write(
    runner: ModuleType, monkeypatch: pytest.MonkeyPatch, tables: set[str],
) -> None:
    engine = Mock()
    inspector = Mock()
    inspector.get_table_names.return_value = list(tables)
    monkeypatch.setattr(
        runner, "default_database_url", lambda: "postgresql://local/test"
    )
    monkeypatch.setattr(runner, "inspect", lambda _: inspector)
    monkeypatch.setattr("sqlalchemy.create_engine", lambda _: engine)
    apply_sql = Mock()
    monkeypatch.setattr(runner, "_apply_sql_file", apply_sql)

    with pytest.raises(RuntimeError, match="supabase/migrations"):
        runner.run_migration()

    apply_sql.assert_not_called()


def test_missing_sql_is_detected_before_first_migration(
    runner: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    inspector = Mock()
    inspector.get_table_names.return_value = []
    monkeypatch.setattr(
        runner, "default_database_url", lambda: "postgresql://local/test"
    )
    monkeypatch.setattr(runner, "inspect", lambda _: inspector)
    monkeypatch.setattr("sqlalchemy.create_engine", lambda _: Mock())
    monkeypatch.setattr(runner, "BACKEND_ROOT", tmp_path)
    directory = tmp_path / "src/memory/migrations"
    directory.mkdir(parents=True)
    (directory / "001_schema_v1.sql").write_text("SELECT 1", encoding="utf-8")
    apply_sql = Mock()
    monkeypatch.setattr(runner, "_apply_sql_file", apply_sql)

    with pytest.raises(FileNotFoundError):
        runner.run_migration()

    apply_sql.assert_not_called()
