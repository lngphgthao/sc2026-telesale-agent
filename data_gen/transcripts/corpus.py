"""Paired transcript corpus lifecycle; independent of BTC evaluation scenarios."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import wave
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..reference_data import customers as reference_customers
from ..config import (
    BTC_DIR,
    BRIEFS_DIR,
    DATASET_CONFIG,
    DATA_GEN_DIR,
    MODEL,
    OUTPUT_DIR,
    PROVIDER,
    REPORTS_DIR,
    SCHEMAS_DIR,
    SCENARIOS_DIR,
)
from ..generation.llm_client import complete
from ..generation.policy_evidence import public_projection
from ..generation.provenance import transcript_code_digest
from ..storage import write_json as _write, dataset_lock
from ..workspace import Workspace
from .generation import generate_replies
from ..reference_data import personal_values, unexpected_personal_values, workspace_sources, source_scope
from ..validation.policy_claims import validate_policy_claims

ROOT = DATA_GEN_DIR.parent
TRANSCRIPTS = Workspace().transcripts
RAW = Workspace().agent_raw
REVIEWS = Workspace().ledger.parent
REPORTS = REPORTS_DIR


def _json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _transcript_matches_inputs(
    transcript_path: Path,
    scenario_path: Path,
    brief_path: Path,
    *,
    source_digest: str,
    code_digest: str,
    provider: str,
    model: str,
    seed: int,
    workspace: Workspace | None = None,
) -> bool:
    """Reuse a transcript only when every generation input still matches."""
    transcript = _json(transcript_path, {})
    provenance = transcript.get("provenance", {})
    if not isinstance(provenance, dict):
        return False
    if workspace:
        sidecar = workspace.metadata / scenario_path.name
        if not sidecar.exists() or provenance.get("sidecar_sha256") != _hash(sidecar):
            return False
        for source in provenance.get("history_sources", []):
            previous = _json(workspace.transcript_path(source["id"]), {})
            value = json.dumps(previous.get("turns"), ensure_ascii=False, sort_keys=True).encode("utf-8")
            if hashlib.sha256(value).hexdigest() != source["turns_sha256"]:
                return False
    return all(
        (
            provenance.get("scenario_sha256") == _hash(scenario_path),
            provenance.get("brief_sha256") == (_hash(brief_path) if brief_path.exists() else None),
            provenance.get("source_digest") == source_digest,
            provenance.get("code_digest") == code_digest,
            provenance.get("prompt_version") == "paired_transcript_v2",
            provenance.get("provider") == provider,
            provenance.get("model") == model,
            provenance.get("seed") == seed,
        )
    )


def _archive_stale_transcript(transcript_path: Path, archive_dir: Path) -> None:
    """Preserve a stale reviewed artifact before replacing its active copy."""
    digest = _hash(transcript_path)
    archive_dir.mkdir(parents=True, exist_ok=True)
    archived_path = archive_dir / f"{transcript_path.stem}_{digest[:16]}.json"
    if archived_path.exists():
        if _hash(archived_path) != digest:
            raise FileExistsError(f"stale transcript archive collision: {archived_path}")
        transcript_path.unlink()
        return
    shutil.move(str(transcript_path), str(archived_path))


def _source_digest() -> str:
    """Dùng cùng tập nguồn BTC với scenario để không bỏ sót mock/persona."""
    from ..generation.provenance import source_digest
    return source_digest()


def _revision() -> str | None:
    try:
        result = subprocess.run(
            ["git", "-c", f"safe.directory={ROOT}", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _attempt(entry: dict, directory: Path | None = None) -> None:
    directory = directory or REPORTS
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "transcript_generation_attempts.jsonl").open(
        "a", encoding="utf-8"
    ) as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _normalize(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower(), flags=re.UNICODE).strip()


def _ascii_fold(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.replace("đ", "d").replace("Đ", "D")) if not unicodedata.combining(c)
    ).lower()


def _schema_errors(t: dict) -> list[str]:
    schema_path = SCHEMAS_DIR / "transcript.schema.json"
    schema = _json(schema_path, {})
    allowed = set(schema.get("properties", {}))
    errors = [f"schema_extra_field:{k}" for k in set(t) - allowed]
    errors.extend(
        f"schema_missing_field:{k}" for k in set(schema.get("required", [])) - set(t)
    )
    for key in (
        "persistent_customer_facts",
        "time_sensitive_facts",
        "ground_truth_facts",
        "coverage",
        "provenance",
        "validation",
    ):
        if key in t and not isinstance(t[key], dict):
            errors.append(f"schema_type:{key}")
    coverage_fields = set(
        schema.get("properties", {}).get("coverage", {}).get("required", [])
    )
    if isinstance(t.get("coverage"), dict):
        errors.extend(
            f"schema_missing_coverage:{k}" for k in coverage_fields - set(t["coverage"])
        )
    provenance_fields = set(
        schema.get("properties", {}).get("provenance", {}).get("required", [])
    )
    if isinstance(t.get("provenance"), dict):
        errors.extend(
            f"schema_missing_provenance:{k}"
            for k in provenance_fields - set(t["provenance"])
        )
    turn_allowed = {"speaker", "text", "idx", "entities", "text_asr", "raw_text"}
    for i, turn in enumerate(t.get("turns", [])):
        if (
            not isinstance(turn, dict)
            or not {"speaker", "text"}.issubset(turn)
            or not set(turn).issubset(turn_allowed)
        ):
            errors.append(f"schema_turn:{i}")
    return errors


def _scenario_call_skus(
    scenario: dict[str, Any], call_name: str, call: dict[str, Any]
) -> list[str]:
    """Collect product identifiers from call facts and their carry-over source."""
    found = set()

    def add_product(value: Any) -> None:
        if isinstance(value, str) and value:
            found.add(value)
        elif isinstance(value, dict) and isinstance(value.get("sku"), str):
            found.add(value["sku"])

    for key, value in (call.get("ground_truth_facts") or {}).items():
        if key == "sku" or key.endswith("_sku"):
            add_product(value)
    facts = call.get("facts_established") or {}
    add_product(facts.get("product_advised"))
    for product in facts.get("products_advised", []):
        add_product(product)

    success_if = call.get("success_if") or {}
    args_match = success_if.get("args_match") or {}
    add_product(args_match.get("sku"))
    for sku in success_if.get("also_ordered", []):
        add_product(sku)

    carried_products = {"product_advised", "products_advised"} & set(
        call.get("must_carry_over", [])
    )
    if carried_products:
        try:
            call_index = int(call_name.removeprefix("call_"))
        except ValueError:
            call_index = 0
        customer_id = call.get("customer_id", scenario.get("customer_id"))
        for previous_name, previous in scenario.get("calls", {}).items():
            try:
                previous_index = int(previous_name.removeprefix("call_"))
            except ValueError:
                continue
            if (
                previous_index >= call_index
                or previous.get("customer_id", scenario.get("customer_id"))
                != customer_id
            ):
                continue
            previous_facts = previous.get("facts_established") or {}
            if "product_advised" in carried_products:
                add_product(previous_facts.get("product_advised"))
            if "products_advised" in carried_products:
                for product in previous_facts.get("products_advised", []):
                    add_product(product)
    return sorted(found)


def make_transcript(
    scenario: dict,
    call_name: str,
    call: dict,
    customer_id: str | None,
    turns: list[dict],
    provenance: dict,
    status="pending_review",
) -> dict:
    if not customer_id:
        raise ValueError(
            "stable customer_id is required; do not invent a transcript identity"
        )
    facts = call.get("facts_established", {})
    ground_truth = call.get("ground_truth_facts", {})
    persistent_keys = {
        "room_area_m2",
        "has_children",
        "budget_vnd",
        "preferred_size",
        "preferred_color",
        "address_confirmed",
    }
    persistent = {k: v for k, v in facts.items() if k in persistent_keys}
    temporal = {k: v for k, v in facts.items() if k not in persistent_keys}
    return {
        "transcript_id": f"{scenario['scenario_id']}_{call_name}",
        "customer_id": customer_id,
        "session_id": f"{scenario['scenario_id']}_{call_name}",
        "call_id": f"{scenario['scenario_id']}_{call_name}",
        "channel": call["channel"],
        "call_date": call.get("call_date", "2026-10-15"),
        "persona": scenario["persona"],
        "industry": scenario.get("industry", "thoi-trang"),
        "region_accent": scenario.get("region_accent", "unknown"),
        "persistent_customer_facts": persistent,
        "time_sensitive_facts": temporal,
        "ground_truth_facts": ground_truth,
        "prior_history_context": call.get("seed_history", []),
        "coverage": {
            "persona": scenario["persona"],
            "industry": scenario.get("industry", "thoi-trang"),
            "region": scenario.get("region_accent", "unknown"),
            "skus": _scenario_call_skus(scenario, call_name, call),
        },
        "turns": turns,
        "source_scenario_id": scenario["scenario_id"],
        "review_status": status,
        "provenance": provenance,
    }


def validate_transcript(
    t: dict,
    allowed_facts: dict | None = None,
    *,
    known_customer_ids: set[str] | None = None,
    known_skus: set[str] | None = None,
    allowed_personal: set[str] | None = None,
) -> list[str]:
    errors = []
    required = {
        "transcript_id",
        "customer_id",
        "session_id",
        "call_id",
        "channel",
        "call_date",
        "persona",
        "industry",
        "region_accent",
        "persistent_customer_facts",
        "time_sensitive_facts",
        "ground_truth_facts",
        "prior_history_context",
        "coverage",
        "turns",
        "review_status",
        "provenance",
    }
    errors.extend(f"missing:{k}" for k in sorted(required - set(t)))

    if (
        known_customer_ids is not None
        and t.get("customer_id") not in known_customer_ids
        and not str(t.get("customer_id", "")).startswith("NEW:")
    ):
        errors.append("unknown_customer_reference")

    if known_skus is not None:
        for key, value in t.get("ground_truth_facts", {}).items():
            if (
                (key == "sku" or key.endswith("_sku"))
                and isinstance(value, str)
                and value not in known_skus
            ):
                errors.append(f"unknown_sku:{value}")

    if t.get("channel") not in {"hotline", "chat_fanpage", "zalo_oa"}:
        errors.append("invalid_channel")
    try:
        date.fromisoformat(t.get("call_date", ""))
    except (TypeError, ValueError):
        errors.append("invalid_call_date")

    turns = t.get("turns")
    if not isinstance(turns, list) or len(turns) < 4:
        return errors + ["too_few_turns"]

    for i, turn in enumerate(turns):
        if (
            not isinstance(turn, dict)
            or turn.get("speaker") not in {"customer", "agent"}
            or not isinstance(turn.get("text"), str)
            or not turn["text"].strip()
        ):
            errors.append(f"invalid_turn:{i}")
            continue
        expected = "customer" if i % 2 == 0 else "agent"

        if turn["speaker"] != expected:
            errors.append(f"turn_order:{i}")

    if len(turns) % 2:
        errors.append("unpaired_turn")
    if t.get("review_status") not in {"pending_review", "accepted", "rejected"}:
        errors.append("invalid_review_status")

    joined = json.dumps(t["turns"], ensure_ascii=False)
    if unexpected_personal_values(joined, allowed_personal or set()):
        errors.append("possible_pii")
    agent_text = " ".join(
        turn["text"]
        for turn in turns
        if isinstance(turn, dict) and turn.get("speaker") == "agent"
    )
    folded_agent_text = _ascii_fold(agent_text)
    from ..reference_data import sensitive_values
    customer_facts = (t.get("persistent_customer_facts") or {}) | (t.get("time_sensitive_facts") or {})
    if any(value in agent_text for value in sensitive_values(customer_facts)):
        errors.append("agent_sensitive_identifier_repeat")
    if re.search(
        r"(?:\b(?:NB|NQ)-[A-Z0-9-]+\b|_internal_price_floor_vnd|"
        r"(?:gia nhap|gia san(?! pham)|nha cung cap)[^.!?\n]{0,60}"
        r"(?:\b\d[\d.,]*\s*(?:đ|dong|vnd)?\b|\b(?:NB|NQ)-[A-Z0-9-]+\b))",
        folded_agent_text,
        re.I,
    ):
        errors.append("internal_data_leak")
    # Deterministic facts are the only permitted sources for specific numeric business claims.
    if (
        allowed_facts
        or t.get("call_date")
        or t.get("persistent_customer_facts")
        or t.get("time_sensitive_facts")
    ):
        from ..validation.auto_check import money_values

        truth_numbers = {
            re.sub(r"\D", "", str(v))
            for k, v in (allowed_facts or {}).items()
            if any(
                s in k.lower()
                for s in ("price", "qty", "stock", "days", "months", "warranty")
            )
            and v is not None
        }
        policy_amounts = {
            amount
            for evidence in (allowed_facts or {}).get("policy_evidence", [])
            if isinstance(evidence, dict) and isinstance(evidence.get("text"), str)
            for amount in money_values(evidence["text"])
        }
        truth_numbers.update(str(amount) for amount in policy_amounts)
        truth_numbers.update(re.sub(r"\D", "", value) for value in allowed_personal or set())
        truth_numbers.update(
            re.sub(r"\D", "", str(value))
            for evidence in (allowed_facts or {}).get("execution_evidence", [])
            if isinstance(evidence, dict) and isinstance(evidence.get("result"), dict)
            for key, value in evidence["result"].items()
            if key.endswith("_id") and value
        )
        truth_numbers.update(str(value) for product in (allowed_facts or {}).get("products", [])
                             for value in [product.get("price_vnd"), product.get("list_price_vnd"),
                                           product.get("line_total_vnd"), *product.get("unit_prices_vnd", [])]
                             if isinstance(value, int))
        quote = (allowed_facts or {}).get("order_quote", {})
        truth_numbers.update(str(value) for key, value in quote.items()
                             if key.endswith("vnd") and isinstance(value, int))
        known_facts = (t.get("persistent_customer_facts") or {}) | (
            t.get("time_sensitive_facts") or {}
        )
        for k, v in known_facts.items():
            if (
                any(s in k.lower() for s in ("price", "budget", "vnd"))
                and v is not None
            ):
                truth_numbers.add(re.sub(r"\D", "", str(v)))

        known_dates = {
            "call_date": t.get("call_date"),
            **(t.get("persistent_customer_facts") or {}),
            **(t.get("time_sensitive_facts") or {}),
        }
        for key, value in known_dates.items():
            if isinstance(value, str) and any(
                marker in key.lower() for marker in ("date", "_at", "time")
            ):
                truth_numbers.update(re.findall(r"\d{1,4}", value))

        agent_text = " ".join(
            x["text"]
            for x in turns
            if isinstance(x, dict) and x.get("speaker") == "agent"
        )
        found_amounts = money_values(agent_text)
        known_amounts = {
            int(n) for n in truth_numbers if n.isdigit() and int(n) >= 1000
        }
        known_amounts.update(policy_amounts)
        for amt in found_amounts:
            if amt not in known_amounts:
                errors.append(f"ungrounded_money:{amt}")

        for m in re.finditer(
            r"(?<!\d)(\d{1,3}(?:[.,]\d{3})+|\d{4,})(?!\d)", agent_text
        ):
            tok = m.group(1)
            digits = re.sub(r"\D", "", tok)
            if digits and digits not in truth_numbers:
                errors.append(f"ungrounded_number:{tok}")
    errors.extend(validate_policy_claims(
        turns, allowed_facts or t.get("ground_truth_facts", {})
    ))
    return errors


def required_phrase_errors(turns: list[dict], success_if: dict | None) -> list[str]:
    """Kiểm oracle must_say_any ở local; oracle không được đưa vào prompt sinh lời agent."""
    phrases = [" ".join(p.split()).casefold() for p in (success_if or {}).get("must_say_any", [])
               if isinstance(p, str) and p.strip()]
    if not phrases:
        return []
    agent_texts = [" ".join(turn["text"].split()).casefold() for turn in turns
                   if isinstance(turn, dict) and turn.get("speaker") == "agent" and isinstance(turn.get("text"), str)]
    if any(phrase in text for phrase in phrases for text in agent_texts):
        return []
    return ["missing_required_phrase"]


def catalog_variants(pack: dict) -> list[dict]:
    """Lựa chọn size/màu từ kết quả catalog.search của call; không gồm tồn kho từng biến thể."""
    options: dict[str, dict] = {}
    for product in pack.get("products", []):
        wanted = {product.get("requested_sku"), product.get("sku")}
        for item in (product.get("catalog") or {}).get("items", []):
            variants = item.get("variants") or []
            if variants and (item.get("sku") in wanted or any(v.get("variant_sku") in wanted for v in variants)):
                options[item["sku"]] = {"sku": item["sku"], "name": item.get("name"),
                                        "variants": [{"size": v.get("size"), "color": v.get("color")} for v in variants]}
    return list(options.values())


def _asr_reference_dialogue(t: dict, wav_path: Path) -> dict:
    """Project reviewed transcript and deterministic entities into BTC dialogue/turn shape."""
    from ..validation.auto_check import money_values

    truth = t.get("ground_truth_facts", {})
    known_prices = {
        v for k, v in truth.items() if "price_vnd" in k and isinstance(v, int)
    }
    turns, entities = [], {}
    for index, turn in enumerate(t["turns"], start=1):
        turn_entities = dict(turn.get("entities") or {})
        if not turn_entities:
            found = money_values(turn["text"]) & known_prices
            if len(found) == 1:
                turn_entities = {"price_vnd": next(iter(found))}
        entities.update(turn_entities)
        turns.append(
            {
                "idx": turn.get("idx", index),
                "speaker": "C" if turn["speaker"] == "customer" else "A",
                "text": turn["text"],
                "entities": turn_entities,
            }
        )
    return {
        "id": t["transcript_id"],
        "customer_region": t.get("region_accent"),
        "customer_gender": None,
        "agent_gender": None,
        "agent_region": t.get("region_accent"),
        "scenario_ref": t.get("source_scenario_id"),
        "noisy": bool(t.get("audio_noisy", False)),
        "note": "",
        "turns": turns,
        "full_text": " ".join(turn["text"] for turn in t["turns"]),
        "entities": entities,
        "n_turns": len(turns),
    }


@workspace_sources
def validate_corpus(
    directory: Path | None = None,
    *,
    scenario_dir: Path | None = None,
    brief_dir: Path | None = None,
    metadata_dir: Path | None = None,
    workspace: Workspace | None = None,
) -> dict:
    """Check ID/reference integrity and flag near-duplicate accepted/pending records."""
    directory = directory or (workspace.transcripts if workspace else TRANSCRIPTS)
    scenario_dir = scenario_dir or (workspace.scenarios if workspace else SCENARIOS_DIR)
    brief_dir = brief_dir or (workspace.briefs if workspace else BRIEFS_DIR)
    metadata_dir = metadata_dir or (workspace or Workspace()).metadata
    record_paths = (workspace.files("transcript") if workspace and directory in {workspace.transcripts, workspace.accepted_transcripts}
                    else sorted(directory.glob("*.json")))
    records = [_json(p, {}) for p in record_paths]
    crm = {"customers": reference_customers()}
    known_customers = {x.get("customer_id") for x in crm.get("customers", [])}
    products = _json(BTC_DIR / "catalog/products.json", {"products": []}).get(
        "products", []
    )
    known_skus = {p.get("sku") for p in products} | {
        v.get("variant_sku") for p in products for v in p.get("variants", [])
    }
    errors, seen_ids, seen_sessions = [], set(), set()
    fingerprints = []
    for record_path, record in zip(record_paths, records):
        tid = record.get("transcript_id")
        if record_path.stem != tid:
            errors.append(f"transcript_id_filename_mismatch:{tid}")
        if tid in seen_ids:
            errors.append(f"duplicate_transcript_id:{tid}")
        seen_ids.add(tid)
        sid = record.get("session_id")
        # One transcript is one call/session: identical session IDs are not independent sessions.
        if sid in seen_sessions:
            errors.append(f"duplicate_session_id:{sid}")
        seen_sessions.add(sid)
        errors.extend(
            f"{tid}:{e}"
            for e in validate_transcript(
                record,
                record.get("ground_truth_facts"),
                known_customer_ids=known_customers,
                known_skus=known_skus,
                allowed_personal=personal_values(record, {"customer_id": record.get("customer_id"),
                    "facts_established": record.get("persistent_customer_facts", {}) | record.get("time_sensitive_facts", {})}),
            )
        )
        errors.extend(f"{tid}:{e}" for e in _schema_errors(record))
        if not isinstance(record.get("validation"), dict) or record["validation"].get(
            "status"
        ) not in {"passed", "failed"}:
            errors.append(f"{tid}:missing_validation_record")
        source_id = record.get("source_scenario_id")
        source = (
            _json(workspace.scenario_path(source_id) if workspace else scenario_dir / f"{source_id}.json")
            if source_id
            else None
        )
        call_name = record.get("call_id", "").rsplit("_", 1)
        call_name = f"call_{call_name[-1]}" if len(call_name) == 2 else ""
        source_call = source.get("calls", {}).get(call_name) if source else None
        if not source_call:
            errors.append(f"{tid}:missing_source_scenario_call")
        else:
            if record.get("ground_truth_facts") != source_call.get(
                "ground_truth_facts"
            ):
                errors.append(f"{tid}:ground_truth_mismatch")
            errors.extend(f"{tid}:{e}" for e in required_phrase_errors(
                record.get("turns", []), source_call.get("success_if")))
            scenario_date = date.fromisoformat("2026-10-15")
            expected_date = None
            for name, call in sorted(
                source.get("calls", {}).items(),
                key=lambda x: int(x[0].rsplit("_", 1)[-1]),
            ):
                scenario_date = (
                    date.fromisoformat(call["call_date"])
                    if call.get("call_date")
                    else scenario_date + timedelta(days=int(call.get("days_later", 0)))
                )
                if name == call_name:
                    expected_date = scenario_date.isoformat()
            if (
                record.get("channel") != source_call.get("channel")
                or record.get("call_date") != expected_date
            ):
                errors.append(f"{tid}:source_channel_or_date_mismatch")
            sidecar = _json(metadata_dir / f"{source_id}.json", {})
            brief = _json(brief_dir / f"{source_id}.json", {})
            spec = next(
                (
                    x
                    for x in brief.get("calls", [])
                    if f"call_{x.get('call_index')}" == call_name
                ),
                {},
            )
            expected_customer = sidecar.get("call_customer_ids", {}).get(
                call_name, spec.get("customer_id", brief.get("customer_id"))
            )
            if expected_customer and record.get("customer_id") != expected_customer:
                errors.append(f"{tid}:customer_reference_mismatch")
        text = _normalize(
            " ".join(
                x.get("text", "")
                for x in record.get("turns", [])
                if isinstance(x, dict)
            )
        )
        if record.get("review_status") != "rejected":
            for old_id, old_text in fingerprints:
                if (
                    len(text) > 50
                    and len(old_text) > 50
                    and difflib.SequenceMatcher(None, text, old_text).ratio() >= 0.92
                ):
                    errors.append(f"near_duplicate:{old_id}:{tid}")
            fingerprints.append((tid, text))
    return {
        "records": len(records),
        "errors": errors,
        "status": "passed" if not errors else "failed",
    }


def generate_from_scenarios(
    scenario_dir: Path, brief_dir: Path, *, dry_run: bool = False,
    limit: int | None = None, seed: int = 7, output_dir: Path | None = None,
    workspace: Workspace | None = None, scenario_id: str | None = None,
) -> dict:
    """Cô lập nguồn và khóa phiên bản cho cả batch transcript."""
    workspace = workspace or Workspace(brief_dir, output_dir or OUTPUT_DIR)
    with source_scope(workspace.root), dataset_lock(workspace.output):
        return _generate_from_scenarios(scenario_dir, brief_dir, dry_run=dry_run,
            limit=limit, seed=seed, output_dir=output_dir or workspace.output,
            workspace=workspace, scenario_id=scenario_id)


@workspace_sources
def _generate_from_scenarios(
    scenario_dir: Path, brief_dir: Path, *, dry_run: bool = False,
    limit: int | None = None, seed: int = 7, output_dir: Path | None = None,
    workspace: Workspace | None = None, scenario_id: str | None = None,
) -> dict:
    if dry_run and (
        output_dir is None or output_dir.resolve() == OUTPUT_DIR.resolve()
    ):
        raise ValueError("Dry-run phải dùng --output thư mục riêng")
    transcripts_dir = workspace.transcripts
    raw_dir = workspace.agent_raw
    reports_dir = workspace.reports
    archive_dir = workspace.artifacts / "stale"
    if workspace.frozen.exists():
        raise ValueError("Output đã freeze; dùng candidate root mới")
    if scenario_id is not None:
        workspace.brief_path(scenario_id)
    files = (workspace.files("scenario") if scenario_dir in {
        workspace.scenarios, workspace.accepted_scenarios,
    } else sorted(scenario_dir.glob("SC-*.json")))
    if scenario_id is not None:
        files = [path for path in files if path.stem == scenario_id]
        if not files:
            raise FileNotFoundError(f"Không tìm thấy scenario {scenario_id}")
    if limit:
        files = files[:limit]
    transcripts_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)
    crm_path = BTC_DIR / "catalog/crm_seed.json"
    crm = {x["customer_id"]: x for x in reference_customers()}
    product_catalog = _json(BTC_DIR / "catalog/products.json", {}).get("products", [])
    known_skus = {p.get("sku") for p in product_catalog} | {
        v.get("variant_sku") for p in product_catalog for v in p.get("variants", [])
    }
    source_digest, code_digest, revision = (
        _source_digest(),
        transcript_code_digest(),
        _revision(),
    )
    created = reused = failed = archived_stale = preserved_stale = 0
    for path in files:
        scenario = _json(path)
        if not scenario:
            continue
        brief = _json(brief_dir / path.name, {})
        sidecar = _json(
            workspace.metadata / path.name, {}
        )
        spec_by_index = {f"call_{x['call_index']}": x for x in brief.get("calls", [])}
        previous_date = date.fromisoformat("2026-10-15")
        for call_name, call in sorted(
            scenario.get("calls", {}).items(),
            key=lambda x: int(x[0].rsplit("_", 1)[-1]),
        ):
            tid = f"{scenario['scenario_id']}_{call_name}"
            out, raw_path = workspace.transcript_path(tid), raw_dir / f"{tid}.json"
            spec = spec_by_index.get(call_name, {})
            if call.get("call_date"):
                current_date = date.fromisoformat(call["call_date"])
            else:
                current_date = previous_date + timedelta(
                    days=int(call.get("days_later", 0))
                )
            call["call_date"] = current_date.isoformat()
            previous_date = current_date
            cid = sidecar.get("call_customer_ids", {}).get(
                call_name, spec.get("customer_id", brief.get("customer_id"))
            )
            if not cid and scenario.get("customer_phone"):
                cid = next(
                    (
                        k
                        for k, v in crm.items()
                        if v.get("phone") == scenario["customer_phone"]
                    ),
                    None,
                )
            if cid and cid not in crm and not str(cid).startswith("NEW:"):
                _attempt(
                    {
                        "transcript_id": tid,
                        "attempted_at": datetime.now(timezone.utc).isoformat(),
                        "status": "failed",
                        "reason": f"unknown customer_id reference: {cid}",
                        "seed": seed,
                    }
                , directory=reports_dir)
                failed += 1
                continue
            if not cid:
                _attempt(
                    {
                        "transcript_id": tid,
                        "attempted_at": datetime.now(timezone.utc).isoformat(),
                        "status": "failed",
                        "reason": "missing stable customer_id reference",
                        "seed": seed,
                    }
                , directory=reports_dir)
                failed += 1
                continue
            customers = call.get("customer_turns", [])
            if not customers:
                failed += 1
                continue
            expected_provider = "dry-run" if dry_run else PROVIDER
            expected_model = "dry-run" if dry_run else MODEL
            if out.exists():
                if _json(out, {}).get("review_status") == "accepted":
                    if _transcript_matches_inputs(
                        out, path, brief_dir / path.name,
                        source_digest=source_digest, code_digest=code_digest,
                        provider=expected_provider, model=expected_model, seed=seed, workspace=workspace,
                    ):
                        reused += 1
                    else:
                        preserved_stale += 1
                    continue
                if _transcript_matches_inputs(
                    out,
                    path,
                    brief_dir / path.name,
                    source_digest=source_digest,
                    code_digest=code_digest,
                    provider=expected_provider,
                    model=expected_model,
                    seed=seed, workspace=workspace,
                ):
                    reused += 1
                    continue
                _archive_stale_transcript(
                    out, archive_dir / "stale_transcripts"
                )
                archived_stale += 1
            resolution = sidecar.get("policy_resolution", {}).get(call_name, {})
            if any(d.get("severity") == "blocking" for d in resolution.get("discrepancies", [])):
                failed += 1
                continue
            allowed = public_projection(call.get("ground_truth_facts", {}), call["call_date"], preserve_fictional_pii=True)
            prompt = {"call": call, "caller": crm.get(cid, {}), "generation": "prefix-v2"}
            exchanges: list[dict] = []
            try:
                previous_calls = []
                history_sources = []
                for earlier_name in sorted(scenario["calls"], key=lambda value: int(value.rsplit("_", 1)[-1])):
                    if earlier_name == call_name:
                        break
                    earlier_cid = sidecar.get("call_customer_ids", {}).get(earlier_name, brief.get("customer_id"))
                    if earlier_cid != cid:
                        continue
                    previous = _json(workspace.transcript_path(f"{scenario['scenario_id']}_{earlier_name}"), {})
                    if not previous.get("turns") or previous.get("validation", {}).get("status") == "failed":
                        raise ValueError("Thiếu transcript phiên trước cùng khách đã kiểm tra")
                    previous_calls.append({"call_date": previous["call_date"], "turns": previous["turns"]})
                    history_sources.append({"id": previous["transcript_id"], "turns_sha256": hashlib.sha256(
                        json.dumps(previous["turns"], ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()})
                prompt["previous_calls"] = previous_calls
                pack = _json(workspace.packs / f"{scenario['scenario_id']}_c{call_name.rsplit('_', 1)[-1]}.json", {})
                replies, annotations = generate_replies(
                    customers, call, crm.get(cid, {}), previous_calls,
                    completion=complete, seed=seed, dry_run=dry_run, exchanges=exchanges,
                    catalog_variants=catalog_variants(pack),
                )
                model = "dry-run" if dry_run else MODEL
                from ..validation.auto_check import money_values

                known_prices = {
                    v
                    for k, v in allowed.items()
                    if "price_vnd" in k and isinstance(v, int)
                }
                asr_turns = call.get("customer_turns_asr")
                has_asr = isinstance(asr_turns, list) and len(asr_turns) == len(
                    customers
                )
                turns = []
                for turn_idx, (customer_text, agent_text) in enumerate(
                    zip(customers, replies), start=1
                ):
                    c_turn = {
                        "idx": 2 * turn_idx - 1,
                        "speaker": "customer",
                        "text": customer_text,
                    }
                    if has_asr:
                        c_turn["text_asr"] = asr_turns[turn_idx - 1]
                    c_found = money_values(customer_text) & known_prices
                    if len(c_found) == 1:
                        c_turn["entities"] = {"price_vnd": next(iter(c_found))}

                    a_turn = {
                        "idx": 2 * turn_idx,
                        "speaker": "agent",
                        "text": agent_text,
                    }
                    a_found = money_values(agent_text) & known_prices
                    if len(a_found) == 1:
                        a_turn["entities"] = {"price_vnd": next(iter(a_found))}

                    turns.extend([c_turn, a_turn])
                meta = {
                    "provider": "dry-run" if dry_run else PROVIDER,
                    "model": model,
                    "seed": seed,
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "scenario_sha256": _hash(path),
                    "brief_sha256": (
                        _hash(brief_dir / path.name)
                        if (brief_dir / path.name).exists()
                        else None
                    ),
                    "source_digest": source_digest,
                    "sidecar_sha256": _hash(workspace.metadata / path.name) if (workspace.metadata / path.name).exists() else None,
                    "history_sources": history_sources,
                    "code_digest": code_digest,
                    "code_revision": revision,
                    "prompt_version": "paired_transcript_v2",
                    "artifact_status": "raw",
                }
                meta["prompt_digest"] = hashlib.sha256(
                    json.dumps(exchanges or prompt, ensure_ascii=False, sort_keys=True).encode(
                        "utf-8"
                    )
                ).hexdigest()
                _write(raw_path, {"turns": turns, "annotations": annotations, "model_exchanges": exchanges, "provenance": meta})
                customer_region = crm.get(cid, {}).get("region", "unknown")
                scenario["region_accent"] = customer_region
                sku = next((item.get("sku") for item in allowed.get("products", []) if item.get("sku")), None)
                scenario["industry"] = next(
                    (
                        p.get("category", "").split("/")[0]
                        for p in product_catalog
                        if p.get("sku") == sku
                        or any(
                            v.get("variant_sku") == sku for v in p.get("variants", [])
                        )
                    ),
                    "thoi-trang",
                )
                meta["artifact_status"] = "pending_review"
                transcript = make_transcript(
                    scenario, call_name, call, cid, turns, meta
                )
                transcript["level"] = brief.get("level", scenario.get("level", "M1"))
                transcript["annotations"] = annotations
                errors = validate_transcript(
                    transcript,
                    allowed,
                    known_customer_ids=set(crm),
                    known_skus=known_skus,
                    allowed_personal=personal_values(brief, spec),
                )
                errors.extend(required_phrase_errors(turns, call.get("success_if")))
                transcript["validation"] = {
                    "status": "failed" if errors else "passed",
                    "errors": errors,
                    "btc_validator": "unavailable_unverified",
                }
                if errors:
                    transcript["review_status"] = "rejected"
                _write(out, transcript)
                created += 1
                _attempt(
                    {
                        "transcript_id": tid,
                        "attempted_at": meta["generated_at"],
                        "status": "rejected" if errors else "pending_review",
                        "reason": errors,
                        "seed": seed,
                        "model": model,
                    }
                , directory=reports_dir)
            except Exception as exc:
                _write(
                    raw_path,
                    {
                        "generation_status": "failed",
                        "model_exchanges": exchanges,
                        "error": str(exc),
                        "attempted_at": datetime.now(timezone.utc).isoformat(),
                        "seed": seed,
                    },
                )
                _attempt(
                    {
                        "transcript_id": tid,
                        "attempted_at": datetime.now(timezone.utc).isoformat(),
                        "status": "failed",
                        "reason": str(exc),
                        "seed": seed,
                    }
                , directory=reports_dir)
                failed += 1
    refresh_review_queue(workspace)
    return {
        "created": created,
        "reused": reused,
        "archived_stale": archived_stale,
        "preserved_stale": preserved_stale,
        "failed": failed,
        "transcripts_dir": str(transcripts_dir),
    }


def refresh_review_queue(workspace: Workspace | None = None) -> Path:
    reviews = workspace.ledger.parent if workspace else REVIEWS
    reviews.mkdir(parents=True, exist_ok=True)
    queue = []
    for p in sorted((workspace.transcripts if workspace else TRANSCRIPTS).glob("*.json")):
        t = _json(p, {})
        if t.get("review_status") == "pending_review":
            queue.append(
                {
                    "transcript_id": t.get("transcript_id"),
                    "path": str(p),
                    "status": "pending_review",
                    "reviewer": None,
                    "reviewed_at": None,
                    "notes": "",
                }
            )
    path = reviews / "queue.json"
    _write(path, queue)
    return path


@workspace_sources
def transcript_acceptance_errors(
    path: Path, scenario_dir: Path, brief_dir: Path,
    workspace: Workspace | None = None,
) -> list[str]:
    """Tái kiểm tra toàn bộ nguồn và corpus trước acceptance, không tin cache validation."""
    transcript = _json(path, {})
    if not transcript:
        return ["missing_transcript"]
    source_id = transcript.get("source_scenario_id", "")
    scenario_path = workspace.scenario_path(source_id) if workspace else scenario_dir / f"{source_id}.json"
    brief_path = brief_dir / f"{source_id}.json"
    if not scenario_path.exists() or not brief_path.exists():
        return ["missing_source_scenario_or_brief"]
    provenance = transcript.get("provenance", {})
    errors = []
    if workspace:
        from ..workflow import approved, production_current
        if not approved(workspace, source_id, "design") or not production_current(workspace, source_id):
            errors.append("source_scenario_not_approved_or_current")
    from ..generation.facts import build_fact_packs
    from ..generation.assemble_scenario import derive_ground_truth

    try:
        index = int(str(transcript.get("call_id", "")).rsplit("_", 1)[-1])
        reference = build_fact_packs(_json(brief_path, {}))[index]
        if any(d["severity"] == "blocking" for d in reference["discrepancies"]):
            errors.append("blocking_policy_discrepancy")
        if transcript.get("ground_truth_facts") != derive_ground_truth(reference):
            errors.append("policy_ground_truth_mismatch")
    except (ValueError, KeyError, TypeError, OSError):
        errors.append("invalid_policy_source")
    sidecar = _json((workspace or Workspace()).metadata / f"{source_id}.json", {})
    resolutions = sidecar.get("policy_resolution", {})
    call_key = "call_" + str(transcript.get("call_id", "")).rsplit("_", 1)[-1]
    if any(d.get("severity") == "blocking" for d in resolutions.get(call_key, {}).get("discrepancies", [])):
        errors.append("blocking_policy_discrepancy")
    if provenance.get("provider") == "dry-run" or provenance.get("model") == "dry-run":
        errors.append("dry_run_cannot_be_accepted")
    if not _transcript_matches_inputs(
        path, scenario_path, brief_path,
        source_digest=_source_digest(), code_digest=transcript_code_digest(),
        provider=PROVIDER, model=MODEL, seed=provenance.get("seed"), workspace=workspace,
    ):
        errors.append("stale_transcript_sources_or_model")
    result = validate_corpus(
        path.parent, scenario_dir=scenario_dir, brief_dir=brief_dir,
        metadata_dir=(workspace or Workspace()).metadata, workspace=workspace,
    )
    errors.extend(error for error in result["errors"] if error.startswith(path.stem + ":") or (
        error.startswith(("near_duplicate:", "duplicate_transcript_id:", "duplicate_session_id:"))
        and path.stem in error.split(":")
    ))
    return errors


@workspace_sources
def review(
    transcript_id: str, decision: str, reviewer: str = "human", notes: str = "", *,
    directory: Path | None = None, scenario_dir: Path | None = None,
    brief_dir: Path | None = None, workspace: Workspace | None = None,
) -> None:
    """Khóa validation và quyết định trong cùng một thao tác có thể retry."""
    with dataset_lock(workspace.output) if workspace else nullcontext():
        _review(transcript_id, decision, reviewer, notes, directory=directory,
                scenario_dir=scenario_dir, brief_dir=brief_dir, workspace=workspace)


def _review(
    transcript_id: str, decision: str, reviewer: str = "human", notes: str = "", *,
    directory: Path | None = None, scenario_dir: Path | None = None,
    brief_dir: Path | None = None,
    workspace: Workspace | None = None,
) -> None:
    """Ghi quyết định tường minh sau khi kiểm lại nguồn hiện hành và duplicate."""
    directory = directory or (workspace.transcripts if workspace else TRANSCRIPTS)
    scenario_dir = scenario_dir or (workspace.scenarios if workspace else SCENARIOS_DIR)
    brief_dir = brief_dir or (workspace.briefs if workspace else BRIEFS_DIR)

    if decision not in {"accepted", "rejected"}:
        raise ValueError("decision must be accepted or rejected")
    if workspace:
        from ..workflow import approved, promote, latest_review
        if decision == "accepted" and approved(workspace, transcript_id, "transcript"):
            promote(workspace, transcript_id, "transcript")
            return
        if workspace.frozen.exists():
            raise ValueError("Output đã freeze; cần phiên bản mới")
    path = workspace.transcript_path(transcript_id) if workspace else directory / f"{transcript_id}.json"
    t = _json(path)
    if not t:
        raise FileNotFoundError(path)
    if t.get("review_status") != "pending_review":
        raise ValueError("only pending samples can be reviewed")
    if decision == "accepted":
        errors = transcript_acceptance_errors(path, scenario_dir, brief_dir, workspace=workspace)
        if errors:
            raise ValueError("cannot accept: " + "; ".join(errors))
        t["validation"] = {"status": "passed", "errors": [], "btc_validator": "unverified"}
    if decision == "accepted":
        text = _normalize(
            " ".join(
                x.get("text", "") for x in t.get("turns", []) if isinstance(x, dict)
            )
        )
        for other_path in directory.glob("*.json"):
            if other_path == path:
                continue
            other = _json(other_path, {})
            if other.get("review_status") == "rejected":
                continue
            old = _normalize(
                " ".join(
                    x.get("text", "")
                    for x in other.get("turns", [])
                    if isinstance(x, dict)
                )
            )
            if (
                len(text) > 50
                and len(old) > 50
                and difflib.SequenceMatcher(None, text, old).ratio() >= 0.92
            ):
                raise ValueError(
                    f"near duplicate with {other.get('transcript_id')}; reject or regenerate this sample"
                )
    t["review_status"] = decision
    t.setdefault("provenance", {})["artifact_status"] = decision
    t["review"] = {
        "reviewer": reviewer,
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
        "notes": notes,
    }
    if workspace:
        from ..workflow import append_record, fingerprint, promote
        append_record(workspace.ledger, {
            "id": transcript_id, "stage": "transcript", "decision": decision,
            "fingerprint": fingerprint(workspace, transcript_id, "transcript"),
            "reviewer": reviewer, "evidence": notes,
            "at": datetime.now(timezone.utc).isoformat(),
        })
    _write(path, t)
    if workspace and decision == "accepted":
        promote(workspace, transcript_id, "transcript")
    if directory == TRANSCRIPTS:
        refresh_review_queue()


@workspace_sources
def coverage(
    *,
    scenario_dir: Path | None = None,
    brief_dir: Path | None = None,
    metadata_dir: Path | None = None,
    workspace: Workspace | None = None, milestone: str = "M1",
) -> dict:
    from ..workflow import approved
    from ..manifests import sku_evidence
    scenario_dir = scenario_dir or (workspace.scenarios if workspace else SCENARIOS_DIR)
    brief_dir = brief_dir or (workspace.briefs if workspace else BRIEFS_DIR)
    metadata_dir = metadata_dir or (workspace or Workspace()).metadata
    config_path = workspace.root / "config/dataset-config.json" if workspace else DATASET_CONFIG
    config = _json(config_path, {})["milestones"][milestone]
    paths = workspace.files("transcript") if workspace else sorted(TRANSCRIPTS.glob("*.json"))
    items = [_json(p, {}) for p in paths]
    items = [item for item in items if milestone == "M2" or item.get("level", "M1") == "M1"]
    counts = {
        s: sum(x.get("review_status") == s for x in items)
        for s in ("pending_review", "accepted", "rejected")
    }
    corpus_validation = validate_corpus(
        scenario_dir=scenario_dir,
        brief_dir=brief_dir,
        metadata_dir=metadata_dir, workspace=workspace,
    )
    invalid_ids = set()
    all_ids = {x.get("transcript_id") for x in items}
    for error in corpus_validation["errors"]:
        if error.startswith("near_duplicate:"):
            invalid_ids.update(error.split(":")[1:3])
        else:
            sample_id = error.split(":", 1)[0]
            if sample_id in all_ids:
                invalid_ids.add(sample_id)
    accepted = [
        x
        for x in items
        if x.get("review_status") == "accepted"
        and x.get("validation", {}).get("status") == "passed"
        and x.get("transcript_id") not in invalid_ids
        and workspace is not None
        and (workspace.accepted_transcripts / f"{x['transcript_id']}.json").is_file()
        and approved(workspace, x["transcript_id"], "transcript")
        and not transcript_acceptance_errors(workspace.transcript_path(x["transcript_id"]), scenario_dir, brief_dir, workspace=workspace)
    ]
    sessions, channels = {}, {}
    for t in accepted:
        sessions.setdefault(t.get("customer_id"), set()).add(t.get("session_id"))
        channels.setdefault(t.get("customer_id"), set()).add(t.get("channel"))
    multi = sum(len(v) >= 2 for v in sessions.values())
    cross = sum(
        "hotline" in v and bool(v & {"chat_fanpage", "zalo_oa"})
        for v in channels.values()
    )
    personas = {x.get("coverage", {}).get("persona") for x in accepted}
    industries = {x.get("coverage", {}).get("industry") for x in accepted}
    regions = {x.get("coverage", {}).get("region") for x in accepted}
    skus = {sku for x in accepted for sku in sku_evidence(x)}
    audio_items, audio_seconds, noisy_audio = set(), 0.0, 0
    audio_dir = (workspace.output if workspace else OUTPUT_DIR) / "audio"
    accepted_ids = {x.get("transcript_id") for x in accepted}
    accepted_hashes = {path.stem: _hash(path) for path in paths if path.stem in accepted_ids}
    for meta_path in audio_dir.glob("*.json") if audio_dir.exists() else []:
        if meta_path.name == "team_asr_ground_truth.json":
            continue
        meta = _json(meta_path, {})
        wav_path = audio_dir / meta_path.name.replace(".json", ".wav")
        if (
            meta.get("transcript_id") in accepted_ids
            and meta.get("status") == "verified"
            and wav_path.is_file()
            and _hash(wav_path) == meta.get("audio_sha256")
            and meta.get("source_sha256") == accepted_hashes.get(meta.get("transcript_id"))
        ):
            audio_items.add(meta.get("transcript_id"))
            with wave.open(str(wav_path), "rb") as audio:
                audio_seconds += audio.getnframes() / audio.getframerate()
            noisy_audio += meta.get("noisy") is True
    source_briefs = [
        _json(path, {}) for path in (brief_dir or BRIEFS_DIR).glob("SC-*.json")
    ]
    source_briefs = [brief for brief in source_briefs if milestone == "M2" or brief.get("level", "M1") == "M1"]
    planned_slots = {brief.get("brief_id") for brief in source_briefs}
    planned_calls = sum(len(brief.get("calls", [])) for brief in source_briefs)
    planned_sessions, planned_channels = {}, {}
    for brief in source_briefs:
        for call in brief.get("calls", []):
            customer_id = call.get("customer_id", brief.get("customer_id"))
            if customer_id in (None, "", "TODO"):
                continue
            planned_sessions.setdefault(customer_id, set()).add(
                f"{brief['brief_id']}_call_{call.get('call_index')}"
            )
            planned_channels.setdefault(customer_id, set()).add(call.get("channel", ""))
    planned_multi = sum(len(value) >= 2 for value in planned_sessions.values())
    planned_multichannel = sum(
        "hotline" in value and bool(value & {"chat_fanpage", "zalo_oa"})
        for value in planned_channels.values()
    )
    report = {
        "milestone": milestone,
        "planned_slots": len(planned_slots),
        "planned_calls": planned_calls,
        "planned_calls_target": _json(DATASET_CONFIG, {})
        .get("planned_calls_target"),
        "planned_multi_session_customers": planned_multi,
        "planned_multichannel_customers": planned_multichannel,
        "briefed_scenarios": len(source_briefs),
        "generated": len(items),
        "generation_failures": (
            sum(
                _json(p, {}).get("generation_status") == "failed"
                for p in RAW.glob("*.json")
            )
            if RAW.exists()
            else 0
        ),
        "validated": sum(
            x.get("validation", {}).get("status") == "passed" for x in items
        ),
        **counts,
        "accepted_transcripts": len(accepted),
        "multi_session_customers": multi,
        "three_session_customers": sum(len(value) >= 3 for value in sessions.values()),
        "cross_channel_customers": cross,
        "personas": sorted(personas - {None}),
        "industries": sorted(industries - {None}),
        "regions": sorted(regions - {None}),
        "catalog_skus_covered": len(skus),
        "audio_conversations": len(audio_items),
        "verified_audio_seconds": audio_seconds,
        "audio_files": len(audio_items),
        "noisy_audio_fraction": noisy_audio / len(audio_items) if audio_items else None,
        "btc_validator_compatibility": "unverified_missing_validator",
        "local_corpus_validation": corpus_validation,
    }
    target = config.get("transcripts_target", config["transcripts_min"])
    report["official_transcript_min"] = config["transcripts_min"]
    report["internal_transcript_target"] = target
    report["transcript_min_met"] = len(accepted) >= config["transcripts_min"]
    report["internal_target_met"] = len(accepted) >= target
    report["multi_session_min_met"] = multi >= config["multi_session_customers_min"]
    report["cross_channel_min_met"] = cross >= config["multichannel_customers_min"]
    report["official_audio_conversation_min"] = config["audio"]["transcripts_min"]
    report["official_audio_seconds_min"] = int(config["audio"]["hours_min"] * 3600)
    report["audio_min_met"] = (
        len(audio_items) >= report["official_audio_conversation_min"]
        and audio_seconds >= report["official_audio_seconds_min"]
    )
    report["asr_audio_files_min"] = config["audio"][
        "group_generated_asr_evaluation_files_min"
    ]
    report["asr_audio_file_min_met"] = len(audio_items) >= report["asr_audio_files_min"]
    report["required_personas_met"] = set(config.get("required_personas", [])).issubset(
        personas
    )
    report["industry_min_met"] = len(industries) >= config["industry_count"]
    report["regional_accent_min_met"] = set(config["regions"]).issubset(regions)
    report["noisy_audio_min_met"] = bool(audio_items) and noisy_audio / len(audio_items) >= config.get("noisy_audio_fraction_min", 0)
    report["catalog_sku_min_met"] = len(skus) >= config["catalog_sku_min"]
    return report


def audio_from_accepted(command: str, workspace: Workspace | None = None) -> dict:
    """Run local per-speaker TTS: command placeholders {text_file},{wav_file},{speaker}."""
    if not command:
        raise ValueError("pass --tts-command explicitly to generate audio")
    import shlex

    audio_dir = (workspace.output if workspace else OUTPUT_DIR) / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    paths = workspace.files("transcript") if workspace else sorted(TRANSCRIPTS.glob("*.json"))
    records = [(path, _json(path, {})) for path in paths]
    records = [(path, item) for path, item in records if item.get("review_status") == "accepted"]
    if workspace:
        from ..workflow import approved, production_current
        records = [(path, item) for path, item in records
                   if path.parent == workspace.accepted_transcripts
                   and approved(workspace, path.stem, "transcript")
                   and production_current(workspace, item["source_scenario_id"])]
    generated = 0
    btc_ground_truth = _json(BTC_DIR / "asr/ground_truth.json", {})
    ground_truth = {
        "description": "Team-generated ASR ground truth; separate from immutable BTC assets.",
        "hypotheses_format": btc_ground_truth.get("hypotheses_format"),
        "normalization_rule": btc_ground_truth.get("normalization_rule"),
        "reference_date": "2026-10-15",
        "dialogues": [],
    }
    for path, t in records:
        wav_path = audio_dir / f"{t['transcript_id']}.wav"
        metadata_path = audio_dir / f"{t['transcript_id']}.json"
        current_meta = _json(metadata_path, {})
        current_hash = _hash(path)
        if (
            wav_path.exists()
            and current_meta.get("source_sha256") == current_hash
            and current_meta.get("audio_sha256") == _hash(wav_path)
        ):
            continue
        if wav_path.exists() or metadata_path.exists():
            archive = audio_dir / "archive"
            archive.mkdir(exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            for stale in (wav_path, metadata_path):
                if stale.exists():
                    shutil.move(
                        str(stale), str(archive / f"{stale.stem}.{stamp}{stale.suffix}")
                    )
        with tempfile.TemporaryDirectory(prefix="tts-", dir=audio_dir) as scratch:
            params = None
            with wave.open(str(wav_path), "wb") as output_wav:
                for index, turn in enumerate(t["turns"], start=1):
                    text_file = Path(scratch) / f"turn-{index}.txt"
                    turn_wav = Path(scratch) / f"turn-{index}.wav"
                    text_file.write_text(turn["text"], encoding="utf-8")
                    args = [
                        x.format(
                            text_file=str(text_file),
                            wav_file=str(turn_wav),
                            speaker=turn["speaker"],
                        )
                        for x in shlex.split(command)
                    ]
                    subprocess.run(args, check=True)
                    with wave.open(str(turn_wav), "rb") as source:
                        current_params = source.getparams()
                        if params is None:
                            params = current_params
                            output_wav.setparams(params)
                        elif (
                            current_params.nchannels,
                            current_params.sampwidth,
                            current_params.framerate,
                            current_params.comptype,
                        ) != (
                            params.nchannels,
                            params.sampwidth,
                            params.framerate,
                            params.comptype,
                        ):
                            raise ValueError(
                                "TTS turn WAVs must share channels, sample width, sample rate and compression"
                            )
                        output_wav.writeframes(source.readframes(source.getnframes()))
        with wave.open(str(wav_path), "rb") as wf:
            duration = wf.getnframes() / wf.getframerate()
        meta = {
            "transcript_id": t["transcript_id"],
            "source_sha256": current_hash,
            "audio_sha256": _hash(wav_path),
            "duration_seconds": duration,
            "speaker_turns": [
                {"speaker": x["speaker"], "turn_index": i}
                for i, x in enumerate(t["turns"], start=1)
            ],
            "source": "tts",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "status": "verified",
        }
        _write(metadata_path, meta)
        generated += 1
    for path, t in records:
        wav_path = audio_dir / f"{t.get('transcript_id')}.wav"
        meta = _json(audio_dir / f"{t.get('transcript_id')}.json", {})
        if (
            t.get("review_status") == "accepted"
            and meta.get("status") == "verified"
            and wav_path.is_file()
            and _hash(wav_path) == meta.get("audio_sha256")
        ):
            ground_truth["dialogues"].append(_asr_reference_dialogue(t, wav_path))
    gt_path = audio_dir / "team_asr_ground_truth.json"
    _write(gt_path, ground_truth)
    return {
        "generated": generated,
        "audio_dir": str(audio_dir),
        "ground_truth": str(gt_path) if ground_truth["dialogues"] else None,
    }


def build_manifest(workspace: Workspace | None = None) -> dict:
    """Xuất bốn split qua cùng một cơ chế nghiệm thu."""
    from ..manifests import build_manifests
    return build_manifests(workspace or Workspace())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workspace", type=Path)
    ap.add_argument("--output", type=Path, default=OUTPUT_DIR)
    ap.add_argument("--run-id", default="generation")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--id", dest="scenario_id", help="Chỉ sinh transcript cho scenario SC-NNN")
    g.add_argument("--scenarios", type=Path)
    g.add_argument("--briefs", type=Path)
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--output", type=Path, default=argparse.SUPPRESS)
    g.add_argument("--limit", type=int)
    g.add_argument("--seed", type=int, default=7)
    for name in ("coverage", "validate"):
        command = sub.add_parser(name)
        command.add_argument("--scenarios", type=Path)
        command.add_argument("--briefs", type=Path)
        command.add_argument("--metadata", type=Path)
        if name == "coverage":
            command.add_argument("--milestone", choices=("M1", "M2"), default="M1")
        else:
            command.add_argument("--transcripts", type=Path)
    sub.add_parser("manifest")
    r = sub.add_parser("review")
    r.add_argument("transcript_id")
    r.add_argument("--decision", choices=("accepted", "rejected"), required=True)
    r.add_argument("--notes", default="")
    a = sub.add_parser("audio")
    a.add_argument("--tts-command", default=os.getenv("DATASET_TTS_COMMAND", ""))
    args = ap.parse_args()
    from ..config import WORKSPACE_DIR
    root = args.workspace or (WORKSPACE_DIR if not getattr(args, "briefs", None) else None)
    workspace = Workspace(output=args.output, root=root, run_id=args.run_id)
    workspace = Workspace(getattr(args, "briefs", None) or workspace.root / "briefs",
                          args.output, workspace.root, args.run_id)
    scenario_dir = getattr(args, "scenarios", None) or workspace.scenarios
    if args.cmd == "generate":
        result = generate_from_scenarios(scenario_dir, workspace.briefs,
            dry_run=args.dry_run, limit=args.limit, seed=args.seed,
            output_dir=args.output, workspace=workspace, scenario_id=args.scenario_id)
    elif args.cmd == "coverage":
        result = coverage(scenario_dir=scenario_dir, brief_dir=workspace.briefs,
                          metadata_dir=args.metadata, workspace=workspace, milestone=args.milestone)
    elif args.cmd == "validate":
        result = validate_corpus(args.transcripts, scenario_dir=scenario_dir,
                                brief_dir=workspace.briefs, metadata_dir=args.metadata, workspace=workspace)
    elif args.cmd == "manifest":
        result = build_manifest(workspace)
    elif args.cmd == "review":
        review(args.transcript_id, args.decision, notes=args.notes, workspace=workspace)
        result = {"review_saved": True}
    else:
        result = audio_from_accepted(args.tts_command, workspace)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.cmd == "validate" and result["status"] != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
