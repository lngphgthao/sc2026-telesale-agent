"""contracts/openapi.json phải khớp API đang chạy."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "export_openapi.py"


def test_committed_contract_matches_app() -> None:
    spec = importlib.util.spec_from_file_location("export_openapi", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.TARGET.is_file(), "chạy python scripts/export_openapi.py"
    assert module.TARGET.read_text(encoding="utf-8") == module.render()
