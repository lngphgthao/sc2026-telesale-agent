"""Inspect persisted eval responses read-only; never rerun the agent."""
from pathlib import Path
import json
import sys
import argparse
import hashlib
from collections import defaultdict
from datetime import datetime, timezone
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from src.env_files import load_env_files
load_env_files()
import os
import psycopg

url = os.getenv("SC2026_EVAL_DATABASE_URL") or os.getenv("SUPABASE_DATABASE_URL") or os.getenv("DATABASE_URL")
if not url:
    raise SystemExit("No configured database URL")
url = url.replace("postgresql+psycopg://", "postgresql://").replace("postgresql+psycopg2://", "postgresql://")
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--restore", action="store_true")
parser.add_argument("--verify", action="store_true", help="Verify restored files offline and record regenerated report provenance")
args = parser.parse_args()

if args.verify:
    for run_id in ("r0-1127", "r1-1127"):
        directory = ROOT / "runs" / run_id
        report = json.loads((directory / "reference_report.json").read_text(encoding="utf-8"))
        for name in ("full", "baseline"):
            provenance_path = directory / f"{name}.recovery.json"
            provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
            for filename, expected in provenance["files"].items():
                if hashlib.sha256((directory / filename).read_bytes()).hexdigest() != expected:
                    raise ValueError(f"Restored file changed: {filename}")
            trace = [json.loads(line) for line in (directory / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
            if len(trace) != 245 or len({(r['scenario_id'], r['call'], r['turn']) for r in trace}) != 245:
                raise ValueError("Incomplete or duplicate trace")
            provenance["regenerated_report"] = {
                "path": "reference_report.json",
                "sha256": hashlib.sha256((directory / "reference_report.json").read_bytes()).hexdigest(),
                "evaluator": "BTC-cap-nhat-11-2026/eval/reference_eval.py",
                "scenarios": "scenarios-current contains current scenario files selected by recovered scenario IDs, NOT the deleted original golden snapshot",
                "models_rerun": False,
            }
            provenance_path.write_text(json.dumps(provenance, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        system = report["system"]
        if run_id == "r1-1127":
            saved = json.loads((ROOT / "frontend/src/features/chat/data/eval-summary.json").read_text(encoding="utf-8"))
            for block, saved_block in ((system, saved["system"]), (report["baseline"], saved["baseline"])):
                actual = {"rqr": block["repeat_question_rate"]["value"], "ccr": block["context_carryover_rate"]["value"],
                          "tsr": block["task_success_rate"]["value"], "hr": block["hallucination_rate"]["value"],
                          "hr_price": block["hallucination_rate"]["price_promo_only"]["value"]}
                if actual != saved_block:
                    raise ValueError("Recovered round-one metrics differ from saved web summary")
            print("r1: all system/baseline metrics match the saved original web summary")
        print(f"VERIFIED {run_id}: 490 original persisted traces; reports and provenance saved")
    raise SystemExit(0)

with psycopg.connect(url, connect_timeout=15) as connection:
    connection.execute("SET TRANSACTION READ ONLY")
    rows = connection.execute("""
        SELECT s.run_id, s.config, count(*), count(r.response_json),
               count(r.response_json->'eval_trace'), count(r.response_json->'eval_evidence')
        FROM sc2026_eval.scenarios s
        JOIN sc2026_eval.requests r USING(context_id)
        WHERE s.run_id IN ('r0-1127','r1-1127')
        GROUP BY s.run_id,s.config ORDER BY 1,2
    """).fetchall()
    print(json.dumps(rows))
    records = connection.execute("""
        SELECT s.run_id, s.config, s.scenario_id, r.call, r.turn,
               r.state, r.response_json, r.completed_at
        FROM sc2026_eval.scenarios s
        JOIN sc2026_eval.requests r USING(context_id)
        WHERE s.run_id IN ('r0-1127','r1-1127')
        ORDER BY s.run_id,s.config,s.scenario_id,r.call,r.turn
    """).fetchall() if args.restore else []
    connection.rollback()

if not args.restore:
    raise SystemExit(0)

schema = json.loads((ROOT / "BTC-cap-nhat-11-2026/schemas/trace_log.schema.json").read_text(encoding="utf-8"))
validator = Draft202012Validator(schema)
groups = defaultdict(list)
for run_id, config, scenario_id, call, turn, state, response, completed_at in records:
    if state != "succeeded":
        raise ValueError(f"Request not succeeded: {run_id}/{config}/{scenario_id}/{call}/{turn}")
    trace, evidence = response["eval_trace"], response["eval_evidence"]
    validator.validate(trace)
    for key, expected in zip(("run_id", "config", "scenario_id", "call", "turn"), (run_id, config, scenario_id, call, turn)):
        if trace[key] != expected:
            raise ValueError(f"Metadata mismatch: {key}")
    tool_hash = hashlib.sha256(json.dumps(trace["tool_calls"], sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
    reply_hash = hashlib.sha256(json.dumps(response["reply"], sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
    if tool_hash != evidence["tool_calls_sha256"] or reply_hash != evidence["response_text_sha256"]:
        raise ValueError("Persisted tool or reply hash mismatch")
    if not evidence["graph_completed"] or not evidence["tools_match_database"]:
        raise ValueError("Unverified graph/tool execution")
    groups[run_id, config].append((trace, evidence, completed_at))

if len(groups) != 4 or any(len(group) != 245 for group in groups.values()):
    raise ValueError("Expected four complete 245-turn groups")

planned = []
for (run_id, config), group in groups.items():
    directory = ROOT / "runs" / run_id
    name = "full" if config == "full" else "baseline"
    planned.extend([directory / f"{name}.jsonl", directory / f"{name}.diagnostics.jsonl"])
for target in planned:
    if target.exists():
        raise FileExistsError(f"Refusing to overwrite {target}")

recovered_at = datetime.now(timezone.utc).isoformat()
for (run_id, config), group in groups.items():
    directory = ROOT / "runs" / run_id
    directory.mkdir(parents=True, exist_ok=True)
    name = "full" if config == "full" else "baseline"
    trace_path = directory / f"{name}.jsonl"
    diagnostics_path = directory / f"{name}.diagnostics.jsonl"
    with trace_path.open("x", encoding="utf-8", newline="\n") as trace_file, diagnostics_path.open("x", encoding="utf-8", newline="\n") as diagnostic_file:
        for trace, evidence, completed_at in group:
            trace_file.write(json.dumps(trace, ensure_ascii=False, separators=(",", ":")) + "\n")
            diagnostic = {key: trace[key] for key in ("run_id", "config", "scenario_id", "call", "turn")}
            diagnostic.update(category="execution", trace_written=True, evidence=evidence,
                              recovered_from="sc2026_eval.requests.response_json", database_completed_at=completed_at.isoformat())
            diagnostic_file.write(json.dumps(diagnostic, ensure_ascii=False, separators=(",", ":")) + "\n")
    facts = {
        "recovered_at": recovered_at, "source": "Postgres sc2026_eval.requests.response_json",
        "run_id": run_id, "config": config, "turns": len(group),
        "scenarios": len({r[0]["scenario_id"] for r in group}),
        "calls": len({(r[0]["scenario_id"], r[0]["call"]) for r in group}),
        "validation": "All rows pass BTC schema, metadata, persisted tool and response SHA256 checks; graph/tool verification true.",
        "trace": "Original persisted eval_trace objects; JSON formatting/key order and row order may differ from deleted file.",
        "diagnostics": "Reconstructed execution envelopes around original persisted eval_evidence. Runner-only http_seconds/observed_at and post-save response_ready timing unavailable.",
        "not_recovered": ["original .run.json manifest", "backend/console logs", "original golden scenario snapshot", "runner-only diagnostics"],
        "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (trace_path, diagnostics_path)},
    }
    (directory / f"{name}.recovery.json").write_text(json.dumps(facts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"RESTORED {run_id}/{name}: {facts['turns']} turns, {facts['scenarios']} scenarios, {facts['calls']} calls")
