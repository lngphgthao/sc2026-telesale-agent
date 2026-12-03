"""Separate gap regressions and fixed-cohort round comparisons."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import re

from .store import ROOT, TOPICS as TOPIC_SET, TRACKS, GapStore, atomic_json, track


def read_trace(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def check_regression(case, rows):
    # Assertions inspect only actual agent text, not tool args/expected answers.
    text = " ".join(str(r.get("agent_text", "")) for r in rows)
    checks = case["checks"]
    failures = []
    if not rows:
        failures.append("No actual agent execution supplied")
    for pattern in checks.get("required_patterns", []):
        if not re.search(pattern, text, re.I):
            failures.append("Missing required pattern: " + pattern)
    for pattern in checks.get("forbidden_patterns", []):
        if re.search(pattern, text, re.I):
            failures.append("Forbidden pattern: " + pattern)
    retrieved = any(section.get("id") == case["gap_id"]
                    for r in rows for tool in r.get("tool_calls", [])
                    if tool.get("name") == "policy.lookup"
                    for section in (tool.get("result") or {}).get("sections", []))
    if not retrieved:
        failures.append("No actual policy.lookup result cites the approved gap")
    return {"passed": not failures, "failures": failures, "gap_source_retrieved": retrieved,
            "grading": "reviewer regex + actual retrieval evidence; semantic review still required"}


def compare_rounds(scenarios_dir, before_path, after_path, before_manifest, after_manifest):
    spec = importlib.util.spec_from_file_location("gap_official", ROOT / "reference/eval/reference_eval.py")
    official = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(official)
    scenarios = official.load_scenarios(str(scenarios_dir))
    before, after = read_trace(before_path), read_trace(after_path)
    files = sorted(Path(scenarios_dir).rglob("*.json"))
    digest = hashlib.sha256(b"".join(p.relative_to(scenarios_dir).as_posix().encode() + p.read_bytes() for p in files)).hexdigest()
    expected = {(sid, call, i) for sid, s in scenarios.items() for call, c in s["calls"].items()
                for i in range(1, len(c.get("customer_turns", c.get("customer_turns_asr", []))) + 1)}
    def grouped(rows):
        found = {}
        for row in rows:
            key = row["scenario_id"], row["call"], row["turn"]
            if key in found:
                raise ValueError("Duplicate logical turn")
            found[key] = row
        if set(found) != expected:
            raise ValueError("Round traces must cover exactly the unchanged golden set")
        group = {}
        for key in sorted(found):
            group.setdefault(key[:2], []).append(found[key])
        return group
    left, right = grouped(before), grouped(after)
    if {r.get("config") for r in before} != {r.get("config") for r in after}:
        raise ValueError("Rounds must use the same full/baseline configuration")
    for key in expected:
        sid, call, turn = key
        if left[sid, call][turn-1].get("customer_text") != right[sid, call][turn-1].get("customer_text"):
            raise ValueError("Customer inputs changed across rounds")
    for manifest in (before_manifest, after_manifest):
        if not manifest.get("backend") or not manifest.get("scenarios"):
            raise ValueError("Actual runner manifests are required")
        if manifest.get("status") != "completed":
            raise ValueError("Round execution is incomplete; inspect the runner manifest")
        if not manifest["backend"].get("knowledge_gap_sha256"):
            raise ValueError("Supplement snapshot was not recorded by the backend")
    hashes = {json.loads(p.read_text(encoding="utf-8"))["scenario_id"]: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in files if not p.name.startswith("_")}
    cohort = lambda m: {x["scenario_id"]: x.get("scenario_sha256") for x in m["scenarios"]}
    if cohort(before_manifest) != cohort(after_manifest) or set(cohort(before_manifest)) != set(scenarios):
        raise ValueError("Golden cohort or scenario hashes changed")
    if cohort(before_manifest) != hashes:
        raise ValueError("Golden files differ from the files actually executed")
    if before_manifest.get("options", {}).get("stream", False) != after_manifest.get("options", {}).get("stream", False):
        raise ValueError("Streaming configuration changed between rounds")
    for key in ("models", "execution", "application_sha256", "reference_runtime_sha256"):
        if not before_manifest["backend"].get(key) or before_manifest["backend"][key] != after_manifest["backend"].get(key):
            raise ValueError("Unverified or changed model/code/base reference configuration: " + key)
    changes = []
    for sid, scenario in scenarios.items():
        for call, call_spec in scenario["calls"].items():
            old, old_reasons = official.check_call(call_spec, left[sid, call])
            new, new_reasons = official.check_call(call_spec, right[sid, call])
            if old != new:
                changes.append({"scenario": sid, "call": call, "before": old, "after": new,
                                "before_reasons": old_reasons, "after_reasons": new_reasons})
    return {"golden_sha256": digest, "before": official.evaluate(scenarios, left),
            "after": official.evaluate(scenarios, right), "changed_cases": changes,
            "regressions": [c for c in changes if c["before"] is True and c["after"] is False],
            "knowledge_before": before_manifest["backend"].get("knowledge_gap_sha256"),
            "knowledge_after": after_manifest["backend"].get("knowledge_gap_sha256"),
            "new_gap_cases_in_golden_denominator": False,
            "qualification": "Official heuristic metrics; inspect extraction and changed cases manually"}


def export_scenario(case, directory):
    """Agent input contains only the masked question; grading data remains separate."""
    scenario = {"scenario_id": case["gap_id"], "customer_phone": "0900000000", "customer_name": "Gap Test",
                "calls": {"call_1": {"customer_turns": [case["question"]],
                                     "success_if": {"tool_called": "policy.lookup", "args_match": {"topic": case["topic"]}}}}}
    path = Path(directory) / f"{case['gap_id']}.json"
    atomic_json(path, scenario)
    return path


def ledger_report(gaps):
    """Honest state of the loop: where the backlog belongs, who reviewed, what verification showed.

    ``open`` alone overstates the knowledge backlog: most gaps are planner or tool defects that no
    supplement can close. Reviews typed on the command line are counted apart from signed-in staff
    reviews, and reviews written before reviewer_kind existed are ``unattributed``."""
    by_track = {name: {} for name in TRACKS}
    reviews = {"staff": 0, "cli": 0, "unattributed": 0}
    verification = {"runs": 0, "passed": 0, "non_discriminating": 0}
    for gap in gaps:
        bucket = by_track[track(gap["kind"], gap["topic"])]
        bucket[gap["status"]] = bucket.get(gap["status"], 0) + 1
        review = gap.get("review") or {}
        if gap["status"] in {"approved", "applied", "verified", "rejected"} and review:
            kind = review.get("reviewer_kind")
            reviews[kind if kind in reviews else "unattributed"] += 1
        for item in gap.get("feedback") or []:
            if item.get("source") != "evaluator":
                continue
            payload = item.get("payload")
            payload = json.loads(payload) if isinstance(payload, str) else payload or {}
            if "before_abstained" not in payload:
                continue
            verification["runs"] += 1
            verification["passed"] += bool(payload.get("passed"))
            # Already answered without the supplement: the case cannot show that the supplement helped.
            verification["non_discriminating"] += bool(
                payload.get("before_already_met_answer_checks") or not payload.get("before_abstained"))
    return {"total": len(gaps), "by_track": by_track,
            "open_knowledge_gaps": by_track["knowledge"].get("open", 0),
            "reviews": reviews, "verification": verification,
            "note": "Only knowledge-track gaps can be closed by a supplement. A staff review is a signed-in "
                    "account forwarded by the web proxy; cli and unattributed reviews are not proof of human review."}


# The lookup a planner-track gap shows was skipped, by the lookup kind that recorded it.
EXPECTED_TOOL = {"order": "order.status", "price": "pricing.get_quote", "stock": "inventory.check",
                 "policy": "policy.lookup", "catalog": "catalog.search"}


def planner_cases(gaps):
    """Planner-track gaps as regression cases: the question and the lookup the reply needed.

    A supplement cannot close these; a planner prompt or tool-gate change is checked against them.
    Most observed first, so a fix starts with the questions customers repeat."""
    cases = []
    for gap in gaps:
        if track(gap["kind"], gap["topic"]) != "planner" or gap["status"] == "rejected":
            continue
        topic = gap["topic"]
        cases.append({"gap_id": gap["id"], "question": gap["question"], "topic": topic,
                      "expected_tool": EXPECTED_TOOL.get(topic, "policy.lookup" if topic in TOPIC_SET else None),
                      "observations": len(gap.get("observations") or []),
                      "grader": "the turn must call expected_tool before replying; reply wording is not graded"})
    return sorted(cases, key=lambda case: (-case["observations"], case["topic"], case["gap_id"]))
