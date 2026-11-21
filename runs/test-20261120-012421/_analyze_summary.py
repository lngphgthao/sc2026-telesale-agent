# -*- coding: utf-8 -*-
"""One-off analysis of summary.md / report.json for this run."""
from __future__ import annotations

import collections
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
text = (ROOT / "summary.md").read_text(encoding="utf-8")
report = json.loads((ROOT / "report.json").read_text(encoding="utf-8"))

m = re.search(r"## Hard cases and memory checks\n\n```json\n(\{.*?\})\n```", text, re.S)
hc = json.loads(m.group(1))

reason_sys = collections.Counter()
reason_base = collections.Counter()
scen_sys = collections.Counter()
scen_base = collections.Counter()
hard_rows = []
tool_miss_sys = collections.Counter()
reason_by_hard = collections.defaultdict(collections.Counter)

for name, block in hc["hard_cases"].items():
    sys = block["system"]
    base = block["baseline"]
    hard_rows.append(
        {
            "name": name,
            "sys_passed": sys["passed"],
            "sys_total": sys["total"],
            "sys_value": sys["value"],
            "base_passed": base["passed"],
            "base_total": base["total"],
            "base_value": base["value"],
        }
    )
    for f in sys.get("failures", []):
        scen_sys[f["scenario"]] += 1
        for r in f.get("reasons", []):
            reason_sys[r] += 1
            reason_by_hard[name][r] += 1
            if "không có tool call" in r:
                tool = r.replace("không có tool call ", "").replace(" khớp args_match", "")
                tool_miss_sys[tool] += 1
    for f in base.get("failures", []):
        scen_base[f["scenario"]] += 1
        for r in f.get("reasons", []):
            reason_base[r] += 1

print("=== HARD CASE SCORE (system vs baseline) ===")
for r in sorted(hard_rows, key=lambda x: (x["sys_value"], -x["sys_total"])):
    delta = r["sys_value"] - r["base_value"]
    print(
        f"{r['name']}: sys {r['sys_passed']}/{r['sys_total']} ({r['sys_value']}) "
        f"| base {r['base_passed']}/{r['base_total']} ({r['base_value']}) "
        f"| delta {delta:+.1f}"
    )

print("\n=== TOP FAILURE REASONS (system) ===")
for r, c in reason_sys.most_common(25):
    print(f"{c}\t{r}")

print("\n=== TOOL MISS (system) ===")
for r, c in tool_miss_sys.most_common():
    print(f"{c}\t{r}")

print("\n=== TOP FAIL SCENARIOS (system) ===")
for s, c in scen_sys.most_common(40):
    print(f"{c}\t{s}")

print("\n=== MEMORY ===")
mem = hc.get("memory", {})
print("memory keys:", list(mem.keys())[:20])
for k, v in mem.items():
    if isinstance(v, dict) and "system" in v:
        sys = v["system"]
        base = v.get("baseline", {})
        print(
            f"{k}: system_ok={sys.get('passed', sys.get('ok', sys))} "
            f"baseline={base.get('passed', base.get('ok', base))}"
        )
    elif isinstance(v, dict):
        # per-scenario memory checks
        pass

# Flatten per-scenario memory if structure is that
if isinstance(mem, dict):
    write_miss = []
    no_writes = []
    for sid, entry in mem.items():
        if not isinstance(entry, dict):
            continue
        if "system" in entry and isinstance(entry["system"], dict):
            s = entry["system"]
            if s.get("has_memory_writes") is False:
                no_writes.append(("system", sid))
            found = s.get("found_in_memory_writes") or {}
            missing = [k for k, ok in found.items() if not ok]
            if missing:
                write_miss.append(("system", sid, missing))
        if "baseline" in entry and isinstance(entry["baseline"], dict):
            s = entry["baseline"]
            if s.get("has_memory_writes") is False:
                no_writes.append(("baseline", sid))
            found = s.get("found_in_memory_writes") or {}
            missing = [k for k, ok in found.items() if not ok]
            if missing:
                write_miss.append(("baseline", sid, missing))
    print("no_memory_writes:", no_writes)
    print("memory_field_miss_count:", len(write_miss))
    for item in write_miss[:30]:
        print(" miss", item)

print("\n=== REPORT TOP ===")
print(list(report.keys())[:40])

# Probe common metric locations
for key in [
    "metrics",
    "summary",
    "results",
    "scenarios",
    "system",
    "full",
    "baseline",
    "per_scenario",
    "guardrails",
    "hallucinations",
]:
    if key in report:
        v = report[key]
        print(key, type(v).__name__, (list(v.keys())[:12] if isinstance(v, dict) else len(v) if isinstance(v, list) else v))


def walk_find(obj, needle, path=""):
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{path}.{k}" if path else k
            if needle in str(k).lower():
                hits.append((p, type(v).__name__))
            if isinstance(v, (dict, list)) and len(path.split(".")) < 4:
                hits.extend(walk_find(v, needle, p))
    elif isinstance(obj, list) and obj and isinstance(obj[0], (dict, list)):
        hits.extend(walk_find(obj[0], needle, path + "[0]"))
    return hits


for needle in ["ccr", "tsr", "rqr", "hallucin", "guard", "scenario", "fail"]:
    hits = walk_find(report, needle)
    if hits:
        print(f"find({needle}):", hits[:15])

out = {
    "hard_rows": hard_rows,
    "reason_sys": reason_sys.most_common(),
    "tool_miss_sys": tool_miss_sys.most_common(),
    "scen_sys": scen_sys.most_common(),
    "reason_by_hard": {k: v.most_common() for k, v in reason_by_hard.items()},
}
(ROOT / "_analysis_out.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print("\nWrote _analysis_out.json")
