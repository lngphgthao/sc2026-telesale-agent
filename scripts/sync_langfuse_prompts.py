"""Đồng bộ prompt trong code lên Langfuse (nhãn production) rồi đối chiếu lại.

Chạy từ gốc repo:

    python scripts/sync_langfuse_prompts.py           # đẩy bản khác hoặc còn thiếu
    python scripts/sync_langfuse_prompts.py --check   # chỉ đối chiếu, mã thoát 1 nếu lệch
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from src.env_files import load_env_files

load_env_files()

from langfuse import Langfuse

from src.graph import langfuse_prompts as names
from src.graph.nodes import input_nodes, persistence_nodes, planner, safety_nodes

PROMPTS = {
    names.PLANNER: (planner.PLANNER_SYSTEM_PROMPT, {}),
    names.PLANNER_COMPLETED_ACTION: (planner.PLANNER_COMPLETED_ACTION_PROMPT, {"task": "T"}),
    names.PLANNER_LOOKUP_QUESTIONS: (planner.PLANNER_LOOKUP_QUESTIONS_PROMPT, {"questions": "Q"}),
    names.PLANNER_LOOKUP_REPAIR: (planner.PLANNER_LOOKUP_REPAIR_PROMPT, {}),
    names.PLANNER_GUARDRAIL: (planner.PLANNER_GUARDRAIL_PROMPT, {"feedback": "F"}),
    names.INTAKE: (input_nodes.INTAKE_PROMPT, {}),
    names.OUTPUT_REVIEW: (safety_nodes.OUTPUT_REVIEW_PROMPT, {}),
    names.OUTPUT_REVIEW_RETRY: (safety_nodes.OUTPUT_REVIEW_RETRY_PROMPT, {"count": 2, "max_index": 1}),
    names.HANDOFF_DECISION: (safety_nodes.HANDOFF_DECISION_PROMPT, {}),
    names.ADVISE_PRODUCTS: (persistence_nodes.ADVISE_PROMPT, {}),
    names.SESSION_SUMMARY: (persistence_nodes.SUMMARY_PROMPT, {}),
}

client = Langfuse()
if not client.auth_check():
    raise SystemExit("auth failed")


def fetch(name, text):
    return client.get_prompt(name, label="production", type="text", fallback=text,
                             max_retries=0, cache_ttl_seconds=0)


check_only = "--check" in sys.argv
bad = 0
for name, (text, variables) in PROMPTS.items():
    current = fetch(name, text)
    action = "unchanged"
    if current.is_fallback or current.prompt != text:
        action = "missing" if current.is_fallback else "different"
        if not check_only:
            client.create_prompt(name=name, type="text", prompt=text, labels=["production"],
                                 commit_message="Sync with prompt in code")
            action += " -> published"
            current = fetch(name, text)
    # The backend compiles server prompts with the SDK and code prompts with compile_local.
    same = (not current.is_fallback and current.prompt == text
            and current.compile(**variables) == names.compile_local(text, variables))
    bad += not same
    print(f"{name:34} {action:24} v{getattr(current, 'version', '-')} match={same}")
print(f"total={len(PROMPTS)} mismatched={bad}")
raise SystemExit(1 if bad else 0)
