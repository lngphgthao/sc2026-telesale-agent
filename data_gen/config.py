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
OUTPUT_DIR = DATA_GEN_DIR.parent / "generated" / "scenario-dataset"
BRIEFS_DIR = DATA_GEN_DIR / "briefs"
FACT_PACKS_DIR = OUTPUT_DIR / "fact_packs"
RAW_DIR = OUTPUT_DIR / "raw"
SCENARIOS_DIR = OUTPUT_DIR / "scenarios"
DRYRUN_DIR = OUTPUT_DIR / "scenarios_dryrun"
REPORTS_DIR = OUTPUT_DIR / "reports"
DATASET_CONFIG = DATA_GEN_DIR / "dataset_config.json"
PROVIDER = "gemini"
MODEL = os.getenv("HARNESS_GEN_MODEL", os.getenv("HARNESS_MODEL", "gemini-3.8-flash"))
PROMPT_VERSION = "customer_turns_v6"
REFERENCE_DATE = "2026-10-15"
