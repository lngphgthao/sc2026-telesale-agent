from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(override=True)  # Load .env from current working directory for pytest

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
BTC_DIR = Path(os.getenv("BTC_DIR", str(ROOT / "data"))).resolve()
EVAL_DIR = BTC_DIR / "eval_btc"
if not EVAL_DIR.is_dir():
    EVAL_DIR = BTC_DIR / "eval"
DATA_GEN_DIR = Path(__file__).resolve().parent
PROMPTS_DIR = DATA_GEN_DIR / "prompts"
SCHEMAS_DIR = DATA_GEN_DIR / "schemas"
WORKSPACE_DIR = ROOT / "dataset-workspace"
OUTPUT_DIR = ROOT / "datasets" / "text-v2"
BRIEFS_DIR = WORKSPACE_DIR / "briefs"
ARTIFACTS_DIR = WORKSPACE_DIR / "artifacts" / "text-v2-generation"
FACT_PACKS_DIR = ARTIFACTS_DIR / "fact-packs"
RAW_DIR = ARTIFACTS_DIR / "customer-turns"
SCENARIOS_DIR = OUTPUT_DIR / "c4-evaluation-scenarios/pending"
DRYRUN_DIR = ARTIFACTS_DIR / "dry-run"
REPORTS_DIR = WORKSPACE_DIR / "reports" / "text-v2"
DATASET_CONFIG = WORKSPACE_DIR / "config/dataset-config.json"
PROVIDER = "gemini"
MODEL = os.getenv("HARNESS_GEN_MODEL", os.getenv("HARNESS_MODEL", "gemini-3.8-flash"))
PROMPT_VERSION = "customer_turns_v7"
REFERENCE_DATE = "2026-10-15"
