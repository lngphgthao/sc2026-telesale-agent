"""Xuất danh mục case từ catalog và nguồn brief, tránh checklist lệch nhau."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from ..config import OUTPUT_DIR, WORKSPACE_DIR
from ..workspace import Workspace
from ..reference_data import workspace_sources
from ..workflow import brief_errors, catalog, public_view, read_json


@workspace_sources
def render_catalog(workspace: Workspace | None = None) -> str:
    """Ví dụ chỉ lấy từ nguồn hiện hữu; thiếu nguồn phải hiển thị blocked."""
    workspace = workspace or Workspace()
    lines = [
        "# Danh mục case C.1/C.4 — B01–B07, H01–H24", "",
        "Trang được sinh từ `case_catalog.json` và brief nguồn bằng `python -m data_gen.generation.handbook`.", "",
        "**Ví dụ là draft có dữ kiện đã resolve, chưa phải mẫu accepted.** Không copy số giá, identity hoặc ngày sang case khác. Chạy check sau khi chỉnh brief.", "",
        "Người nhập nhu cầu/diễn biến và oracle. Máy lấy giá/KM/tồn/lịch từ tool BTC. Người duyệt xác nhận tính hợp lý và vị trí bằng chứng.", "",
        "Một tag không chứng minh coverage. H20/H24 dùng chung family; không cộng hai lần. Case thiếu nguồn giữ blocked, không đổi thành no-info để lấp quota.", "",
        "## Quy tắc chung cho mọi case", "",
        "- Mỗi call: `call_index`, `call_date`, `channel`, `story_hint`, `facts_to_establish`, `success_if`; thêm `expected_outcome` khi enum BTC mô tả đúng hành vi. Call đổi H15 lifecycle bỏ outcome, dùng oracle order.update.",
        "- Ngày theo cuộc gọi, không theo máy. Kênh: `hotline | chat_fanpage | zalo_oa`; identity lấy đúng CRM theo call.",
        "- Outcome: `hen_goi_lai | chot_don | chuyen_may | tu_choi`. `no_info` là hành vi, không thêm outcome enum.",
        "- Giá/KM/tồn/ngày giao/callback lấy tool; facts khách nói không được tự mang kết quả tool chưa biết.",
        "- Khi sửa: sửa brief/prompt/code → check → sinh candidate → duyệt lại; không sửa scenario output.",
        "- Reviewer ghi bằng chứng kiểu `call_2, customer turn 3` hoặc trace/tool field; không nhập PII vào ghi chú.", "",
    ]
    for entry in catalog():
        tags = entry["tags"] + entry.get("tag_aliases", [])
        lines.extend([f"## {entry['id']} — {entry['title']}", "", f"**Tag (gồm alias):** `{', '.join(tags) or 'case_ids, không cần hard-case tag'}`", "",
                      f"**Nguồn BTC:** `{entry['source']}`", "", "**Field/value bắt buộc:**", ""])
        lines.extend(f"- `{field}`" for field in entry["fields"])
        lines.extend(["", "**Checklist riêng:**", ""])
        lines.extend(f"- [ ] {check}" for check in entry["checks"])
        lines.extend(["", "**Bằng chứng:** chỉ rõ call/lượt khách làm xuất hiện điều kiện; đối chiếu `success_if`, fact pack và trace thực tế nếu đã chạy runtime.", "",
                      f"**Lỗi thường gặp:** {entry.get('pitfall', 'Gắn tag nhưng thiếu trigger hoặc oracle không bắt được sai sót.')}", "",
                      f"**Cách sửa:** {entry.get('fix', 'Bổ sung field/nguồn ở trên vào brief, chạy check và sinh lại phần bị ảnh hưởng.')}", ""])
        example = entry.get("example")
        path = workspace.briefs / f"{example}.json"
        if example and path.exists():
            brief = read_json(path)
            errors = brief_errors(path)
            relative = Path(os.path.relpath(path, workspace.reports)).as_posix()
            lines.extend([f"**Ví dụ nguồn:** [{example}](<{relative}>). Đây là dữ kiện tham khảo, không tự bảo đảm đã đạt case {entry['id']}.", "",
                          "**Tình trạng kiểm tra cấu trúc:** " + ("; ".join(errors) if errors else "không có lỗi cứng; còn review nội dung"), "",
                          "<details><summary>Mở ví dụ JSON đã resolve (draft, chưa accepted)</summary>", "",
                          "```json", json.dumps(public_view(brief), ensure_ascii=False, indent=2), "```", "", "</details>", ""])
        else:
            lines.extend(["**Ví dụ: BLOCKED — chưa có brief nguồn đủ để làm mẫu.**", "",
                          "Dùng `draft --case " + entry["id"] + " --id SC-NNN`, chọn dữ kiện từ nguồn BTC nêu trên. Giữ blocked tới khi chứng minh đủ field và oracle; không gán nhãn accepted cho khung TODO.", ""])
    return "\n".join(lines) + "\n"


def main() -> None:
    """Sinh tài liệu hoặc kiểm tra tài liệu đã được cập nhật."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--workspace", type=Path, default=WORKSPACE_DIR)
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()
    workspace = Workspace(args.workspace / "briefs", args.output, args.workspace)
    path = workspace.reports / "case-catalog.md"
    text = render_catalog(workspace=workspace)
    if args.check:
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            raise SystemExit("CASE_CATALOG.md stale; chạy python -m data_gen.generation.handbook")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
