"""Benchmark simulator ba seed, full/baseline cùng manifest đã freeze."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))

from data_gen.manifests import verify_frozen, resolve_reference
from data_gen.storage import write_json
from evaluate import make_report
from run_scenarios import main as run_scenarios


def stage_benchmark(frozen: Path, directory: Path) -> list[str]:
    """Chỉ lấy đúng benchmark C.4 đã duyệt, từ chối thiếu hoặc đổi hash."""
    bundle = verify_frozen(frozen)
    manifest_path = resolve_reference(frozen, bundle["manifests"]["c4-m2"]["path"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ids = manifest.get("benchmark_config", {}).get("M2", [])
    if len(ids) != 40 or len(set(ids)) != 40:
        raise ValueError("Benchmark M2 cần đúng 40 scenario phân biệt trong cấu hình")
    samples = {row["id"]: row for row in manifest["samples"]}
    if set(ids) - samples.keys():
        raise ValueError("Benchmark chưa đủ scenario accepted/current trong frozen manifest")
    directory.mkdir(parents=True, exist_ok=True)
    for sid in ids:
        data = resolve_reference(manifest_path, samples[sid]["path"]).read_bytes()
        target = directory / f"{sid}.json"
        if target.exists() and target.read_bytes() != data:
            raise ValueError("Input benchmark hiện có khác nội dung đã freeze")
        target.write_bytes(data)
    return ids


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frozen", type=Path, required=True)
    parser.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("m2-%Y%m%dT%H%M%SZ"))
    parser.add_argument("--backend")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env.eval")
    args = parser.parse_args()
    if not args.run_id or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in args.run_id):
        parser.error("run-id chỉ nhận chữ, số, gạch ngang hoặc gạch dưới")
    directory = ROOT / "eval/runs" / args.run_id
    if directory.exists():
        parser.error("run-id đã có dữ liệu, kiểm tra logical turn cũ trước khi chạy lại")
    ids = stage_benchmark(args.frozen, directory / "scenarios")
    summary = {"frozen_manifest_sha256": hashlib.sha256(args.frozen.read_bytes()).hexdigest(),
               "seeds": [7, 17, 27], "temperature": 0.3, "scenario_ids": ids, "runs": [],
               "qualified_for_metrics": False}
    for seed in summary["seeds"]:
        seed_dir = directory / f"seed-{seed}"
        full = seed_dir / "full.jsonl"
        baseline = seed_dir / "baseline.jsonl"
        for config, trace in (("full", full), ("baseline_no_memory", baseline)):
            common = ["--scenarios", str(directory / "scenarios"), "--config", config,
                      "--out", str(trace), "--run-id", f"{args.run_id}-seed-{seed}",
                      "--simulator", "--simulator-seed", str(seed), "--env-file", str(args.env_file),
                      "--frozen-manifest", str(args.frozen)]
            if args.backend:
                common.extend(["--backend", args.backend])
            if config == "baseline_no_memory":
                common.extend(["--compare-to", str(full.with_suffix(".run.json"))])
            if run_scenarios(common) not in (0, 3):
                summary["status"] = "incomplete"
                write_json(directory / "m2-summary.json", summary)
                return 1
        result = make_report(directory / "scenarios", full, baseline)
        write_json(seed_dir / "metrics.json", result)
        summary["runs"].append({"seed": seed, "system": result["system"], "baseline": result["baseline"],
                                "qualification": result["qualification"]})
        write_json(directory / "m2-summary.json", summary)
    for config in ("system", "baseline"):
        values = [row[config]["task_success_rate"]["value"] for row in summary["runs"]]
        summary[config] = {"tsr_mean": statistics.mean(values), "tsr_std": statistics.stdev(values)}
    summary["status"] = "completed_provisional"
    write_json(directory / "m2-summary.json", summary)
    print(json.dumps({"status": summary["status"], "qualified_for_metrics": False,
                      **{config: summary[config] for config in ("system", "baseline")}}, ensure_ascii=False))
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
