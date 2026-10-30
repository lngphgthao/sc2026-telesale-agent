"""Validate JSON/JSONL traces against the canonical schema and extra rules."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from src.eval.trace_export import prepare_trace


def validate(path: Path) -> int:
    count = 0
    failures = 0
    seen = set()
    with path.open(encoding="utf-8") as stream:
        rows = json.load(stream) if path.suffix.lower() == ".json" else stream
        if path.suffix.lower() == ".json" and not isinstance(rows, list):
            raise ValueError("JSON trace must be an array of turn objects")
        for number, line in enumerate(rows, 1):
            if isinstance(line, str) and not line.strip():
                continue
            count += 1
            try:
                row = json.loads(line) if isinstance(line, str) else line
                cleaned = prepare_trace(row)
                if cleaned != row:
                    raise ValueError("Trace still contains unmasked PII")
                key = tuple(row[name] for name in ("run_id", "config", "scenario_id", "call", "turn"))
                if key in seen:
                    raise ValueError("Duplicate logical turn")
                if row["turn"] > 1 and (*key[:-1], row["turn"] - 1) not in seen:
                    raise ValueError("Previous logical turn is missing")
                seen.add(key)
            except (ValueError, TypeError, KeyError) as exc:
                failures += 1
                print(f"line {number}: {exc}")
    print(f"{count} lines checked; {failures} invalid")
    return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("trace", type=Path)
    sys.exit(validate(parser.parse_args().trace))
