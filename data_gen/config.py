"""Model Gemini dùng chung cho pipeline dataset và eval judge/simulator."""
from __future__ import annotations

import os

PROVIDER = "gemini"
MODEL = (
    os.getenv("GEMINI_MODEL")
    or os.getenv("HARNESS_GEN_MODEL")
    or os.getenv("HARNESS_MODEL")
    or "gemini-3.6-flash"
)
