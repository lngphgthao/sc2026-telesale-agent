"""Runtime không được import công cụ eval hay sinh dữ liệu."""
from pathlib import Path

API_SRC = Path(__file__).resolve().parents[1] / "apps" / "api" / "src"
FORBIDDEN = ("vectoriis_eval", "vectoriis_datagen")


def test_runtime_does_not_import_tools() -> None:
    offenders = [
        str(path.relative_to(API_SRC))
        for path in API_SRC.rglob("*.py")
        if any(name in path.read_text(encoding="utf-8") for name in FORBIDDEN)
    ]
    assert not offenders, offenders
