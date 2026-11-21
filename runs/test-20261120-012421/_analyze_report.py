# -*- coding: utf-8 -*-
from __future__ import annotations

import collections
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
r = json.loads((ROOT / "report.json").read_text(encoding="utf-8"))


def summarize_side(side_name: str, side: dict) -> dict:
    out = {"side": side_name}
    for key in [
        "repeat_question_rate",
        "constraint_compliance_rate",
        "task_success_rate",
        "hallucination_rate",
        "hallucination_rate_price_promo",
        "guardrail_violations",
    ]:
        if key in side:
            v = side[key]
            if isinstance(v, dict):
                out[key] = {
                    "value": v.get("value"),
                    "passed": v.get("passed"),
                    "total": v.get("total"),
                    "n_examples": len(v.get("examples") or v.get("failures") or []),
                }
            else:
                out[key] = v
    return out


print("TOP", list(r.keys()))
for side in ("system", "baseline"):
    if side in r:
        print(side, list(r[side].keys()))
        print(json.dumps(summarize_side(side, r[side]), ensure_ascii=False, indent=2))

sys = r["system"]

# CCR failures
ccr = sys.get("constraint_compliance_rate") or {}
print("\n=== CCR ===")
print("value", ccr.get("value"), "passed", ccr.get("passed"), "total", ccr.get("total"))
ccr_fail_reasons = collections.Counter()
ccr_scen = collections.Counter()
ccr_by_constraint = collections.Counter()
for ex in ccr.get("failures") or ccr.get("examples") or []:
    scen = ex.get("scenario")
    ccr_scen[scen] += 1
    for reason in ex.get("reasons") or []:
        ccr_fail_reasons[reason] += 1
    cons = ex.get("constraint") or ex.get("check") or ex.get("type")
    if cons:
        ccr_by_constraint[cons] += 1
print("top reasons", ccr_fail_reasons.most_common(20))
print("top scen", ccr_scen.most_common(20))
print("by constraint", ccr_by_constraint.most_common(20))
if ccr.get("failures"):
    print("sample fail", json.dumps(ccr["failures"][0], ensure_ascii=False)[:500])
elif ccr.get("examples"):
    print("sample ex", json.dumps(ccr["examples"][0], ensure_ascii=False)[:500])

# TSR
tsr = sys.get("task_success_rate") or {}
print("\n=== TSR ===")
print("value", tsr.get("value"), "passed", tsr.get("passed"), "total", tsr.get("total"))
tsr_reasons = collections.Counter()
tsr_scen = collections.Counter()
tsr_tools = collections.Counter()
fail_list = tsr.get("failures") or []
for ex in fail_list:
    tsr_scen[ex.get("scenario")] += 1
    for reason in ex.get("reasons") or []:
        tsr_reasons[reason] += 1
        if "không có tool call" in reason:
            tool = reason.replace("không có tool call ", "").replace(" khớp args_match", "")
            tsr_tools[tool] += 1
print("fail_n", len(fail_list))
print("top reasons", tsr_reasons.most_common(25))
print("tool miss", tsr_tools.most_common())
print("top scen", tsr_scen.most_common(30))
if fail_list:
    print("sample", json.dumps(fail_list[0], ensure_ascii=False)[:600])

# HR
for hr_key in ("hallucination_rate", "hallucination_rate_price_promo"):
    hr = sys.get(hr_key) or {}
    print(f"\n=== {hr_key} ===")
    print("value", hr.get("value"), "n", hr.get("n") or hr.get("total"), "hits", hr.get("hits") or hr.get("hallucinations"))
    reasons = collections.Counter()
    scen = collections.Counter()
    types = collections.Counter()
    for ex in hr.get("examples") or hr.get("failures") or hr.get("items") or []:
        scen[ex.get("scenario")] += 1
        types[ex.get("type") or ex.get("kind") or ex.get("category") or "unknown"] += 1
        for reason in ex.get("reasons") or ([ex.get("reason")] if ex.get("reason") else []):
            if reason:
                reasons[reason] += 1
    print("types", types.most_common())
    print("reasons", reasons.most_common(15))
    print("scen", scen.most_common(20))
    items = hr.get("examples") or hr.get("failures") or hr.get("items") or []
    if items:
        print("sample", json.dumps(items[0], ensure_ascii=False)[:700])

# RQR slots
rqr = sys.get("repeat_question_rate") or {}
print("\n=== RQR ===")
print("value", rqr.get("value"), "redundant", rqr.get("redundant"), "total_q", rqr.get("total_questions"))
slots = collections.Counter()
scen = collections.Counter()
call_turns = collections.Counter()
for ex in rqr.get("examples") or []:
    slots[ex.get("slot")] += 1
    scen[ex.get("scenario")] += 1
    call_turns[ex.get("call")] += 1
print("slots", slots.most_common())
print("calls", call_turns.most_common())
print("scen", scen.most_common(20))

# Guardrails
gv = sys.get("guardrail_violations") or sys.get("guardrails") or {}
print("\n=== GUARDRAILS ===")
print(json.dumps(gv if not isinstance(gv, dict) or len(json.dumps(gv)) < 2000 else {k: (type(v).__name__ if not isinstance(v, (int, float, str, bool)) else v) for k, v in gv.items()}, ensure_ascii=False)[:2000])
if isinstance(gv, dict):
    items = gv.get("examples") or gv.get("failures") or gv.get("items") or []
    g_types = collections.Counter()
    g_scen = collections.Counter()
    for ex in items:
        g_types[ex.get("type") or ex.get("rule") or ex.get("violation") or "unknown"] += 1
        g_scen[ex.get("scenario")] += 1
    print("types", g_types.most_common())
    print("scen", g_scen.most_common())
    if items:
        print("sample", json.dumps(items[0], ensure_ascii=False)[:500])

# Hard cases from report if present
if "hard_cases" in r:
    print("\nreport has hard_cases")
elif "hard_cases" in sys:
    print("\nsystem has hard_cases", list(sys["hard_cases"].keys())[:20])

# Per-scenario success if available
for key in ("per_scenario", "scenarios", "scenario_results"):
    if key in r or key in sys:
        print("found", key)

# Dump compact analysis
analysis = {
    "ccr": {"value": ccr.get("value"), "passed": ccr.get("passed"), "total": ccr.get("total"), "reasons": ccr_fail_reasons.most_common()},
    "tsr": {"value": tsr.get("value"), "passed": tsr.get("passed"), "total": tsr.get("total"), "reasons": tsr_reasons.most_common(), "tools": tsr_tools.most_common(), "scen": tsr_scen.most_common()},
    "rqr_slots": slots.most_common(),
    "rqr_scen": scen.most_common(),
}
(ROOT / "_analysis_metrics.json").write_text(json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8")
print("wrote _analysis_metrics.json")
