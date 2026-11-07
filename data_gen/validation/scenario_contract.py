"""Kiểm tra contract scenario và public sample BTC, không điều phối generation."""

from __future__ import annotations

import json
from pathlib import Path

from ..config import BTC_DIR
from ..generation.scenario_metadata import hard_case_label
from ..generation.assemble_scenario import derive_ground_truth, derive_success_if
from ..generation.facts import build_fact_packs


def validate_scenario_contract(directory: Path, briefs_dir: Path, scenario_id: str | None = None) -> None:
    """Validate the generated JSON against the BTC public-sample contract."""
    required_root_fields = {"scenario_id", "level", "persona", "hard_case", "customer_phone", "customer_name", "honorific", "notes", "calls"}
    allowed_call_fields = {
        "call_date", "days_later", "channel", "channel_identity", "customer_goal", "customer_turns",
        "customer_turns_asr", "input_mode", "seed_history", "facts_established", "must_carry_over",
        "must_not_ask", "success_if", "ground_truth_facts", "memory_expectation", "expected_outcome",
    }
    required_call_fields = {"channel", "channel_identity", "customer_turns", "success_if", "ground_truth_facts"}
    crm_customers = json.loads((BTC_DIR / "catalog/crm_seed.json").read_text(encoding="utf-8"))["customers"]
    for path in sorted(directory.glob(f"{scenario_id}.json" if scenario_id else "*.json")):
        if not (briefs_dir / path.name).exists():
            continue  # Orphaned legacy output is reported separately and never counts toward acceptance.
        scenario = json.loads(path.read_text(encoding="utf-8"))
        if not (scenario.get("scenario_id", "").startswith("SC-") and scenario["scenario_id"][3:].isdigit()):
            if not scenario.get("scenario_id", "").startswith("SC-DEMO-"):
                raise ValueError(f"{path.name}: scenario_id must use SC-NNN")
        if scenario.get("scenario_id") != path.stem:
            raise ValueError(f"{path.name}: filename must match scenario_id")
        if set(scenario) != required_root_fields:
            raise ValueError(f"{path.name}: root fields differ from public_sample contract; extras={sorted(set(scenario) - required_root_fields)} missing={sorted(required_root_fields - set(scenario))}")
        if not isinstance(scenario.get("calls"), dict) or not scenario["calls"]:
            raise ValueError(f"{path.name}: calls must be a non-empty object")
        for name, call in scenario["calls"].items():
            extra_fields = set(call) - allowed_call_fields
            if extra_fields:
                raise ValueError(f"{path.name}:{name}: unsupported call fields {sorted(extra_fields)}")
            missing = required_call_fields - set(call)
            if missing:
                raise ValueError(f"{path.name}:{name}: missing {sorted(missing)}")
            if not isinstance(call["customer_turns"], list) or not call["customer_turns"]:
                raise ValueError(f"{path.name}:{name}: customer_turns must be non-empty")
            asr_turns = call.get("customer_turns_asr")
            if call.get("input_mode", "clean") != "clean" and (not isinstance(asr_turns, list) or len(asr_turns) != len(call["customer_turns"])):
                raise ValueError(f"{path.name}:{name}: customer_turns_asr must be present and match clean turn count")
            if isinstance(asr_turns, list) and any(not isinstance(turn, str) or not turn.strip() for turn in asr_turns):
                raise ValueError(f"{path.name}:{name}: customer_turns_asr contains an empty/non-string turn")
            if not call["channel_identity"]:
                raise ValueError(f"{path.name}:{name}: channel_identity is empty")
            if not isinstance(call.get("ground_truth_facts"), dict):
                raise ValueError(f"{path.name}:{name}: ground_truth_facts must be a deterministic object")
            if name == "call_1" and (not isinstance(call.get("customer_goal"), str) or not call["customer_goal"].strip()):
                raise ValueError(f"{path.name}:call_1: customer_goal is required")
        brief = json.loads((briefs_dir / path.name).read_text(encoding="utf-8"))
        if scenario.get("scenario_id") != brief.get("brief_id"):
            raise ValueError(f"{path.name}: scenario_id does not match brief_id")
        expected_hard_case = hard_case_label(brief.get("hard_case_tags", []))
        if scenario.get("hard_case") != expected_hard_case or len(scenario["calls"]) != len(brief.get("calls", [])):
            raise ValueError(f"{path.name}: scenario hard-case/call count differs from its brief")
        reference_packs = build_fact_packs(brief)
        for index, spec in enumerate(brief["calls"], start=1):
            generated = scenario["calls"].get(f"call_{index}", {})
            pack = reference_packs[spec["call_index"]]
            if any(d["severity"] == "blocking" for d in pack.get("discrepancies", [])):
                raise ValueError(f"{path.name}:call_{index}: policy/oracle còn blocking discrepancy")
            if generated.get("ground_truth_facts") != derive_ground_truth(pack):
                raise ValueError(f"{path.name}:call_{index}: ground_truth_facts khác policy/tool hiện hành")
            expected_turns = spec.get("expected_customer_turns")
            if expected_turns is not None and (
                not isinstance(expected_turns, int)
                or not 4 <= expected_turns <= 8
                or len(generated.get("customer_turns", [])) != expected_turns
            ):
                raise ValueError(
                    f"{path.name}:call_{index}: customer_turns must match the brief count "
                    f"({expected_turns})"
                )
            channel = spec.get("channel", brief.get("channel", "hotline"))
            identity_key = {"hotline": "phone", "chat_fanpage": "fb_id", "zalo_oa": "zalo_id"}[channel]
            caller_id = spec.get("customer_id", brief.get("customer_id"))
            crm_customer = next((item for item in crm_customers if item["customer_id"] == caller_id), {})
            expected_identity = spec.get("channel_identity") or crm_customer.get(identity_key)
            if generated.get("channel") != channel or generated.get("channel_identity") != expected_identity:
                raise ValueError(f"{path.name}:call_{index}: channel identity differs from brief")
            if spec.get("success_if") and generated.get("success_if") != derive_success_if(spec, pack):
                raise ValueError(f"{path.name}:call_{index}: success_if differs from brief")


def validate_btc_contracts() -> None:
    """Fail early when the reference evaluator/simulator/public samples are unavailable."""
    evaluator = BTC_DIR / "eval" / "reference_eval.py"
    simulator_spec = BTC_DIR / "simulator" / "customer_simulator_spec.md"
    personas_path = BTC_DIR / "simulator" / "personas.json"
    public_dir = BTC_DIR / "test_set" / "public_sample"
    for path in (evaluator, simulator_spec, personas_path):
        if not path.exists():
            raise FileNotFoundError(f"Missing BTC contract input: {path}")
    samples = sorted(public_dir.glob("*.json"))
    if len(samples) < 7:
        raise ValueError(f"Expected at least 7 public samples, found {len(samples)}")
    personas = {
        item["persona_id"]
        for item in json.loads(personas_path.read_text(encoding="utf-8"))["personas"]
    }
    for path in samples:
        sample = json.loads(path.read_text(encoding="utf-8"))
        if sample.get("level") not in {"M1", "M2"} or sample.get("persona") not in personas:
            raise ValueError(f"{path.name}: invalid public-sample level/persona")
        if not isinstance(sample.get("calls"), dict) or not sample["calls"]:
            raise ValueError(f"{path.name}: calls must be an object")
