#!/usr/bin/env python
"""One command for grading day: prepare storage and indexes, start the backend, run, write the trace.

    python run_eval.py --scenarios <dir> --config full|baseline_no_memory --out trace.jsonl

Needs ``.env`` (API keys, database, Qdrant) and a reachable Postgres/Supabase and Qdrant.
Catalog and policy always come from the BTC pack in this repository; only the scenarios change.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _step(message: str) -> None:
    print(f"[run_eval] {message}", flush=True)


def _script(*args: str) -> None:
    env = {**os.environ, "PYTHONPATH": str(ROOT / "backend"), "PYTHONUTF8": "1"}
    subprocess.run([sys.executable, *args], cwd=ROOT, env=env, check=True)


def _table_count(engine, table: str):
    from sqlalchemy import text
    with engine.connect() as connection:
        if connection.execute(text("SELECT to_regclass(:name)"), {"name": f"public.{table}"}).scalar_one() is None:
            return None
        return connection.execute(text(f"SELECT count(*) FROM public.{table}")).scalar_one()


def prepare_database() -> None:
    """Load the catalog into an empty local database, then create the private eval schemas."""
    from sqlalchemy import create_engine

    from src.memory.working.postgres_store import _normalized_database_url
    url = os.getenv("SUPABASE_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("SUPABASE_DATABASE_URL is not set in .env")
    engine = create_engine(_normalized_database_url(url), connect_args={"connect_timeout": 10})
    try:
        products = _table_count(engine, "products")
    finally:
        engine.dispose()
    if products is None:
        raise RuntimeError("Application tables are missing. Apply the schema first (local: `supabase start`; "
                           "see supabase/migrations)")
    if products == 0:
        _step("loading the BTC catalog into the empty database (local databases only)")
        _script("scripts/database/import_reference_data.py")
    _step("checking evaluation storage")
    _script("eval/setup_test_database.py")


def index_is_ready() -> bool:
    from qdrant_client import QdrantClient

    from src.memory.semantic_rag import index_manifest
    collections = index_manifest.read_manifest(None).get("collections", {})
    required = ("policies", "products", "internal")
    if any(not (collections.get(name) and Path(collections[name]["bm25_dir"]).is_dir()) for name in required):
        return False
    client = QdrantClient(url=os.getenv("QDRANT_URL"), api_key=os.getenv("QDRANT_API_KEY") or None)
    try:
        aliases = {alias.alias_name for alias in client.get_aliases().aliases}
    finally:
        client.close()
    return all(index_manifest.alias_name(name) in aliases for name in required)


def prepare_index() -> None:
    if os.getenv("RAG_RETRIEVER", "legacy").strip().lower() != "combo":
        return
    if index_is_ready():
        _step("RAG index is ready")
        return
    _step("building the RAG index (embeds the policy and catalog files)")
    _script("-m", "src.memory.semantic_rag.ingest", "--target", "all")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start_backend(port: int, log_path: Path) -> subprocess.Popen:
    import httpx

    log = log_path.open("w", encoding="utf-8")
    env = {**os.environ, "SC2026_EVAL_ENABLED": "true", "PYTHONUTF8": "1"}
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "src.api.main:app", "--app-dir", "backend",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    log.close()
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=3, trust_env=False).status_code == 200:
                return process
        except httpx.TransportError:
            pass
        time.sleep(1)
    stop_backend(process)
    raise RuntimeError(f"Backend did not become healthy; see {log_path}")


def stop_backend(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=30)
        except subprocess.TimeoutExpired:
            process.kill()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--config", choices=("full", "baseline_no_memory"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scenario", action="append", help="Run only this scenario_id; repeatable")
    parser.add_argument("--run-id", help="Reuse one id for a full/baseline pair")
    parser.add_argument("--timeout", type=float, default=240)
    parser.add_argument("--no-stream", action="store_true", help="Use buffered responses instead of SSE")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env.eval")
    args = parser.parse_args(argv)
    if not args.scenarios.is_dir():
        parser.error(f"--scenarios is not a directory: {args.scenarios}")

    sys.path[:0] = [str(ROOT / "backend"), str(ROOT), str(ROOT / "eval")]
    os.chdir(ROOT)
    from dotenv import load_dotenv
    for name in (".env", "config.env"):
        load_dotenv(ROOT / name, override=False)
    from src.eval.environment import ensure_local_settings, load_local_settings
    ensure_local_settings(args.env_file)
    load_local_settings(args.env_file)

    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        prepare_database()
        prepare_index()
        port = free_port()
        backend_log = out.with_suffix(".backend.log")
        _step(f"starting the backend on port {port} (log: {backend_log})")
        process = start_backend(port, backend_log)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        _step(f"setup failed: {error}")
        return 2

    import run_scenarios
    command = ["--scenarios", str(args.scenarios.resolve()), "--config", args.config, "--out", str(out),
               "--backend", f"http://127.0.0.1:{port}", "--env-file", str(args.env_file),
               "--timeout", str(args.timeout)]
    command += [] if args.no_stream else ["--stream"]
    command += ["--overwrite"] if args.overwrite else []
    command += ["--run-id", args.run_id] if args.run_id else []
    for scenario in args.scenario or []:
        command += ["--scenario", scenario]
    try:
        code = run_scenarios.main(command)
    finally:
        stop_backend(process)

    report_path = out.with_suffix(".jsonl").with_suffix(".run.json")
    if report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        _step(f"status={report.get('status')} traced={report.get('traced_turns')}/{report.get('expected_turns')} "
              f"trace={report.get('trace_path')}")
        for note in report.get("qualification_notes") or []:
            _step(f"note: {note}")
        # run_scenarios returns 3 for a finished run whose heuristic labels still need a human audit.
        if report.get("status") == "completed" and code == 3:
            return 0
    return code


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
