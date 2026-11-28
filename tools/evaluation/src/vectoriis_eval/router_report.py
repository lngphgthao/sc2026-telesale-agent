"""Misroute rate of the shadow Planner Dispatcher, from a finished run's own artifacts.

The reference label is what the turn really did: the tools it executed. It is a proxy, not a
human annotation, so review the listed mismatches before turning specialized planners on.

    python -X utf8 router_report.py runs/<id>/full.jsonl
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


def label_from_tools(tool_calls: list) -> str | None:
    """None when the executed tools do not decide between planners (lookups only, or none)."""
    for call in tool_calls:
        name, args = call.get("name"), call.get("args") or {}
        if name == "order.create" or (name == "order.update" and args.get("action") == "update_address"):
            return "order"
        if name in {"order.update", "schedule.callback", "handoff.transfer", "privacy.request_deletion"}:
            return "care"
    return None


def report(trace_path: Path) -> dict:
    rows = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    routes = {}
    diagnostics = trace_path.with_suffix(".diagnostics.jsonl")
    for line in diagnostics.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        decision = (event.get("evidence") or {}).get("router_decision")
        if decision:
            routes[event.get("scenario_id"), event.get("call"), event.get("turn")] = decision
    confusion, mismatches, decided = Counter(), [], 0
    for row in rows:
        key = (row["scenario_id"], row["call"], row["turn"])
        decision = routes.get(key)
        if not decision:
            continue
        label = label_from_tools(row.get("tool_calls") or [])
        confusion[f"{decision['planner']}->{label or 'undecided'}"] += 1
        if label:
            decided += 1
            if label != decision["planner"]:
                mismatches.append({"turn": "/".join(map(str, key)), "route": decision["planner"],
                                   "reason": decision.get("reason"), "tools_say": label,
                                   "customer_text": row["customer_text"]})
    return {"routed_turns": len(routes), "decided_turns": decided,
            "misroute_rate_pct": round(100 * len(mismatches) / decided, 1) if decided else None,
            "confusion": dict(confusion), "mismatches": mismatches}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("trace", type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(report(args.trace), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
