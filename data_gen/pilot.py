"""Pilot text có nguồn thật, candidate riêng và không giả lập người duyệt."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from .config import BRIEFS_DIR, DATA_GEN_DIR, MODEL, OUTPUT_DIR, WORKSPACE_DIR
from .workflow import Workspace, check, generate_one, production_current, public_view, read_json, safe_text, write_json


PILOT_CONFIG = WORKSPACE_DIR / "config/pilot.json"
PILOT_OUTPUT = OUTPUT_DIR.parent / "pilot-text"


def run(*, generate: bool = False, output: Path = PILOT_OUTPUT, workspace_root: Path | None = None) -> dict:
    """Kiểm tra đủ 12 thiết kế, thử API thật khi yêu cầu; lỗi nguồn không được đổi mục tiêu."""
    config = read_json(workspace_root / "config/pilot.json" if workspace_root else PILOT_CONFIG)
    root = workspace_root or (WORKSPACE_DIR if output.resolve() == PILOT_OUTPUT.resolve() else None)
    workspace = Workspace(workspace_root / "briefs" if workspace_root else BRIEFS_DIR, output, root, "pilot")
    report_path = workspace.reports / "pilot-report.json"
    previous = read_json(report_path) if report_path.exists() else {}
    previous_rows = {row["id"]: row for row in previous.get("rows", [])}
    rows = []
    api_error = previous.get("api_error") if not generate else None
    for scenario_id in config["scenario_ids"]:
        result = check(workspace, scenario_id)
        row = {"id": scenario_id, "design_errors": result["design_errors"],
               "card": result["card"], "status": "blocked_source" if result["design_errors"] else "pending_design_review"}
        if (not generate and scenario_id in previous_rows and not result["design_errors"]
                and previous_rows[scenario_id].get("status") not in {"blocked_source", "not_attempted_after_api_failure"}):
            row = {**previous_rows[scenario_id], **{key: row[key] for key in ("design_errors", "card")}}
        if generate and not result["design_errors"]:
            if api_error:
                row["status"] = "not_attempted_after_api_failure"
            else:
                try:
                    print(f"PILOT {scenario_id}: sinh candidate bằng {MODEL}", flush=True)
                    path = generate_one(workspace, scenario_id, candidate=True)
                    qa = check(workspace, scenario_id)
                    row.update(status="candidate_needs_review", scenario=str(path), artifact_errors=qa["artifact_errors"])
                except (RuntimeError, ValueError, OSError, KeyError, TypeError) as error:
                    api_error = safe_text(error)
                    row.update(status="generation_failed", error=api_error)
        if (workspace.scenario_path(scenario_id)).exists():
            row["current_generation"] = production_current(workspace, scenario_id)
            row["artifact_errors"] = check(workspace, scenario_id, render=False)["artifact_errors"]
        rows.append(row)
    transcript_result = previous.get("transcripts", {"status": "not_generated"}) if not generate else {"status": "not_generated"}
    if generate and not api_error and any(row["status"] == "candidate_needs_review" for row in rows):
        from .transcripts.corpus import generate_from_scenarios
        transcript_result = generate_from_scenarios(workspace.scenarios, BRIEFS_DIR, seed=7, output_dir=output, workspace=workspace)
        for scenario_id in config["scenario_ids"]:
            check(workspace, scenario_id)
    runtime = {
        "ids": config["runtime_ids"], "status": "blocked_environment",
        "reason": "Chưa có bằng chứng môi trường agent/DB/tools tách biệt. Không gửi lượt hoặc tạo đơn vào backend dùng chung.",
        "attempted": False,
    }
    report = {
        "scope": "text_only", "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": MODEL, "planned_scenarios": len(rows), "rows": rows,
        "api_error": api_error, "transcripts": transcript_result, "runtime": runtime,
        "human_review": "pending — không tự ghi accepted", "accepted_scenarios": 0,
        "complete": False, "audio_asr": "not_in_scope",
    }
    write_json(workspace.reports / "pilot-report.json", report)
    lines = ["# Pilot text M1", "", "Bản thực thi hiện tại, không phải báo cáo metric agent hoặc acceptance.", "",
             f"Model generation: `{MODEL}`; kế hoạch: {len(rows)} scenario.", "",
             "| Scenario | Trạng thái | Lỗi nguồn/nội dung |", "|---|---|---|"]
    for row in rows:
        errors = row["design_errors"] + row.get("artifact_errors", [])
        if row.get("current_generation") is False:
            errors.append("Candidate API thật còn lưu; code/source đã thay đổi nên generation hash stale, cần tái sinh sau khi quota khả dụng.")
        lines.append(f"| {row['id']} | {row['status']} | {safe_text('; '.join(errors)).replace('|', '/')} |")
    lines.extend(["", "## Phần chưa nghiệm thu", "", "- Mọi quyết định của người duyệt vẫn pending; không có accepted tự động.",
                  "- SC-102 dùng hai call mua → nhận scenario_fixture → đổi hoàn chênh bằng replay mock; cần design review. Runtime lifecycle chưa được kiểm chứng.",
                  "- Runtime bốn case chưa chạy: cần môi trường memory/DB/tools biệt lập trước khi gửi lượt.",
                  "- TTS/ASR không thuộc pilot text."])
    if api_error:
        lines.extend(["", "## Lỗi API thật", "", safe_text(api_error), "", "Batch dừng sau lỗi, không đổi model/provider hoặc báo dry-run thành dữ liệu thật."])
    (workspace.reports / "PILOT_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report


def main() -> None:
    """Mặc định chỉ kiểm tra; --generate chủ động gọi API cho candidate."""
    import sys
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--output", type=Path, default=PILOT_OUTPUT)
    args = parser.parse_args()
    if args.output.resolve() == OUTPUT_DIR.resolve():
        parser.error("Pilot phải dùng output riêng")
    report = run(generate=args.generate, output=args.output.resolve(), workspace_root=args.workspace)
    print(json.dumps(public_view(report), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
