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
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from src.eval.trace_export import append_trace, mask, prepare_trace, mask_known
from check_dataset import load_scenario, inspect_dataset


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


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
        headers = {"X-SC2026-Eval-Token": token}
        internal = os.getenv("BACKEND_INTERNAL_TOKEN", "").strip()
        if internal:
            headers["X-Internal-Token"] = internal
        self.client = httpx.Client(base_url=url.rstrip("/"), timeout=timeout,
                                   headers=headers,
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
                        raise BackendTurnError({**event, "received_agent_prefix": "".join(fragments)})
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


def continuity_errors(evidence, previous_session, previous_customer, config):
    loaded = set(evidence.get("prior_episode_session_ids") or []) | set(evidence.get("profile_source_session_ids") or [])
    identity = evidence.get("identity_resolution") or {}
    resolved = identity.get("status") == "resolved" and bool(evidence.get("customer_fingerprint"))
    different_caller = resolved and previous_customer is not None and previous_customer != evidence["customer_fingerprint"]
    errors = []
    if previous_session and previous_customer is not None and resolved and config == "full" and not different_caller and previous_session not in loaded:
        errors.append("Previous call memory was not loaded")
    if previous_session and different_caller and previous_session in loaded:
        errors.append("Loaded another caller's memory on a shared phone")
    if config == "baseline_no_memory" and (loaded or evidence.get("profile_fact_keys")):
        errors.append("Baseline loaded cross-session memory")
    return errors


def write_report(path: Path, report: dict | list) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(mask(report), ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def append_diagnostic(path, event, pii_values=()):
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(mask_known({"observed_at": utcnow(), **event}, pii_values), ensure_ascii=False, separators=(",", ":")) + "\n")


def compact_evidence(evidence):
    value = dict(evidence)
    value["reused_tool_evidence"] = [{key: entry.get(key) for key in ("name", "args", "source_turn_id", "observed_at")}
                                     for entry in evidence.get("reused_tool_evidence", [])]
    return value


def run(args) -> int:
    explicit_out = getattr(args, "out", None)
    if explicit_out:
        target = explicit_out.resolve()
    else:
        directory = getattr(args, "run_dir", None) or ROOT / "runs" / args.run_id
        target = Path(directory).resolve() / ("full.jsonl" if args.config == "full" else "baseline.jsonl")
    if target.suffix.lower() not in {".json", ".jsonl"}:
        raise ValueError("--out must use .json or .jsonl")
    pretty = bool(getattr(args, "pretty", False) or target.suffix.lower() == ".json")
    args.out = target.with_suffix(".jsonl")
    readable_path = args.out.with_suffix(".json")
    report_path = args.out.with_suffix(".run.json")
    diagnostics_path = args.out.with_suffix(".diagnostics.jsonl")
    outputs = (args.out, readable_path, report_path, diagnostics_path)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    lock_path = args.out.with_suffix(".jsonl.lock")
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    backend = None
    started = time.perf_counter()
    report = {"run_id": args.run_id, "config": args.config, "started_at": utcnow(),
              "trace_path": str(args.out), "readable_trace_path": str(readable_path) if pretty else None,
              "diagnostics_path": str(diagnostics_path), "status": "initializing", "scenarios": [],
              "successful_turns": 0, "failed_turns": 0, "unexecuted_turns": 0, "completed_agent_turns": 0,
              "qualified_for_metrics": False, "qualification_notes": [], "verification_failed_turns": 0,
              "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "options": {"timeout": args.timeout, "transport_retries": args.transport_retries,
                          "stream": bool(getattr(args, "stream", False)), "selected_scenarios": args.scenario,
                          "scenarios_path": str(args.scenarios.resolve()), "pretty": pretty}}
    try:
        if getattr(args, "simulator", False):
            from customer_simulator import CustomerSimulator
            from data_gen.generation.llm_client import complete
            from data_gen.config import MODEL, PROVIDER
            report["options"]["simulator"] = {
                "seed": args.simulator_seed, "temperature": 0.3, "max_customer_turns": 12,
                "model": MODEL, "provider": PROVIDER,
                "controller_sha256": hashlib.sha256((ROOT / "eval/customer_simulator.py").read_bytes()).hexdigest(),
                "persona_sha256": hashlib.sha256((ROOT / "BTC-cap-nhat-11-2026/simulator/personas.json").read_bytes()).hexdigest(),
            }
            from data_gen.manifests import verify_frozen, resolve_reference
            frozen = getattr(args, "frozen_manifest", None)
            if frozen is None:
                raise ValueError("Simulator cần --frozen-manifest đã duyệt")
            bundle = verify_frozen(frozen)
            report["frozen_manifest_sha256"] = hashlib.sha256(frozen.read_bytes()).hexdigest()
            frozen_split = json.loads(resolve_reference(frozen, bundle["manifests"]["c4-m2"]["path"]).read_text(encoding="utf-8"))
            allowed_scenarios = {item["id"]: item["sha256"] for item in frozen_split["samples"]}
        existing = [str(path) for path in outputs if path.exists()]
        if existing and not args.overwrite:
            raise FileExistsError("Outputs exist; use --overwrite: " + ", ".join(existing))
        if args.overwrite:
            for path in outputs:
                path.unlink(missing_ok=True)
        entries = inspect_dataset(args.scenarios, args.scenario)
        if getattr(args, "simulator", False) and any(
            allowed_scenarios.get(item["scenario_id"]) != item.get("scenario_sha256") for item in entries
        ):
            raise ValueError("Input simulator không khớp scenario trong frozen manifest")
        plans = []
        for entry in entries:
            plan = entry.pop("plan", None)
            entry["calls"] = [{key: call[key] for key in ("call", "call_date", "channel", "input_mode")} |
                              {"planned_turns": len(call["turns"]) + 1, "turns": [], "status": "pending"}
                              for call in plan["calls"]] if plan else []
            if plan:
                entry["status"] = "pending"
                entry["planned_turns"] = sum(call["planned_turns"] for call in entry["calls"])
                plans.append((plan, entry))
            report["scenarios"].append(entry)
        if not entries:
            raise ValueError("No scenario JSON files selected")
        report["expected_turns"] = sum(e["planned_turns"] for e in entries)
        report["dataset_warnings"] = [{"scenario_id": e["scenario_id"], "warnings": e["warnings"]} for e in entries if e["warnings"]]
        report["status"] = "preflight"
        write_report(report_path, report)
        if not plans:
            raise ValueError("No runnable scenarios; inspect invalid/unsupported entries in the run report")
        settings = dotenv_values(args.env_file) if args.env_file.is_file() else {}
        token = os.getenv("SC2026_EVAL_TOKEN") or settings.get("SC2026_EVAL_TOKEN")
        url = args.backend or os.getenv("SC2026_EVAL_BACKEND_URL") or settings.get("SC2026_EVAL_BACKEND_URL") or "http://127.0.0.1:8000"
        report["backend_url"] = str(httpx.URL(url).copy_with(username=None, password=None))
        if not token:
            raise RuntimeError("Evaluation storage is not initialized. Run eval/setup_test_database.py and restart the application backend on port 8000")
        backend = Backend(url, token, args.timeout, args.transport_retries)
        status = backend.request("GET", "/api/eval/status")
        if status.get("protocol") != 1 or not status.get("isolated_storage") or not all(status.get("capabilities", {}).get(key) for key in ("full_graph", "baseline_memory_gate", "at_most_once_turns", "trace_from_same_execution")):
            raise RuntimeError("Backend does not meet the isolated evaluation protocol")
        if status.get("source_tree_matches_runtime") is False:
            raise RuntimeError("Backend is running older code; restart the backend on port 8000")
        report["backend"] = status
        from src.eval.environment import reference_digest
        if status.get("environment", {}).get("reference_sha256") != reference_digest():
            raise RuntimeError("Test database reference data does not match this checkout")
        report["paired_configuration_verified"] = False
        if args.compare_to:
            previous = json.loads(args.compare_to.read_text(encoding="utf-8"))
            cohort = lambda value: {entry["scenario_id"]: entry.get("scenario_sha256") for entry in value.get("scenarios", [])}
            if cohort(previous) != cohort(report):
                raise ValueError("Paired runs must use the same scenario set and unchanged scenario files")
            if bool(previous.get("options", {}).get("stream", False)) != bool(getattr(args, "stream", False)):
                raise ValueError("Paired runs must use the same streaming mode")
            for key in ("models", "application_sha256", "execution", "reference_runtime_sha256", "runtime_environment", "knowledge_gap_sha256"):
                if (previous.get("backend") or {}).get(key) != status.get(key):
                    raise RuntimeError(f"Paired run uses a different {key}")
            if previous.get("backend", {}).get("environment", {}).get("reference_sha256") != status["environment"]["reference_sha256"]:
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
            previous_session = previous_customer = None
            pii = [plan["identity"]["name"], plan["identity"]["phone"]]
            try:
                seeds = plan.get("seed_history") or []
                if seeds and not status["capabilities"].get("seed_history"):
                    raise RuntimeError("Backend cannot load seed_history; restart it with the current code")
                registration = backend.request("POST", "/api/eval/scenarios", {
                    "run_id": args.run_id, "config": args.config, "scenario_id": sid, "identity": plan["identity"],
                    **({"seed_history": seeds} if seeds else {})})
                entry["initial_history_source"] = registration.get("initial_history_source", "reference_crm_clone")
                context_id = registration["context_id"]
                for call, call_report in zip(plan["calls"], entry["calls"]):
                    call_report["status"] = "running"
                    registration = backend.request("POST", "/api/eval/calls", {
                        "context_id": context_id, **{key: call[key] for key in ("call", "call_date", "channel", "channel_identity")}})
                    session_id = registration["session_id"]
                    channel = registration.get("channel") or call["channel"]
                    if session_id == previous_session:
                        raise ValueError("A new call reused the previous session")
                    call_report["session_id"] = session_id
                    closing = len(call["turns"]) + 1
                    simulator = None  # only the --simulator mode drives turns from a customer simulator
                    for number, message in list(enumerate(call["turns"], 1)) + [(closing, "")]:
                        metadata = {"run_id": args.run_id, "config": args.config, "scenario_id": sid,
                                    "call": call["call"], "turn": number, "customer_input_mode": call["input_mode"]}
                        logical = {key: metadata[key] for key in ("run_id", "config", "scenario_id", "call", "turn")}
                        print(f"  {sid}/{call['call']}/turn{number} session={session_id}", flush=True)
                        report["current_turn"] = logical
                        turn_report = {"turn": number, "status": "running", "trace_written": False, "agent_completed": False}
                        call_report["turns"].append(turn_report)
                        write_report(report_path, report)
                        turn_started = time.perf_counter()
                        response = None
                        try:
                            response = backend.request("POST", "/api/chat", {
                                "customer_id": "anonymous", "session_id": session_id, "message": message,
                                "channel": channel, "eval_context_id": context_id, "eval_metadata": metadata,
                                "retry_key": retry_key(args.run_id, args.config, sid, call["call"], number),
                                "session_ended": number == closing, "stream": bool(getattr(args, "stream", False))})
                            turn_report["agent_completed"] = True
                            evidence = response.get("eval_evidence") or {}
                            turn_report["http_seconds"] = round(time.perf_counter() - turn_started, 3)
                            try:
                                row, evidence = verify_response(response, metadata, message)
                                append_trace(row, path=str(args.out), memory_expected=call["memory_expected"], pretty=pretty)
                                turn_report.update(status="completed", trace_written=True, total_ms=row["latency"]["total_ms"], tool_count=len(row["tool_calls"]))
                            except Exception as error:
                                turn_report.update(status="export_error", error=f"{type(error).__name__}: {mask(str(error))}")
                                append_diagnostic(diagnostics_path, {**logical, "category": "export", "code": "trace_export_or_verification_failed",
                                                  "error": turn_report["error"], "response": response}, pii)
                            functional = list(evidence.get("functional_issues") or [])
                            if number == 1 and evidence.get("customer_fingerprint") is not None:
                                functional.extend(continuity_errors(evidence, previous_session, previous_customer, args.config))
                            identity = evidence.get("identity_resolution") or {}
                            if identity.get("status") == "resolved":
                                previous_customer = evidence.get("customer_fingerprint")
                            turn_report["functional_issues"] = functional
                            turn_report["export_errors"] = evidence.get("export_errors") or []
                            turn_report["extractor"] = evidence.get("extractor") or status.get("extractor") or {"metric_ready": False}
                            append_diagnostic(diagnostics_path, {**logical, "category": "execution", "http_seconds": turn_report["http_seconds"],
                                              "trace_written": turn_report["trace_written"], "evidence": compact_evidence(evidence)}, pii)
                            infra = list(evidence.get("infrastructure_errors") or [])
                            if status.get("knowledge_gap_sha256") and evidence.get("knowledge_gap_sha256") != status["knowledge_gap_sha256"]:
                                infra.append("knowledge_supplement_changed_during_run")
                            if evidence.get("graph_completed") is not True:
                                infra.append("graph_completion_unverified")
                            execution = response.get("execution_status") or {}
                            if evidence.get("completion_status") == "incomplete" or execution.get("status") == "incomplete":
                                infra.append(execution.get("error_code") or evidence.get("error_code") or "incomplete_execution")
                            if number == closing and not evidence.get("finalized"):
                                infra.append("session_finalization_incomplete")
                            if infra:
                                turn_report.update(status="infrastructure_error", errors=sorted(set(infra)))
                                raise RuntimeError("Infrastructure failure; dependent calls stopped: " + ", ".join(sorted(set(infra))))
                            if simulator:
                                if not ending:
                                    simulator.observe(response.get("reply", ""))
                                call_report["simulator"] = simulator.log()
                            print(f"    {turn_report['status']} in {turn_report['http_seconds']:.3f}s; backend={turn_report.get('total_ms')}ms; tools={turn_report.get('tool_count')}", flush=True)
                        except KeyboardInterrupt:
                            turn_report.update(status="interrupted", state_known=False)
                            raise
                        except Exception as error:
                            if turn_report["status"] == "running":
                                turn_report.update(status="infrastructure_error", state_known=False, error=f"{type(error).__name__}: {mask(str(error))}")
                                append_diagnostic(diagnostics_path, {**logical, "category": "infrastructure", "error": turn_report["error"],
                                                  "details": getattr(error, "details", None), "graph_replayed": False}, pii)
                            raise
                        finally:
                            write_report(report_path, report)
                    if simulator:
                        call_report["planned_turns"] = simulator.n_turns
                    call_report["status"] = "completed"
                    previous_session = session_id
                if getattr(args, "simulator", False):
                    entry["planned_turns"] = sum(call["planned_turns"] for call in entry["calls"])
                entry["status"] = "completed"
            except Exception as error:
                entry.update(status="failed", error=f"{type(error).__name__}: {mask(str(error))}")
                if getattr(error, "details", None):
                    entry["error_details"] = error.details
                print(f"  ERROR {sid}: {entry['error']}", file=sys.stderr, flush=True)
                for call_report in entry["calls"]:
                    if call_report["status"] == "running":
                        call_report["status"] = "failed"
            write_report(report_path, report)
        report["status"] = "completed" if all(item["status"] == "completed" for item in report["scenarios"]) else "incomplete"
    except KeyboardInterrupt:
        report.update(status="interrupted", error="Runner interrupted; the outstanding logical turn must not be replayed with a new run ID")
    except FileExistsError:
        raise
    except Exception as error:
        report.update(status="blocked", error=f"{type(error).__name__}: {mask(str(error))}")
        append_diagnostic(diagnostics_path, {"run_id": args.run_id, "config": args.config, "category": "infrastructure", "phase": "runner", "error": report["error"]})
        print(report["error"], file=sys.stderr)
    finally:
        if backend:
            backend.close()
        if report["status"] != "initializing":
            if getattr(args, "simulator", False):
                report["expected_turns"] = sum(entry["planned_turns"] for entry in report["scenarios"])
            all_turns = [turn for entry in report["scenarios"] for call in entry["calls"] for turn in call["turns"]]
            for entry in report["scenarios"]:
                attempted = sum(len(call["turns"]) for call in entry["calls"])
                entry["unexecuted_turns"] = max(0, entry["planned_turns"] - attempted)
                if entry["status"] in {"pending", "running"}:
                    entry["status"] = "interrupted" if report["status"] == "interrupted" else "blocked"
                for call in entry["calls"]:
                    call["unexecuted_turns"] = max(0, call["planned_turns"] - len(call["turns"]))
                    if call["status"] in {"pending", "running"}:
                        call["status"] = "interrupted" if report["status"] == "interrupted" else "blocked"
            report["attempted_turns"] = len(all_turns)
            report["completed_agent_turns"] = sum(t["agent_completed"] for t in all_turns)
            report["traced_turns"] = sum(t["trace_written"] for t in all_turns)
            report["successful_turns"] = sum(t["status"] == "completed" for t in all_turns)
            report["failed_turns"] = sum(t["status"] != "completed" for t in all_turns)
            report["verification_failed_turns"] = sum(t["status"] == "export_error" or bool(t.get("export_errors")) for t in all_turns)
            report["unexecuted_turns"] = sum(e["unexecuted_turns"] for e in report["scenarios"])
            notes = []
            if getattr(args, "simulator", False):
                notes.append("Simulator semantic observations require human audit")
            if report["status"] != "completed": notes.append("Run execution is incomplete")
            if report["traced_turns"] != report.get("expected_turns", 0): notes.append("Trace coverage is incomplete")
            if any(t["status"] == "export_error" or t.get("export_errors") for t in all_turns): notes.append("Exporter/trace verification errors require review")
            if any(not t.get("extractor", {}).get("metric_ready") for t in all_turns): notes.append("Heuristic questions/claims/facts_used labels require audit")
            if report.get("dataset_warnings"): notes.append("Dataset grading inconsistencies require review; no scenarios were corrected")
            if any("Baseline loaded cross-session memory" in t.get("functional_issues", []) for t in all_turns): notes.append("Baseline isolation verification failed")
            report["qualification_notes"] = notes
            report["qualified_for_metrics"] = not notes and bool(all_turns)
            report["runner_completed"] = report["status"] == "completed"
            report["finished_at"] = utcnow()
            report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
            report["trace_created"] = args.out.is_file()
            report["scenario_counts"] = {key: sum(item["status"] == key for item in report["scenarios"])
                                          for key in ("completed", "failed", "invalid", "unsupported", "blocked", "interrupted")}
            write_report(report_path, report)
            print(f"Run report: {report_path}", flush=True)
        os.close(lock_fd)
        lock_path.unlink()
    if report["status"] == "interrupted": return 130
    return (0 if report["qualified_for_metrics"] else 3) if report["status"] == "completed" else 2


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--config", choices=("full", "baseline_no_memory"), required=True)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--out", type=Path, help="Explicit .jsonl/.json path; otherwise use a per-run directory")
    output.add_argument("--run-dir", type=Path, help="Directory for this full/baseline pair")
    parser.add_argument("--pretty", action="store_true", help="Also write a readable JSON array")
    parser.add_argument("--scenario", action="append", help="Run only this scenario_id; repeat to select several")
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid4().hex[:8])
    parser.add_argument("--backend", help="Application backend URL (default: http://127.0.0.1:8000)")
    parser.add_argument("--compare-to", type=Path, help="Other configuration's .run.json; verify identical model, code and reference snapshot")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env.eval")
    parser.add_argument("--timeout", type=float, default=240)
    parser.add_argument("--transport-retries", type=int, default=2)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--stream", action="store_true", help="Collect verified answer segments over the production SSE path")
    parser.add_argument("--simulator", action="store_true", help="Chạy bộ điều khiển khách BTC M2")
    parser.add_argument("--simulator-seed", type=int, choices=(7, 17, 27), default=7)
    parser.add_argument("--frozen-manifest", type=Path, help="Manifest đã freeze cho benchmark simulator")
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
