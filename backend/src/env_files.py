"""Load the two settings files at the repo root.

``.env`` holds secrets (API keys, tokens, database URLs) and is not committed.
``config.env`` holds the committed, non-secret configuration.
Precedence: variables already in the process > ``.env`` > ``config.env``.
"""
from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
ENV_FILES = (ROOT / ".env", ROOT / "config.env")


def load_env_files() -> None:
    for path in ENV_FILES:
        load_dotenv(path, override=False)
