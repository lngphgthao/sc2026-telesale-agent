"""Đưa prompt text của graph lên Langfuse với nhãn production.

Bỏ qua prompt đã trùng nội dung. Chạy từ gốc repo:

    .venv\\Scripts\\python scripts/development/publish_langfuse_prompts.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from dotenv import load_dotenv  # noqa: E402

from src.graph.langfuse_prompts import (  # noqa: E402
    ADVISE_PRODUCTS,
    HANDOFF_DECISION,
    INTAKE,
    OUTPUT_REVIEW,
    OUTPUT_REVIEW_RETRY,
    PLANNER,
    PLANNER_COMPLETED_ACTION,
    PLANNER_GUARDRAIL,
    PLANNER_LOOKUP_QUESTIONS,
    PLANNER_LOOKUP_REPAIR,
    SESSION_SUMMARY,
)
from src.graph.nodes.input_nodes import INTAKE_PROMPT  # noqa: E402
from src.graph.nodes.persistence_nodes import ADVISE_PROMPT, SUMMARY_PROMPT  # noqa: E402
from src.graph.nodes.planner import (  # noqa: E402
    PLANNER_COMPLETED_ACTION_PROMPT,
    PLANNER_GUARDRAIL_PROMPT,
    PLANNER_LOOKUP_QUESTIONS_PROMPT,
    PLANNER_LOOKUP_REPAIR_PROMPT,
    PLANNER_SYSTEM_PROMPT,
)
from src.graph.nodes.safety_nodes import (  # noqa: E402
    HANDOFF_DECISION_PROMPT,
    OUTPUT_REVIEW_PROMPT,
    OUTPUT_REVIEW_RETRY_PROMPT,
)

PROMPTS = {
    PLANNER: PLANNER_SYSTEM_PROMPT,
    PLANNER_COMPLETED_ACTION: PLANNER_COMPLETED_ACTION_PROMPT,
    PLANNER_LOOKUP_QUESTIONS: PLANNER_LOOKUP_QUESTIONS_PROMPT,
    PLANNER_LOOKUP_REPAIR: PLANNER_LOOKUP_REPAIR_PROMPT,
    PLANNER_GUARDRAIL: PLANNER_GUARDRAIL_PROMPT,
    INTAKE: INTAKE_PROMPT,
    OUTPUT_REVIEW: OUTPUT_REVIEW_PROMPT,
    OUTPUT_REVIEW_RETRY: OUTPUT_REVIEW_RETRY_PROMPT,
    HANDOFF_DECISION: HANDOFF_DECISION_PROMPT,
    ADVISE_PRODUCTS: ADVISE_PROMPT,
    SESSION_SUMMARY: SUMMARY_PROMPT,
}


def main() -> None:
    load_dotenv(ROOT / ".env")
    from langfuse import Langfuse

    client = Langfuse()
    if not client.auth_check():
        raise SystemExit("Langfuse từ chối khóa API. Kiểm tra LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY và LANGFUSE_BASE_URL.")
    for name, text in PROMPTS.items():
        current = client.get_prompt(name, label="production", type="text", fallback=text, max_retries=0)
        if not current.is_fallback and current.prompt == text:
            print(f"unchanged {name} v{current.version}")
            continue
        created = client.create_prompt(
            name=name,
            type="text",
            prompt=text,
            labels=["production"],
            commit_message="Đưa prompt cứng trong code lên nhãn production.",
        )
        print(f"published {name} v{created.version}")


if __name__ == "__main__":
    main()
