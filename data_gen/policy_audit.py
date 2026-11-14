"""Dựng evidence offline từ brief nguồn và báo cáo policy cho reviewer."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from .reference_data import workspace_sources
from .config import BTC_DIR, BRIEFS_DIR, OUTPUT_DIR
from .generation.facts import build_fact_packs
from .generation.policy_evidence import POLICY_CATALOG
from .generation.provenance import code_digest, ensure_unreviewed_output, source_digest
from .workflow import (
    Workspace,
    brief_errors,
    public_view,
    read_json,
    safe_text,
    write_json,
)


@workspace_sources
def run_audit(workspace: Workspace) -> dict:
    """Đọc brief nguồn, sinh fact pack và giữ nguyên quyết định review."""
    output = workspace.output.resolve()
    for source in (workspace.briefs.resolve(), BTC_DIR.resolve()):
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise ValueError("Output phải tách biệt thư mục brief nguồn và dữ liệu BTC")
    paths = sorted(workspace.briefs.glob("SC-*.json"))
    for path in paths:
        ensure_unreviewed_output(workspace, path.stem)
    rows, counts = [], Counter()
    for path in paths:
        source_bytes = path.read_bytes()
        errors = brief_errors(path)
        packs = {}
        try:
            brief = read_json(path)
            packs = build_fact_packs(brief)
            if path.read_bytes() != source_bytes:
                raise ValueError(
                    "Brief đổi trong lúc audit; chạy lại để lấy evidence hiện hành"
                )
        except (OSError, ValueError, KeyError, TypeError) as error:
            errors.append(safe_text(error))
            packs = {}
        findings = [
            dict(item, call_index=index)
            for index, pack in packs.items()
            for item in pack["discrepancies"]
        ]
        blocking = [item for item in findings if item["severity"] == "blocking"]
        for finding in findings:
            counts[finding["code"]] += 1
        for index, pack in packs.items():
            write_json(workspace.packs / f"{path.stem}_c{index}.json", pack)
        rows.append(
            {
                "id": path.stem,
                "calls": len(packs),
                "brief_sha256": hashlib.sha256(source_bytes).hexdigest(),
                "brief_source": str(path.resolve()),
                "state": "blocked" if errors or blocking else "requires_human_review",
                "errors": errors,
                "discrepancies": findings,
                "policy_contexts": {
                    str(i): {
                        "context": pack["policy_context"],
                        "version": pack["policy_facts"].get("policy_version"),
                        "new_order_context": pack.get("transaction_policy", {}).get(
                            "policy_context"
                        ),
                    }
                    for i, pack in packs.items()
                },
                "next_action": (
                    "Sửa nguồn và chạy audit lại."
                    if errors or blocking
                    else f'python -m data_gen --briefs "{workspace.briefs.resolve()}" --output "{output}" check --id {path.stem}'
                ),
            }
        )
    report = {
        "mode": "offline_mock_evidence",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "briefs_dir": str(workspace.briefs.resolve()),
        "source_digest": source_digest(),
        "code_digest": code_digest(),
        "policy_catalog_sha256": hashlib.sha256(
            POLICY_CATALOG.read_bytes()
        ).hexdigest(),
        "briefs": len(rows),
        "calls": sum(row["calls"] for row in rows),
        "blocked": sum(row["state"] == "blocked" for row in rows),
        "requires_human_review": sum(
            row["state"] == "requires_human_review" for row in rows
        ),
        "discrepancy_counts": dict(counts),
        "rows": rows,
        "next_stage": "Reviewer chốt brief nguồn, sau đó sinh scenario/transcript bằng API thật.",
    }
    write_json(workspace.reports / "policy-audit.json", report)
    lines = [
        "# Kiểm tra policy offline",
        "",
        f"{report['briefs']} brief, {report['calls']} fact pack. "
        f"Blocked {report['blocked']}, cần người duyệt {report['requires_human_review']}.",
        "",
        f"Brief nguồn duy nhất tại `{workspace.briefs.resolve()}`. Fact pack là evidence sinh từ mock; sửa brief nguồn rồi chạy audit lại.",
        "",
        "| Brief | Call | Trạng thái | Blocker / discrepancy | Việc tiếp theo |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        notes = row["errors"] + [
            f"call {d['call_index']} {d['severity']} {d['code']} {d['message']}"
            for d in row["discrepancies"]
        ]
        brief_link = Path(
            os.path.relpath(row["brief_source"], workspace.reports)
        ).as_posix()
        cells = [
            f"[{row['id']}](<{brief_link}>)",
            str(row["calls"]),
            row["state"],
            "; ".join(notes) or "Không có discrepancy",
            row["next_action"],
        ]
        lines.append(
            "| "
            + " | ".join(
                safe_text(c).replace("|", "&#124;").replace("\n", " ") for c in cells
            )
            + " |"
        )
    (workspace.reports / "policy-audit.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    return public_view(report)


def main() -> None:
    """Lệnh chủ động sinh evidence từ một thư mục brief nguồn."""
    parser = argparse.ArgumentParser(
        description="Audit policy và dựng fact pack mock offline"
    )
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--run-id", default="generation")
    parser.add_argument("--briefs", type=Path)
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()
    from .config import WORKSPACE_DIR
    root = args.workspace or (WORKSPACE_DIR if args.briefs is None else None)
    workspace = Workspace(output=args.output, root=root, run_id=args.run_id)
    report = run_audit(Workspace(args.briefs or workspace.root / "briefs", args.output, workspace.root, args.run_id))
    print(
        json.dumps(
            {
                key: report[key]
                for key in (
                    "briefs",
                    "calls",
                    "blocked",
                    "requires_human_review",
                    "discrepancy_counts",
                )
            },
            ensure_ascii=True,
        )
    )


if __name__ == "__main__":
    main()
