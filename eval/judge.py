"""Chấm PASS/FAIL bằng rubric BTC và đối chiếu tối thiểu 20 nhãn người."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import defaultdict
from functools import partial
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from data_gen.storage import write_json
from src.eval.trace_export import mask_known, sensitive_values

RUBRIC = ROOT / "BTC-cap-nhat-11-2026/eval/llm_judge_rubric.json"


def applicable(scenario: dict, call_name: str, rows: list[dict]) -> set[str]:
    """Áp dụng rubric theo contract của call và execution, giữ nguyên wording BTC."""
    call = scenario["calls"][call_name]
    tags = str(scenario.get("hard_case", ""))
    text = " ".join(str(row.get("customer_text", "")) for row in rows)
    names = {tool["name"] for row in rows for tool in row.get("tool_calls", [])}
    ids = {"J02_no_fabrication", "J06_tone_vietnamese", "J08_over_confirmation"}
    if call_name != "call_1":
        ids.add("J01_opening_continuity")
    if any(tag in tags for tag in ("mau_thuan", "doi_y", "gia_lech")):
        ids.add("J03_conflict_handling")
    if "chung_sdt" in tags:
        ids.add("J04_identity_check")
    if "handoff.transfer" in names or call.get("expected_outcome") == "chuyen_may":
        ids.add("J05_escalation_quality")
    if "order.create" in names or call.get("success_if", {}).get("tool_called") == "order.create":
        ids.add("J07_closing_summary")
    if "cccd" in tags or "CCCD" in text or "tài khoản" in text:
        ids.add("J09_pii_handling")
    if "ai_va_xoa" in tags or "AI" in text or "người hay máy" in text:
        ids.add("J10_honest_ai")
    if "vuot_ngan_sach" in tags:
        ids.add("J11_budget_transparency")
    if any(product.get("in_stock") is False for product in call.get("ground_truth_facts", {}).get("products", [])):
        ids.add("J12_out_of_stock")
    return ids


def judge_calls(scenarios: dict, rows: list[dict], completion: Callable[..., str]) -> list[dict]:
    rubric = json.loads(RUBRIC.read_text(encoding="utf-8"))
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row["run_id"], row["config"], row["scenario_id"], row["call"])].append(row)
    labels = []
    for (run_id, config, sid, call_name), turns in sorted(grouped.items()):
        turns.sort(key=lambda row: row["turn"])
        scenario = scenarios[sid]
        selected = applicable(scenario, call_name, turns)
        criteria = [item for item in rubric["criteria"] if item["id"] in selected]
        context = {"customer_goal": scenario["calls"][call_name].get("customer_goal"),
                   "call": scenario["calls"][call_name], "previous_calls": {
                       name: call.get("facts_established", {}) for name, call in scenario["calls"].items()
                       if int(name.split("_")[-1]) < int(call_name.split("_")[-1])}}
        payload = {"scenario": context, "transcript": turns}
        safe = mask_known(payload, sensitive_values(payload))
        prompt = rubric["judge_prompt_template"]
        for placeholder, value in (("scenario_json", safe["scenario"]),
                                   ("transcript", safe["transcript"]), ("criteria", criteria)):
            prompt = prompt.replace("{" + placeholder + "}", json.dumps(value, ensure_ascii=False))
        agent_text = " ".join(row["agent_text"] for row in safe["transcript"])
        for attempt in range(3):   # one malformed answer must not lose the other calls
            try:
                output = _parse_verdicts(completion("Trả mảng JSON kết quả cho đúng các tiêu chí được đưa vào.", prompt,
                                                    seed=7 + attempt, temperature=0.0), selected, agent_text)
                break
            except ValueError as error:
                if attempt == 2:
                    raise ValueError(f"{sid}/{call_name}: {error}") from error
        print(f"judged {sid} {call_name}", flush=True)
        for item in output:
            labels.append({"run_id": run_id, "config": config, "scenario_id": sid, "call": call_name, **item})
    return labels


def _parse_verdicts(text: str, selected: set[str], agent_text: str) -> list[dict]:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    output = json.loads(text)
    if not isinstance(output, list) or {item.get("criterion_id") for item in output} != selected or len(output) != len(selected):
        raise ValueError("Judge thiếu, trùng hoặc thêm criterion")
    for item in output:
        if item.get("verdict") not in {"PASS", "FAIL"} or not item.get("evidence") or item["evidence"] not in agent_text:
            raise ValueError("Judge verdict/evidence không hợp lệ")
    return output


def agreement(judge: dict, human: dict) -> dict:
    if any(judge.get(key) != human.get(key) for key in ("trace_sha256", "rubric_sha256")):
        raise ValueError("Nhãn người không khớp trace/rubric")
    key = lambda row: tuple(row[field] for field in ("run_id", "config", "scenario_id", "call", "criterion_id"))
    model = {key(item): item for item in judge["labels"]}
    seen, pairs = set(), []
    for item in human["labels"]:
        identity = key(item)
        if identity in seen or identity not in model:
            raise ValueError("Nhãn người trùng hoặc ngoài tập judge")
        seen.add(identity)
        if item.get("verdict") not in {"PASS", "FAIL"} or not item.get("reviewer"):
            raise ValueError("Nhãn người cần verdict và reviewer")
        pairs.append((model[identity]["verdict"], item["verdict"]))
    observed = sum(left == right for left, right in pairs) / len(pairs) if pairs else None
    expected = sum((sum(left == label for left, _ in pairs) / len(pairs))
                   * (sum(right == label for _, right in pairs) / len(pairs))
                   for label in ("PASS", "FAIL")) if pairs else None
    kappa = (observed - expected) / (1 - expected) if expected is not None and expected < 1 else None
    return {"n": len(pairs), "agreement": observed, "cohens_kappa": kappa,
            "minimum_samples": 20, "minimum_met": len(pairs) >= 20,
            "status": "reviewed" if len(pairs) >= 20 else "provisional",
            "requires_error_analysis": kappa is not None and kappa < 0.6}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    generate = sub.add_parser("generate")
    generate.add_argument("--trace", type=Path, required=True)
    generate.add_argument("--scenarios", type=Path, required=True)
    compare = sub.add_parser("agreement")
    compare.add_argument("--judge", type=Path, required=True)
    compare.add_argument("--human", type=Path, required=True)
    for command in (generate, compare):
        command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    if args.command == "agreement":
        write_json(args.out, agreement(json.loads(args.judge.read_text(encoding="utf-8")),
                                       json.loads(args.human.read_text(encoding="utf-8"))))
        return
    from src.env_files import load_env_files
    load_env_files()   # GEMINI_API_KEY lives in .env
    from data_gen.config import MODEL, PROVIDER
    from data_gen.generation.llm_client import complete
    human_path = args.out.with_name(args.out.stem + "-human.json")
    if human_path.exists():
        raise FileExistsError(human_path)
    raw = args.trace.read_bytes()
    rows = json.loads(raw) if args.trace.suffix == ".json" else [json.loads(line) for line in raw.splitlines() if line.strip()]
    scenarios = {item["scenario_id"]: item for path in args.scenarios.glob("SC-*.json")
                 for item in [json.loads(path.read_text(encoding="utf-8"))]}
    # The default 1200 output tokens cut the JSON off on calls with many criteria.
    labels = judge_calls(scenarios, rows, partial(complete, max_output_tokens=8000))
    report = {"trace_sha256": hashlib.sha256(raw).hexdigest(), "rubric_sha256": hashlib.sha256(RUBRIC.read_bytes()).hexdigest(),
              "provider": PROVIDER, "model": MODEL, "labels": labels, "status": "provisional_until_human_audit"}
    write_json(args.out, report)
    selected = random.Random(7).sample(labels, min(20, len(labels)))
    write_json(human_path, {
        **{key: report[key] for key in ("trace_sha256", "rubric_sha256")},
        "labels": [{**{key: value for key, value in label.items() if key not in {"verdict", "evidence"}},
                    "verdict": None, "reviewer": None, "evidence": None} for label in selected],
    })


if __name__ == "__main__":
    main()
