"""Execute scripted customer turns through the real /api/chat service and collect traces."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from src.eval.trace_export import append_trace, mask, prepare_trace


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_scenario(path: Path, reference_date: date) -> dict:
    source = json.loads(path.read_text(encoding="utf-8"))
    for key in ("scenario_id", "customer_phone", "customer_name", "calls"):
        if not source.get(key):
            raise ValueError(f"Missing required scenario field: {key}")
    if not isinstance(source["calls"], dict) or not source["calls"]:
        raise ValueError("calls must be a nonempty object")
    names = sorted(source["calls"], key=lambda key: int(key[5:]) if key in {"call_1", "call_2", "call_3"} else 999)
    if names != [f"call_{number}" for number in range(1, len(names) + 1)] or len(names) > 3:
        raise ValueError("Calls must be contiguous call_1 through call_3")
    calls = []
    previous = reference_date
    channels = []
    for name in names:
        call = source["calls"][name]
        if not isinstance(call, dict):
            raise ValueError(f"{name}: call must be an object")
        if call.get("seed_history"):
            raise ValueError(f"{name}: explicit seed_history has no defined item schema in this checkout; cannot safely inject it. Reference CRM histories are cloned automatically")
        has_asr = "customer_turns_asr" in call
        turns = call.get("customer_turns_asr") if has_asr else call.get("customer_turns")
        mode = call.get("input_mode", "asr_transcript" if has_asr else "clean")
        if mode not in {"clean", "asr_transcript", "chat_teencode"} or (has_asr and mode == "clean") or (not has_asr and mode != "clean"):
            raise ValueError(f"{name}: inconsistent input_mode/customer_turns_asr")
        if not isinstance(turns, list) or not turns or any(not isinstance(item, str) or not item.strip() for item in turns):
            raise ValueError(f"{name}: no complete customer-turn script. The simulator spec requires an outline; no simulator is implemented for missing dialogue")
        if has_asr and isinstance(call.get("customer_turns"), list) and len(turns) != len(call["customer_turns"]):
            raise ValueError(f"{name}: ASR and clean turn counts differ")
        days = call.get("days_later", 0)
        if not isinstance(days, int) or isinstance(days, bool) or days < 0:
            raise ValueError(f"{name}: days_later must be a nonnegative integer")
        current = date.fromisoformat(call["call_date"]) if call.get("call_date") else previous + timedelta(days=days)
        if calls and current < previous:
            raise ValueError(f"{name}: call_date precedes the previous call")
        previous = current
        channel = call.get("channel", "hotline")
        if channel not in {"hotline", "web_chat", "chat_fanpage", "zalo_oa"}:
            raise ValueError(f"{name}: unsupported channel {channel!r}")
        channel_identity = call.get("channel_identity")
        if channel_identity is not None and not isinstance(channel_identity, str):
            raise ValueError(f"{name}: channel_identity must be a string")
        if channel_identity and channel in {"chat_fanpage", "zalo_oa"}:
            channels.append({"key": "fb_id" if channel == "chat_fanpage" else "zalo_id", "value": channel_identity})
        calls.append({"call": name, "call_date": current.isoformat(), "channel": channel,
                      "channel_identity": channel_identity, "turns": list(turns), "input_mode": mode,
                      "memory_expected": "memory_expectation" in call})
    # This allowlist is the entire scenario information sent to the application.
    # Grading fields remain in source files and are never passed to the agent.
    return {"scenario_id": source["scenario_id"], "calls": calls,
            "identity": {"phone": source["customer_phone"], "name": source["customer_name"],
                         "honorific": source.get("honorific"), "channels": channels}}


class BackendTurnError(RuntimeError):
    def __init__(self, event):
        self.details = mask(event)
        super().__init__("Stream failed: " + str(event.get("code") or event.get("error")))


class Backend:
    def __init__(self, url: str, token: str, timeout: float, retries: int):
        parsed = httpx.URL(url)
        if parsed.username or parsed.password:
            raise ValueError("Backend URL must not contain credentials; use SC2026_EVAL_TOKEN")
        if parsed.scheme != "https" and parsed.host not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Remote evaluation backends require HTTPS")
        self.client = httpx.Client(base_url=url.rstrip("/"), timeout=timeout,
                                   headers={"X-SC2026-Eval-Token": token},
                                   trust_env=parsed.host not in {"localhost", "127.0.0.1", "::1"})
        self.timeout, self.retries = timeout, retries

    def request(self, method: str, path: str, payload=None) -> dict:
        deadline = time.monotonic() + self.timeout * (self.retries + 1)
        failures = 0
        while True:
            try:
                response = self.client.request(method, path, json=payload)
            except httpx.TransportError as error:
                failures += 1
                if failures > self.retries or time.monotonic() >= deadline:
                    raise RuntimeError(f"Transport failed; logical turn must not be rerun with a new run ID: {type(error).__name__}") from error
                time.sleep(min(2, max(0, deadline - time.monotonic())))
                continue
            if response.status_code == 409:
                try:
                    detail = response.json().get("detail", {})
                except ValueError:
                    detail = {}
                if isinstance(detail, dict) and detail.get("state") == "running" and time.monotonic() < deadline:
                    print("  waiting for the already-running logical turn; graph will not be replayed", flush=True)
                    time.sleep(2)
                    continue
            if response.is_error:
                raise RuntimeError(f"Backend {response.status_code}: {mask(response.text)[:1200]}")
            if response.headers.get("content-type", "").startswith("text/event-stream"):
                final = None
                fragments = []
                for line in response.text.splitlines():
                    if not line.startswith("data:"):
                        continue
                    event = json.loads(line[5:].strip())
                    if event.get("error"):
                        raise BackendTurnError(event)
                    if event.get("type") == "delta":
                        fragments.append(event["text"])
                    if event.get("type") == "response":
                        final = event
                if final is None:
                    raise RuntimeError("Stream ended without a completed agent response")
                if fragments and "".join(fragments) != final.get("reply"):
                    raise ValueError("Streamed answer differs from final agent response")
                return final
            return response.json()

    def close(self):
        self.client.close()


def retry_key(run_id: str, config: str, scenario_id: str, call: str, turn: int) -> str:
    logical = f"{run_id}:{config}:{scenario_id}:{call}:{turn}".encode()
    return "R" + base64.urlsafe_b64encode(hashlib.sha256(logical).digest()[:16]).decode().rstrip("=")


def verify_response(response: dict, metadata: dict, message: str) -> tuple[dict, dict]:
    row = response.get("eval_trace")
    evidence = response.get("eval_evidence")
    if not isinstance(row, dict) or not isinstance(evidence, dict):
        raise ValueError("Backend did not provide trace/evidence from its graph invocation")
    for key in ("run_id", "config", "scenario_id", "call", "turn"):
        if row.get(key) != metadata[key]:
            raise ValueError(f"Trace metadata mismatch: {key}")
    if evidence.get("customer_input_sha256") != digest(message) or evidence.get("response_text_sha256") != digest(response.get("reply")):
        raise ValueError("Trace evidence does not match the actual HTTP request/response")
    if evidence.get("tool_calls_sha256") != digest(row.get("tool_calls")) or evidence.get("executed_tool_count") != len(row.get("tool_calls", [])):
        raise ValueError("Trace does not match observed tool executions")
    if not evidence.get("graph_completed") or not evidence.get("tools_match_database"):
        raise ValueError("Graph/tool execution could not be verified against backend persistence")
    return prepare_trace(row, memory_expected=bool(metadata.get("memory_expectation"))), evidence


def write_report(path: Path, report: dict | list) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(mask(report), ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def run(args) -> int:
    args.out = args.out.resolve()
    if args.out.suffix.lower() not in {".json", ".jsonl"}:
        raise ValueError("--out must use .json or .jsonl")
    args.out = args.out.with_suffix(".jsonl")
    readable_path = args.out.with_suffix(".json")
    report_path = args.out.with_suffix(".run.json")
    evidence_path = args.out.with_suffix(".evidence.json")
    output_paths = (args.out, readable_path, report_path, evidence_path, args.out.with_suffix(".evidence.jsonl"))
    collected_evidence = []
    args.out.parent.mkdir(parents=True, exist_ok=True)
    lock_path = args.out.with_suffix(args.out.suffix + ".lock")
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    backend = None
    started = time.perf_counter()
    report = {"run_id": args.run_id, "config": args.config, "started_at": utcnow(),
              "trace_path": str(args.out), "readable_trace_path": str(readable_path),
              "evidence_path": str(evidence_path), "status": "initializing",
              "scenarios": [], "successful_turns": 0, "failed_turns": 0, "unexecuted_turns": 0, "completed_agent_turns": 0,
              "qualified_for_metrics": False, "verification_failed_turns": 0,
              "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "options": {"timeout": args.timeout, "transport_retries": args.transport_retries,
                          "stream": bool(getattr(args, "stream", False)),
                          "selected_scenarios": args.scenario, "scenarios_path": str(args.scenarios.resolve())}}
    try:
        existing = [str(path) for path in output_paths if path.exists()]
        if existing and not args.overwrite:
            raise FileExistsError("Outputs exist; use --overwrite: " + ", ".join(existing))
        if args.overwrite:
            for path in output_paths:
                if path.exists():
                    path.unlink()
        reference_date = date.fromisoformat(json.loads((ROOT / "data/catalog/products.json").read_text(encoding="utf-8"))["reference_date"])
        paths = sorted(args.scenarios.rglob("*.json"))
        selected = set(args.scenario or [])
        found = set()
        seen_ids = set()
        plans = []
        for path in paths:
            if path.name.startswith("_"):
                continue
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                sid = raw.get("scenario_id", path.stem)
                if not isinstance(sid, str) or not sid:
                    raise ValueError("scenario_id must be a nonempty string")
            except (ValueError, AttributeError):
                if selected and path.stem not in selected:
                    continue
                report["scenarios"].append({"scenario_id": path.stem, "status": "invalid", "calls": [],
                                            "planned_turns": 0, "error": "Invalid scenario JSON/object"})
                found.add(path.stem)
                continue
            if selected and sid not in selected:
                continue
            found.add(sid)
            entry = {"scenario_id": sid, "status": "pending", "calls": [], "planned_turns": 0,
                     "scenario_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            report["scenarios"].append(entry)
            try:
                if sid in seen_ids:
                    raise ValueError("Duplicate scenario_id")
                seen_ids.add(sid)
                plan = load_scenario(path, reference_date)
                entry["planned_turns"] = sum(len(call["turns"]) for call in plan["calls"])
                entry["planned_calls"] = [call["call"] for call in plan["calls"]]
                plans.append((plan, entry))
            except Exception as error:
                entry.update(status="invalid", error=f"{type(error).__name__}: {error}")
        if selected - found:
            raise ValueError(f"Scenarios not found: {sorted(selected - found)}")
        if not report["scenarios"]:
            raise ValueError("No scenario JSON files selected")
        settings = dotenv_values(args.env_file) if args.env_file.is_file() else {}
        token = os.getenv("SC2026_EVAL_TOKEN") or settings.get("SC2026_EVAL_TOKEN")
        url = args.backend or os.getenv("SC2026_EVAL_BACKEND_URL") or settings.get("SC2026_EVAL_BACKEND_URL") or "http://127.0.0.1:8000"
        report["backend_url"] = str(httpx.URL(url).copy_with(username=None, password=None))
        write_report(report_path, report)
        if not token:
            raise RuntimeError("Evaluation storage is not initialized. Run eval/setup_test_database.py using the existing .env, then restart the application backend on port 8000")
        backend = Backend(url, token, args.timeout, args.transport_retries)
        status = backend.request("GET", "/api/eval/status")
        if status.get("protocol") != 1 or not status.get("isolated_storage") or not all(status.get("capabilities", {}).get(key) for key in ("full_graph", "baseline_memory_gate", "at_most_once_turns", "trace_from_same_execution")):
            raise RuntimeError("Backend does not meet the isolated evaluation protocol")
        report["backend"] = status
        from src.eval.environment import reference_digest
        if status.get("environment", {}).get("reference_sha256") != reference_digest():
            raise RuntimeError("Test database reference data does not match this checkout")
        report["paired_configuration_verified"] = False
        if args.compare_to:
            previous = json.loads(args.compare_to.read_text(encoding="utf-8"))
            cohort = lambda report: {entry["scenario_id"]: entry.get("scenario_sha256") for entry in report.get("scenarios", [])}
            if cohort(previous) != cohort(report):
                raise ValueError("Paired runs must use the same scenario set and unchanged scenario files")
            if bool(previous.get("options", {}).get("stream", False)) != bool(getattr(args, "stream", False)):
                raise ValueError("Paired runs must use the same streaming mode")
            prior_backend = previous.get("backend") or {}
            for key in ("models", "application_sha256", "execution"):
                if prior_backend.get(key) != status.get(key):
                    raise RuntimeError(f"Paired run uses a different {key}")
            if prior_backend.get("environment", {}).get("reference_sha256") != status["environment"]["reference_sha256"]:
                raise RuntimeError("Paired run uses a different reference snapshot")
            if previous.get("config") == args.config:
                raise ValueError("--compare-to must point to the other configuration")
            report["paired_configuration_verified"] = True
        try:
            report["code_revision"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.CalledProcessError):
            report["code_revision"] = None
        report["status"] = "running"
        write_report(report_path, report)
        for plan, entry in plans:
            sid = plan["scenario_id"]
            print(f"[{sid}] starting {len(plan['calls'])} calls", flush=True)
            entry["status"] = "running"
            completed = 0
            attempted_turns = 0
            previous_session = None
            previous_customer = None
            try:
                registration = backend.request("POST", "/api/eval/scenarios", {
                    "run_id": args.run_id, "config": args.config, "scenario_id": sid, "identity": plan["identity"]})
                context_id = registration["context_id"]
                for call in plan["calls"]:
                    call_report = {key: call[key] for key in ("call", "call_date", "channel", "input_mode")}
                    call_report.update(turns=[], status="running")
                    entry["calls"].append(call_report)
                    registration = backend.request("POST", "/api/eval/calls", {
                        "context_id": context_id, **{key: call[key] for key in ("call", "call_date", "channel", "channel_identity")}})
                    session_id = registration["session_id"]
                    if session_id == previous_session:
                        raise ValueError("A new call reused the previous session")
                    call_report["session_id"] = session_id
                    for number, message in enumerate(call["turns"], 1):
                        metadata = {"run_id": args.run_id, "config": args.config, "scenario_id": sid,
                                    "call": call["call"], "turn": number, "customer_input_mode": call["input_mode"],
                                    "memory_expectation": call["memory_expected"]}
                        print(f"  {sid}/{call['call']}/turn{number} session={session_id}", flush=True)
                        report["current_turn"] = {key: metadata[key] for key in ("scenario_id", "call", "turn")}
                        write_report(report_path, report)
                        turn_started = time.perf_counter()
                        attempted_turns += 1
                        response = backend.request("POST", "/api/chat", {
                            "customer_id": "anonymous", "session_id": session_id, "message": message,
                            "channel": call["channel"], "eval_context_id": context_id, "eval_metadata": metadata,
                            "retry_key": retry_key(args.run_id, args.config, sid, call["call"], number),
                            "session_ended": number == len(call["turns"]), "stream": bool(getattr(args, "stream", False))})
                        row, evidence = verify_response(response, metadata, message)
                        append_trace(row, path=str(args.out), memory_expected=call["memory_expected"])
                        collected_evidence.append({**{key: metadata[key] for key in ("run_id", "config", "scenario_id", "call", "turn")}, **evidence})
                        write_report(evidence_path, collected_evidence)
                        completed += 1
                        report["completed_agent_turns"] += 1
                        checks = []
                        if number == 1:
                            prior_loaded = set(evidence["prior_episode_session_ids"]) | set(evidence["profile_source_session_ids"])
                            if previous_session and args.config == "full" and previous_session not in prior_loaded:
                                checks.append("Previous call memory was not loaded")
                            if args.config == "baseline_no_memory" and (prior_loaded or evidence["profile_fact_keys"]):
                                checks.append("Baseline loaded cross-session memory")
                            if previous_customer and evidence["customer_fingerprint"] != previous_customer:
                                checks.append("Resolved customer changed between calls")
                            previous_customer = evidence["customer_fingerprint"]
                        if evidence.get("infrastructure_errors"):
                            checks.append("Infrastructure/tool failures: " + ", ".join(evidence["infrastructure_errors"]))
                        if number == len(call["turns"]) and not evidence.get("finalized"):
                            checks.append("Session was not finalized")
                        if number < len(call["turns"]) and evidence.get("finalized"):
                            checks.append("Agent finalized the session before the customer script ended")
                        turn_report = {"turn": number, "total_ms": row["latency"]["total_ms"],
                                       "wall_seconds": round(time.perf_counter() - turn_started, 3),
                                       "tool_count": len(row["tool_calls"]), "verification_errors": checks}
                        call_report["turns"].append(turn_report)
                        print(f"    completed in {turn_report['wall_seconds']:.3f}s; backend={turn_report['total_ms']}ms; tools={turn_report['tool_count']}", flush=True)
                        if checks:
                            report["verification_failed_turns"] += 1
                            report["failed_turns"] += 1
                            raise ValueError("; ".join(checks))
                        report["successful_turns"] += 1
                        write_report(report_path, report)
                    call_report["status"] = "completed"
                    previous_session = session_id
                entry["status"] = "completed"
            except Exception as error:
                entry.update(status="failed", error=f"{type(error).__name__}: {mask(str(error))}")
                if getattr(error, "details", None):
                    entry["error_details"] = error.details
                print(f"  ERROR {sid}: {entry['error']}", file=sys.stderr, flush=True)
                report["failed_turns"] += int(attempted_turns > completed)
                remaining = max(0, entry["planned_turns"] - attempted_turns)
                report["unexecuted_turns"] += remaining
                entry["unexecuted_turns"] = remaining
                if entry["calls"] and entry["calls"][-1]["status"] == "running":
                    entry["calls"][-1].update(status="failed", error=entry["error"])
            write_report(report_path, report)
        report["status"] = "completed" if all(item["status"] == "completed" for item in report["scenarios"]) else "incomplete"
        report["qualified_for_metrics"] = report["status"] == "completed" and bool(status.get("extractor", {}).get("metric_ready"))
        if not report["qualified_for_metrics"]:
            report["qualification_notes"] = ["Read scenario errors and backend.extractor limitations before reporting official metrics"]
        return (0 if report["qualified_for_metrics"] else 3) if report["status"] == "completed" else 2
    except KeyboardInterrupt:
        report.update(status="interrupted", error="Runner interrupted; outstanding server requests remain indeterminate and must not be replayed with a new identity")
        for entry in report["scenarios"]:
            if entry["status"] in {"pending", "running"}:
                entry.update(status="interrupted", error=report["error"])
        return 130
    except FileExistsError:
        # Do not replace any existing artifacts when --overwrite was omitted.
        raise
    except Exception as error:
        report.update(status="blocked", error=f"{type(error).__name__}: {mask(str(error))}")
        for entry in report["scenarios"]:
            if entry["status"] == "pending":
                entry["status"] = "blocked"
                entry["error"] = report["error"]
                report["unexecuted_turns"] += entry["planned_turns"]
        print(report["error"], file=sys.stderr)
        return 2
    finally:
        if backend:
            backend.close()
        if report["status"] != "initializing":
            report["finished_at"] = utcnow()
            report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
            report["trace_created"] = args.out.is_file()
            report["scenario_counts"] = {key: sum(item["status"] == key for item in report["scenarios"])
                                          for key in ("completed", "failed", "invalid", "blocked", "interrupted")}
            write_report(report_path, report)
            print(f"Run report: {report_path}", flush=True)
            if readable_path.is_file():
                print(f"Readable trace: {readable_path}", flush=True)
        os.close(lock_fd)
        lock_path.unlink()


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--config", choices=("full", "baseline_no_memory"), required=True)
    parser.add_argument("--out", type=Path, required=True, help="Readable .json trace; a matching .jsonl is retained for the official evaluator")
    parser.add_argument("--scenario", action="append", help="Run only this scenario_id; repeat to select several")
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:8])
    parser.add_argument("--backend", help="Application backend URL (default: http://127.0.0.1:8000)")
    parser.add_argument("--compare-to", type=Path, help="Other configuration's .run.json; verify identical model, code and reference snapshot")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env.eval")
    parser.add_argument("--timeout", type=float, default=240)
    parser.add_argument("--transport-retries", type=int, default=2)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--stream", action="store_true", help="Collect verified answer segments over the production SSE path")
    args = parser.parse_args(argv)
    if args.timeout <= 0 or args.transport_retries < 0:
        parser.error("timeout must be positive and transport-retries must be nonnegative")
    try:
        return run(args)
    except (FileExistsError, OSError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
