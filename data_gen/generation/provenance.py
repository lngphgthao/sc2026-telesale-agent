"""Hash nguồn, provenance và kiểm tra cache cho pipeline dataset hiện hành."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

from ..config import BTC_DIR, DATA_GEN_DIR, EVAL_DIR, MODEL, PROMPT_VERSION, PROVIDER, ROOT
from ..validation.order_readiness import missing_customer_order_details
from ..workspace import Workspace
from ..reference_data import SOURCE_ROOT


def ensure_unreviewed_output(output_dir: Path | Workspace, scenario_id: str) -> None:
    """Bảo vệ artifact đã review ở cả workflow và assembler gọi trực tiếp."""
    workspace = output_dir if isinstance(output_dir, Workspace) else Workspace(output=output_dir)
    if workspace.frozen.exists():
        raise ValueError("Output đã freeze; dùng candidate root mới")
    ledger = workspace.ledger
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if record.get("id") == scenario_id and record.get("stage") == "scenario":
                raise ValueError("Artifact đã có quyết định review; dùng candidate root mới")
    for path in workspace.accepted_transcripts.glob(f"{scenario_id}_call_*.json"):
        if json.loads(path.read_text(encoding="utf-8")).get("review_status") == "accepted":
            raise ValueError("Scenario đang được transcript accepted tham chiếu; dùng candidate root mới")


def brief_digest(brief: dict) -> str:
    """Hash generation inputs, excluding post-generation/legacy goal metadata."""
    canonical = {key: value for key, value in brief.items() if key != "_matrix_hints"}
    if isinstance(canonical.get("calls"), list):
        canonical["calls"] = [
            {key: value for key, value in call.items() if key != "customer_goal"}
            for call in canonical["calls"]
        ]
    encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def raw_requires_regeneration(
    raw_path: Path,
    *,
    dry_run: bool,
    seed: int,
    brief_digest: str | None = None,
    prompt_digest: str | None = None,
    payload_digest: str | None = None,
    order_payload: dict | None = None,
) -> bool:
    """Do not reuse dialogue generated in a different mode/configuration."""
    if not raw_path.exists():
        return True
    try:
        raw_data = json.loads(raw_path.read_text(encoding="utf-8"))
        metadata = raw_data.get("generation_meta", {})
    except (OSError, json.JSONDecodeError):
        return True
    if not isinstance(raw_data.get("customer_turns"), list):
        return True
    if metadata.get("input_mode", "clean") != "clean" and (
        not isinstance(raw_data.get("customer_turns_asr"), list)
        or len(raw_data["customer_turns"]) != len(raw_data["customer_turns_asr"])
    ):
        return True
    if not metadata.get("payload_digest"):
        return True
    if bool(metadata.get("dry_run")) != dry_run or metadata.get("seed") != seed:
        return True
    if metadata.get("prompt_version") != PROMPT_VERSION:
        return True
    if brief_digest is not None and metadata.get("brief_digest") != brief_digest:
        return True
    if prompt_digest is not None and metadata.get("prompt_digest") != prompt_digest:
        return True
    if payload_digest is not None and metadata.get("payload_digest") != payload_digest:
        return True
    if order_payload is not None and missing_customer_order_details(
        order_payload,
        raw_data["customer_turns"],
        order_payload.get("visible_products", []),
    ):
        return True
    if not dry_run and (metadata.get("provider") != PROVIDER or metadata.get("model") != MODEL):
        return True
    return False




def repository_revision() -> str | None:
    try:
        completed = subprocess.run(
            ["git", "-c", f"safe.directory={ROOT}", "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True,
        )
        return completed.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def latest_manifest_entries(path: Path) -> dict[str, dict]:
    """Return the latest recorded provenance entry for each brief."""
    latest: dict[str, dict] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return latest
    for line in lines:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        brief_id = entry.get("brief_id")
        if brief_id:
            latest[brief_id] = entry
    return latest


def output_matches_manifest(
    entry: dict | None, output: Path, sidecar: Path, current_code_digest: str
) -> bool:
    """Do not reuse assembled output after source code or output content changes."""
    if not entry or entry.get("status") not in {"ok", "skipped", "assembled", "revalidated"}:
        return False
    if entry.get("code_digest") != current_code_digest or not output.exists():
        return False
    output_digest = hashlib.sha256(output.read_bytes()).hexdigest()
    if entry.get("output_digest") != output_digest:
        return False
    sidecar_digest = hashlib.sha256(sidecar.read_bytes()).hexdigest() if sidecar.exists() else None
    return entry.get("sidecar_digest") == sidecar_digest




def source_digest() -> str:
    digest = hashlib.sha256()
    relatives = [
        "catalog/products.json", "catalog/crm_seed.json", "catalog/promotions.json",
        "catalog/inventory_timeline.json", "simulator/personas.json",
        "simulator/customer_simulator_spec.md",
        (EVAL_DIR / "llm_judge_rubric.json").relative_to(BTC_DIR).as_posix(),
        "DIEU-CHINH-DE.md", "GIAI-DAP-MENTOR.md",
        (EVAL_DIR / "mock_tools.py").relative_to(BTC_DIR).as_posix(),
        (EVAL_DIR / "reference_eval.py").relative_to(BTC_DIR).as_posix(),
        "schemas/tools.schema.json",
    ]
    relatives.extend(str(path.relative_to(BTC_DIR)).replace("\\", "/") for path in sorted((BTC_DIR / "policy").glob("*.md")))
    for relative in relatives:
        path = BTC_DIR / relative
        digest.update(relative.encode("utf-8"))
        digest.update(path.read_bytes() if path.exists() else b"<absent>")
    fixture = SOURCE_ROOT.get() / "fixtures/customers.json"
    digest.update(fixture.read_bytes() if fixture.exists() else b"no-team-fixtures")
    return digest.hexdigest()


def code_digest() -> str:
    digest = hashlib.sha256()
    root = DATA_GEN_DIR
    for relative in (
        "config.py",
        "workspace.py",
        "storage.py",
        "reference_data.py",
        "generation/gen_dialogue.py",
        "generation/llm_client.py",
        "generation/assemble_scenario.py",
        "generation/facts.py",
        "generation/policy_evidence.py",
        "policy_catalog.json",
        "validation/policy_claims.py",
        "validation/scenario_contract.py",
        "generation/scenario_metadata.py",
        "generation/provenance.py",
        "validation/lint_briefs.py",
        "validation/auto_check.py",
        "prompts/customer_turns_v7.txt",
        "prompts/customer_input_modes_v2.txt",
        "validation/order_readiness.py",
        "workflow.py",
        "case_catalog.json",
    ):
        path = root / relative
        digest.update(relative.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def generation_code_digest() -> str:
    """Chỉ code sinh lời khách; sửa review/report không làm tốn thêm lượt LLM."""
    digest = hashlib.sha256()
    for relative in (
        "config.py",
        "generation/gen_dialogue.py",
        "generation/llm_client.py",
        "prompts/customer_turns_v7.txt",
        "prompts/customer_input_modes_v2.txt",
    ):
        digest.update(relative.encode("utf-8"))
        digest.update((DATA_GEN_DIR / relative).read_bytes())
    return digest.hexdigest()


def transcript_code_digest() -> str:
    """Evidence và validator đổi thì transcript cần kiểm lại, độc lập lời khách."""
    digest = hashlib.sha256()
    for relative in (
        "transcripts/corpus.py", "transcripts/generation.py", "reference_data.py", "storage.py", "generation/policy_evidence.py",
        "validation/policy_claims.py", "policy_catalog.json",
        "prompts/transcript_replies_v1.txt",
    ):
        digest.update(relative.encode("utf-8"))
        digest.update((DATA_GEN_DIR / relative).read_bytes())
    return digest.hexdigest()
