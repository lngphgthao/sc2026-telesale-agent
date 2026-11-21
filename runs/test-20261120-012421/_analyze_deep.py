# -*- coding: utf-8 -*-
from __future__ import annotations

import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
r = json.loads((ROOT / "report.json").read_text(encoding="utf-8"))
sys = r["system"]
base = r["baseline"]

# TSR deep
tsr = sys["task_success_rate"]
fail = tsr["failures"]
reasons = collections.Counter()
tools = collections.Counter()
scen_calls = collections.defaultdict(list)
hard = collections.Counter()
scen_fail = collections.Counter()
reason_cat = collections.Counter()

for f in fail:
    scen_fail[f["scenario"]] += 1
    scen_calls[f["scenario"]].append(f["call"])
    hc = f.get("hard_case") or "non_hard"
    hard[hc] += 1
    for reason in f.get("reasons", []):
        reasons[reason] += 1
        if "không có tool call" in reason:
            tool = reason.replace("không có tool call ", "").replace(" khớp args_match", "")
            tools[tool] += 1
            reason_cat["missing_tool_args_match"] += 1
        elif "must_say" in reason:
            reason_cat["must_say"] += 1
        elif "handoff" in reason:
            reason_cat["handoff"] += 1
        elif "claim cấm" in reason or "cụm cấm" in reason or "mẫu cấm" in reason:
            reason_cat["forbidden_claim"] += 1
        else:
            reason_cat["other"] += 1

# Scenario fails only once for TSR? Actually TSR is per-scenario: passed 27/97
# Count unique failed scenarios
failed_scen = sorted(scen_fail)
passed_estimate = tsr["total"] - len(failed_scen)
print("TSR passed", tsr["passed"], "total", tsr["total"], "unique_failed_scen", len(failed_scen), "failure_rows", len(fail))
print("reason_cat", reason_cat.most_common())
print("tools", tools.most_common())
print("hard_case failure rows", hard.most_common())

# Pattern: call_1 callback then call_2 order.create
pattern = collections.Counter()
for scen, calls in scen_calls.items():
    key = tuple(sorted(set(calls)))
    # reason mix
    rs = []
    for f in fail:
        if f["scenario"] == scen:
            rs.extend(f["reasons"])
    has_cb = any("schedule.callback" in x for x in rs)
    has_oc = any("order.create" in x for x in rs)
    has_ou = any("order.update" in x for x in rs)
    has_ms = any("must_say" in x for x in rs)
    has_hd = any("handoff" in x for x in rs)
    has_forbid = any(("cấm" in x) for x in rs)
    tag = []
    if has_cb:
        tag.append("miss_callback")
    if has_oc:
        tag.append("miss_order_create")
    if has_ou:
        tag.append("miss_order_update")
    if has_ms:
        tag.append("must_say")
    if has_hd:
        tag.append("handoff")
    if has_forbid:
        tag.append("forbidden")
    pattern["+".join(tag) or "other"] += 1

print("scenario failure patterns", pattern.most_common())

# HR deep
hr = sys["hallucination_rate"]
fields = collections.Counter()
scen = collections.Counter()
deltas = []
for ex in hr["examples"]:
    fields[ex["field"]] += 1
    scen[ex["scenario"]] += 1
    if ex["field"] == "price_vnd" and isinstance(ex.get("claimed"), (int, float)) and isinstance(ex.get("truth"), (int, float)):
        deltas.append(ex["claimed"] - ex["truth"])
print("HR fields", fields.most_common())
print("HR scen top", scen.most_common(25))
print("price delta stats", "n", len(deltas), "neg", sum(1 for d in deltas if d < 0), "pos", sum(1 for d in deltas if d > 0), "median", sorted(deltas)[len(deltas)//2] if deltas else None)

# CCR
ccr = sys["context_carryover_rate"]
print("CCR", ccr)
# compare baseline
print("CCR base", base["context_carryover_rate"])

# RQR
rqr = sys["repeat_question_rate"]
slots = collections.Counter(ex["slot"] for ex in rqr["examples"])
calls = collections.Counter(ex["call"] for ex in rqr["examples"])
scen_r = collections.Counter(ex["scenario"] for ex in rqr["examples"])
print("RQR slots", slots)
print("RQR calls", calls)
print("RQR scen", scen_r.most_common(15))
print("RQR base", base["repeat_question_rate"]["value"], "redundant", base["repeat_question_rate"]["redundant"])

# Guardrails
print("guard", sys["guardrail_violations"])
print("guard base", base["guardrail_violations"]["total"], base["guardrail_violations"]["by_type"])

# Comparison
print("comparison", json.dumps(r.get("comparison"), ensure_ascii=False, indent=2)[:1500])

# Memory
mem = sys.get("memory_checks") or []
verdicts = collections.Counter(m.get("verdict") for m in mem)
miss_keys = collections.Counter()
for m in mem:
    for k, ok in (m.get("found_in_memory_writes") or {}).items():
        if ok is False:
            miss_keys[k] += 1
print("memory verdicts", verdicts)
print("memory miss keys", miss_keys)

# List all failed scenarios for prioritization buckets
out = {
    "tsr_pattern": pattern.most_common(),
    "tsr_tools": tools.most_common(),
    "tsr_reasons": reasons.most_common(),
    "hr_fields": fields.most_common(),
    "hr_scen": scen.most_common(),
    "rqr_slots": slots.most_common(),
    "failed_scenarios": failed_scen,
    "hard_fail_rows": hard.most_common(),
}
(ROOT / "_analysis_deep.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print("wrote deep")
