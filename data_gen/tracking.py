"""Xuất bảng tiến độ review từ ledger và artifact hiện hành."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .workflow import (
    Workspace,
    fingerprint,
    latest_review,
    read_json,
    safe_text,
    status,
)


def table_text(value: object) -> str:
    """Che định danh và giữ ghi chú trong đúng một ô Markdown."""
    return (
        safe_text(value).replace("|", "&#124;")
        .replace("\r", " ").replace("\n", " ")
    )


def review_state(
    workspace: Workspace, identifier: str, stage: str, path: Path,
    *, current: bool,
) -> tuple[str, dict | None]:
    """Phân biệt thiếu file, chưa duyệt, rejected và quyết định đã cũ."""
    record = latest_review(workspace, identifier, stage)
    if not path.exists():
        return "Chưa sinh", record
    if record is None:
        return "Chưa duyệt", None
    try:
        matches = record.get("fingerprint") == fingerprint(
            workspace, identifier, stage
        )
    except (OSError, ValueError, KeyError, TypeError):
        matches = False
    if not matches or not current:
        return "Duyệt lại", record
    if record.get("decision") == "accepted" and stage != "design":
        accepted = workspace.accepted_scenarios if stage == "scenario" else workspace.accepted_transcripts
        if path.parent != accepted:
            return "Chờ publish", record
    label = "Đã duyệt" if record.get("decision") == "accepted" else "Cần sửa"
    return label, record


def write_tracker(workspace: Workspace, report: dict | None = None) -> Path:
    """Sinh snapshot có link và bằng chứng; quyết định vẫn lấy từ ledger."""
    report = status(workspace) if report is None else report
    path = workspace.reports / "REVIEW_TRACKER.md"
    local_time = datetime.now(timezone(timedelta(hours=7)))
    lines = [
        "# Theo dõi review dataset", "",
        f"Cập nhật lúc {local_time:%d/%m/%Y %H:%M:%S} (UTC+7).", "",
        "Chạy `python -m data_gen status` để cập nhật sau khi sửa nguồn hoặc sinh transcript. "
        "Bảng cũng được cập nhật sau các lệnh draft, check, generate và review.", "",
        "Đã duyệt = quyết định accepted còn hiệu lực. Cần sửa = rejected còn hiệu lực. "
        "Duyệt lại = quyết định cũ do nguồn, nội dung hoặc điều kiện pipeline đổi. "
        "Chưa duyệt = có file, chưa có quyết định. Chưa sinh = thiếu file.", "",
        "Mở phiếu để xem kiểm tra máy và nội dung cần review. Ghi quyết định "
        "bằng lệnh review, sau đó đối chiếu tên, thời gian và bằng chứng ở bảng bên dưới.", "",
        "Cột Case lấy từ case_ids trong brief, hoặc tag tương ứng của brief cũ. "
        "Chưa gán nghĩa là cần chọn mục tiêu kiểm thử khi review. "
        "Có thể kết hợp nhiều B và H trong case_ids khi có trigger và oracle tương ứng.", "",
        "## Tiến độ từng scenario", "",
        "| ID / brief | Case | Brief | Scenario | Transcript từng call | Policy / discrepancy | Phiếu / việc tiếp theo |",
        "|---|---|---|---|---|---|---|",
    ]
    decisions = []
    totals = {stage: 0 for stage in ("design", "scenario", "transcript")}
    expected_transcripts = 0

    def link(target: Path, label: str) -> str:
        """Tạo link tương đối dùng được trong cả output production và candidate."""
        relative = Path(os.path.relpath(target, path.parent)).as_posix()
        if target.exists():
            return f"[{table_text(label)}](<{relative}>)"
        return table_text(label)

    for row in report["rows"]:
        sid = row["id"]
        brief_path = workspace.brief_path(sid)
        try:
            brief = read_json(brief_path)
        except (OSError, ValueError):
            brief = {}
        artifacts = [
            (sid, "design", brief_path, not row["errors"]),
            (
                sid, "scenario",
                workspace.scenario_path(sid),
                row["validated"] and row["design_approved"],
            ),
        ]
        for call in brief.get("calls", []):
            if isinstance(call, dict) and isinstance(call.get("call_index"), int):
                identifier = f"{sid}_call_{call['call_index']}"
                artifacts.append((
                    identifier, "transcript",
                    workspace.transcript_path(identifier),
                    row["generated"],
                ))
                expected_transcripts += 1
        cells = []
        pending = []
        for identifier, stage, artifact, current in artifacts:
            label, record = review_state(
                workspace, identifier, stage, artifact, current=current
            )
            totals[stage] += int(label == "Đã duyệt")
            if label != "Đã duyệt":
                pending.append((identifier, stage, label))
            cell = link(artifact, label)
            if stage == "transcript":
                cell = f"{identifier.rsplit('_', 1)[-1]} · {cell}"
            if record:
                cell += " · " + table_text(record.get("reviewer", ""))
                decisions.append((identifier, stage, label, record))
            cells.append(cell)
        task = row["next"] if pending else "Hoàn tất review"
        if pending and pending[0][1] == "transcript":
            identifier, _, label = pending[0]
            task = {
                "Chưa sinh": f"Sinh transcript {identifier}, rồi chạy check",
                "Duyệt lại": f"Check và sinh candidate mới cho {identifier} trước khi duyệt lại",
            }.get(
                label,
                f"python -m data_gen review --id {identifier} "
                "--stage transcript",
            )
        task = table_text("; ".join(row["errors"]) if row["errors"] else task)
        card = workspace.reports / "cards" / f"{sid}.md"
        if card.exists():
            task = link(card, "Mở phiếu") + "<br>" + task
        lines.append("| " + " | ".join([
            link(brief_path, sid), table_text(", ".join(row["cases"]) or "Chưa gán"),
            cells[0], cells[1],
            "<br>".join(cells[2:]) or "Chưa khai báo call",
            "<br>".join(table_text(
                f"call {item['call_index']} · {item['severity']} · {item['code']} · {item['message']}"
            ) for item in row.get("policy_discrepancies", [])) or (
                "Chưa đánh giá do lỗi brief" if row["errors"] else "Không có discrepancy"
            ),
            task,
        ]) + " |")
    lines[4:4] = [
        f"Đã duyệt hiện hành — brief {totals['design']}/{len(report['rows'])}, "
        f"scenario {totals['scenario']}/{len(report['rows'])}, "
        f"transcript {totals['transcript']}/{expected_transcripts}.", "",
    ]
    lines.extend([
        "", "## Quyết định gần nhất của từng artifact", "",
        "| ID | Loại | Hiệu lực | Quyết định đã ghi | Reviewer | Thời gian UTC+7 | Bằng chứng |",
        "|---|---|---|---|---|---|---|",
    ])
    for identifier, stage, label, record in decisions:
        recorded_at = str(record.get("at", ""))
        try:
            recorded_at = (
                datetime.fromisoformat(recorded_at)
                .astimezone(local_time.tzinfo).strftime("%d/%m/%Y %H:%M")
            )
        except ValueError:
            pass
        lines.append("| " + " | ".join(table_text(value) for value in (
            identifier, {"design": "Brief", "scenario": "Scenario", "transcript": "Transcript"}[stage],
            label, record.get("decision", ""), record.get("reviewer", ""),
            recorded_at, record.get("evidence", ""),
        )) + " |")
    if not decisions:
        lines.extend(["", "Chưa có quyết định review."])
    migrated = workspace.reports / "migration-tasks.md"
    if migrated.exists():
        lines.extend(["", "## Việc còn mở từ kế hoạch trước migration", "",
                      "Đối chiếu lại trạng thái dịch vụ và quota khi thực hiện. Bản lịch sử được giữ tại "
                      "[migration-tasks.md](migration-tasks.md).", "",
                      "- [ ] Người duyệt chốt design/oracle của pilot và brief nguồn.",
                      "- [ ] Sinh lại candidate stale, kiểm tra và duyệt từng scenario/transcript.",
                      "- [ ] Kiểm chứng SC-102 với ID đơn runtime và sự kiện nhận hàng có nguồn.",
                      "- [ ] Chạy full/baseline trong môi trường cô lập, freeze và lưu bằng chứng C.4.",
                      "- [ ] Bàn giao audio/ASR từ manifest C.1 accepted và xác minh quota bằng file thực."])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
