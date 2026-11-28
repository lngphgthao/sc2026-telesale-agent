"""Ghi hợp đồng HTTP của API ra contracts/openapi.json (hoặc kiểm tra file đã commit còn khớp).

  python scripts/export_openapi.py          # ghi lại file
  python scripts/export_openapi.py --check  # thoát khác 0 nếu file lệch với code
"""
import json
import sys

from vectoriis.paths import REPO_ROOT

TARGET = REPO_ROOT / "contracts" / "openapi.json"


def render() -> str:
    from vectoriis.api.app import app
    return json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    text = render()
    if "--check" in sys.argv:
        if not TARGET.is_file() or TARGET.read_text(encoding="utf-8") != text:
            sys.exit("contracts/openapi.json lệch với API. Chạy: python scripts/export_openapi.py")
    else:
        TARGET.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {TARGET.relative_to(REPO_ROOT)}")
