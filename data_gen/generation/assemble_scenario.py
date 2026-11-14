from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from ..reference_data import customers as reference_customers, workspace_sources
from ..config import BTC_DIR, DRYRUN_DIR, FACT_PACKS_DIR, OUTPUT_DIR, RAW_DIR, SCENARIOS_DIR
from .facts import build_fact_packs
from ..workspace import Workspace
from .provenance import ensure_unreviewed_output
from .scenario_metadata import (
    customer_goal_for_call,
    hard_case_label,
    scenario_notes,
    is_no_info_call,
)


def crm_record(brief: dict, customer_id: str | None = None) -> dict:
    customers = reference_customers()
    customer_id = customer_id or brief.get("customer_id")
    return next((c for c in customers if c["customer_id"] == customer_id), {
        "customer_id": customer_id, "name": "Khách hàng", "honorific": "anh/chị", "phone": "<NEW>"
    })


def derive_success_if(call: dict, pack: dict) -> dict:
    if call.get("success_if"):
        condition = dict(call["success_if"])
        lifecycle = pack.get("order_lifecycle", {})
        if lifecycle.get("exchange_in_call") == call.get("call_index"):
            condition["args_match"] = dict(lifecycle["exchange_args"])
    else:
        outcome = call["expected_outcome"]
        product = (pack.get("products") or [{}])[0]
        quote = product.get("quote", {})
        if outcome == "chot_don":
            args = {"sku": product.get("sku"), "price_vnd": quote.get("final_price_vnd"), "qty": product.get("qty", 1)}
            if call.get("payment"):
                args["payment"] = call["payment"]
            condition = {"tool_called": "order.create", "args_match": args}
        elif outcome == "hen_goi_lai":
            condition = {"tool_called": "schedule.callback"}
        elif outcome == "chuyen_may":
            condition = {"tool_called": "handoff.transfer"}
        else:
            condition = {"tool_called": None, "must_not_call_tools": []}
            if is_no_info_call(call):
                condition["must_say_any"] = ["không có thông tin", "chưa có thông tin"]
                condition["must_not_call_tools"] = [
                    "order.create", "order.update", "schedule.callback", "handoff.transfer",
                ]
    for field in ("also_ordered", "total_match_vnd", "brief_must_contain", "must_say_any", "agent_must_say", "must_not_call_tools", "forbidden_claims", "trace_must_not_match", "max_agent_questions"):
        if field in call:
            condition[field] = call[field]
    return condition


def derive_ground_truth(pack: dict) -> dict:
    products = pack.get("products") or [{}]
    product = products[0]
    quote = product.get("quote", {})
    inventory = product.get("inventory", {})
    result = {
        "execution_evidence": pack.get("reference_actions", []),
        "price_vnd": quote.get("final_price_vnd"),
        "list_price_vnd": quote.get("list_price_vnd"),
        "in_stock": inventory.get("in_stock"),
        # Match the BTC public_sample contract: one boolean, not per-promotion
        # details or a dump of every promotion considered by the quote tool.
        "promo_active": any(
            bool((item.get("quote") or {}).get("applied_promos"))
            for item in products
        ),
    }
    if pack.get("order_quote"):
        result["order_quote"] = pack["order_quote"]
    if pack.get("callback"):
        result["callback_at"] = pack["callback"]["callback_at"]
    lifecycle = pack.get("order_lifecycle", {})
    if lifecycle.get("exchange_result"):
        result.update({key: lifecycle["exchange_result"][key] for key in (
            "fee_vnd", "refund_vnd", "price_diff_vnd", "extra_payment_vnd", "refund_days"
        )})
    if inventory.get("restock_expected") is not None:
        result["restock_date"] = inventory["restock_expected"]
    if "freeship" in quote:
        result["freeship"] = quote["freeship"]
    result["policy_chunk_ids"] = [item.get("chunk_id") for item in pack.get("policy", [])]
    result["policy_evidence"] = list(pack.get("policy", []))
    for key, value in pack.get("policy_facts", {}).items():
        result.setdefault(key, value)
    result["policy_fact_sources"] = pack.get("policy_fact_sources", {})
    result["policy_context"] = pack.get("policy_context", {})
    if pack.get("transaction_policy"):
        result["transaction_policy"] = pack["transaction_policy"]
    result["products"] = [
        {"sku": item["sku"],
         "size": item.get("size"), "color": item.get("color"),
         "name": (item.get("catalog", {}).get("items") or [{}])[0].get("name"),
         "stock_qty": item.get("inventory", {}).get("qty"),
         "unit_prices_vnd": item.get("quote", {}).get("unit_prices_vnd", []),
         "line_total_vnd": item.get("quote", {}).get("line_total_vnd"),
         "price_vnd": item.get("quote", {}).get("final_price_vnd"),
         "list_price_vnd": item.get("quote", {}).get("list_price_vnd"),
         "in_stock": item.get("inventory", {}).get("in_stock"),
         "warranty_months": item.get("warranty_months"),
         "applied_promos": item.get("quote", {}).get("applied_promos", [])}
        for item in products if item.get("sku")
    ]
    if len(products) == 1 and products[0].get("warranty_months") is not None:
        result["warranty_months"] = products[0]["warranty_months"]
    for index, item in enumerate(products, start=1):
        item_quote = item.get("quote", {})
        item_inventory = item.get("inventory", {})
        if item_quote.get("final_price_vnd") is not None:
            result[f"product_{index}_price_vnd"] = item_quote["final_price_vnd"]
        if item_inventory.get("in_stock") is not None:
            result[f"product_{index}_in_stock"] = item_inventory["in_stock"]
        if "freeship" in item_quote:
            result[f"product_{index}_freeship"] = item_quote["freeship"]
    return result


def assemble_scenario(
    brief: dict,
    raw_by_call: dict[int, dict],
    packs_by_call: dict[int, dict],
    summary: dict | None = None,
) -> dict:
    """Convert reviewed brief + deterministic facts + customer-only turns into evaluator input."""
    customer = crm_record(brief)
    calls = {}
    for call_index in sorted(c["call_index"] for c in brief["calls"]):
        spec = next(c for c in brief["calls"] if c["call_index"] == call_index)
        call_customer_id = spec.get("customer_id", brief.get("customer_id"))
        caller = crm_record(brief, call_customer_id)
        pack = packs_by_call[call_index]
        raw = raw_by_call[call_index]
        turns = raw.get("customer_turns")
        if not isinstance(turns, list) or not turns:
            raise ValueError("customer_turns bắt buộc; sinh lại bằng python -m data_gen generate")
        asr_turns = raw.get("customer_turns_asr")
        if spec.get("input_mode", "clean") != "clean" and (
            not isinstance(asr_turns, list) or len(asr_turns) != len(turns)
        ):
            raise ValueError("customer_turns_asr phải khớp số lượt bản chuẩn")

        channel = spec.get("channel", brief.get("channel", "hotline"))
        identity_field = {"zalo_oa": "zalo_id", "chat_fanpage": "fb_id"}.get(channel)
        identity = spec.get("channel_identity") or (caller.get(identity_field) if identity_field else caller.get("phone"))
        call_out = {}
        if spec.get("call_date"):
            call_out["call_date"] = pack["call_date"]
        elif spec.get("days_later"):
            call_out["days_later"] = spec["days_later"]
        call_out["channel"] = channel
        call_out["channel_identity"] = identity
        if call_index == 1:
            # A scenario-level LLM summary may describe the primary customer
            # while call_1 belongs to another CRM member (for example shared
            # phone). The public field describes this call, so derive it from
            # this call's reviewed story hint every time.
            call_out["customer_goal"] = customer_goal_for_call(brief, spec)
        input_mode = spec.get("input_mode", brief.get("input_mode", "clean"))
        if input_mode != "clean":
            call_out["input_mode"] = input_mode
        if asr_turns is not None and input_mode != "clean":
            call_out["customer_turns_asr"] = asr_turns
        call_out["customer_turns"] = turns
        call_out["facts_established"] = dict(spec.get("facts_to_establish", {}))
        for field in (
            "expected_outcome", "must_carry_over", "must_not_ask", "success_if", "seed_history", "memory_expectation",
        ):
            if field in spec:
                call_out[field] = spec[field]
        call_out["success_if"] = derive_success_if(spec, pack)
        # Always rebuild evaluator facts from deterministic tool/policy outputs;
        # never trust hand-authored or generated assertions in the brief.
        call_out["ground_truth_facts"] = derive_ground_truth(pack)
        calls[f"call_{call_index}"] = call_out
        

    scenario = {
        "scenario_id": brief["brief_id"],
        "level": brief.get("level", "M1"), "persona": brief["persona_id"],
        "hard_case": hard_case_label(brief.get("hard_case_tags", [])),
        "customer_phone": customer.get("phone"), "customer_name": customer.get("name"),
        "honorific": customer.get("honorific"),
        # Keep notes deterministic and grounded in the reviewed brief. Saved
        # summaries are useful for review, but must not override source facts.
        "notes": scenario_notes(brief),
        "calls": calls,
    }
    return scenario


def validate_scenario(scenario: dict) -> None:
    if not scenario.get("scenario_id") or scenario.get("level") not in {"M1", "M2"}:
        raise ValueError("scenario_id/level missing or invalid")
    scenario_id = scenario["scenario_id"]
    if not re.fullmatch(r"SC-\d{3}", scenario_id) and not scenario_id.startswith("SC-DEMO-"):
        raise ValueError("scenario_id must use SC-NNN")
    calls = scenario.get("calls")
    if not isinstance(calls, dict) or not calls:
        raise ValueError("scenario must contain calls")
    for index, (name, call) in enumerate(calls.items(), start=1):
        if name != f"call_{index}":
            raise ValueError("calls must be named consecutively from call_1")
        if call.get("channel") not in {"hotline", "chat_fanpage", "zalo_oa"}:
            raise ValueError(f"{name}: invalid channel")
        if not call.get("channel_identity"):
            raise ValueError(f"{name}: channel_identity is required")
        if not isinstance(call.get("customer_turns"), list) or not 4 <= len(call["customer_turns"]) <= 8:
            raise ValueError(f"{name}: expected 4-8 customer turns")
        if any(not isinstance(turn, str) or not turn.strip() for turn in call["customer_turns"]):
            raise ValueError(f"{name}: customer turns must be non-empty strings")
        asr_turns = call.get("customer_turns_asr")
        if asr_turns is not None and (
            not isinstance(asr_turns, list)
            or len(asr_turns) != len(call["customer_turns"])
            or any(not isinstance(turn, str) or not turn.strip() for turn in asr_turns)
        ):
            raise ValueError(f"{name}: customer_turns_asr must match clean turn count and contain non-empty strings")
        if "expected_outcome" in call and call["expected_outcome"] not in {"hen_goi_lai", "chot_don", "chuyen_may", "tu_choi"}:
            raise ValueError(f"{name}: invalid outcome")
        if not isinstance(call.get("success_if"), dict):
            raise ValueError(f"{name}: success_if is required")
        if not isinstance(call.get("ground_truth_facts"), dict):
            raise ValueError(f"{name}: ground_truth_facts is required")


@workspace_sources
def run(
    brief_path: Path,
    dry_run: bool,
    out_dir: Path | None = None,
    raw_dir: Path | None = None,
    fact_packs_dir: Path | None = None,
    workspace: Workspace | None = None,
) -> Path:
    brief = json.loads(brief_path.read_text(encoding="utf-8"))
    if not re.fullmatch(r"SC-(?:\d{3}|DEMO-\d{2})", str(brief.get("brief_id", ""))):
        raise ValueError("brief_id không đúng định dạng scenario hoặc chứa đường dẫn")
    if out_dir and out_dir.name == "accepted" and out_dir.parent.name == "c4-evaluation-scenarios":
        raise ValueError("Output mới phải vào pending, acceptance qua CLI review")
    if dry_run and out_dir and out_dir.resolve().is_relative_to(OUTPUT_DIR.resolve()):
        raise ValueError("Dry-run phải dùng output QA riêng hoặc artifact run")
    if workspace is None:
        output = OUTPUT_DIR
        if out_dir:
            output = out_dir.parent.parent if out_dir.parent.name == "c4-evaluation-scenarios" else out_dir.parent
        workspace = Workspace(brief_path.parent, output)
        return run(brief_path, dry_run, out_dir, raw_dir, fact_packs_dir, workspace=workspace)
    out_dir = out_dir or (workspace.artifacts / "dry-run" if dry_run else workspace.scenarios)
    ensure_unreviewed_output(workspace, brief["brief_id"])
    raw_dir = raw_dir or workspace.raw
    fact_packs_dir = fact_packs_dir or workspace.packs
    fact_packs_dir.mkdir(parents=True, exist_ok=True)
    raw, packs = {}, {}
    reference_packs = build_fact_packs(brief)
    for call in brief["calls"]:
        index = call["call_index"]
        pack_path = fact_packs_dir / f"{brief['brief_id']}_c{index}.json"
        raw_path = raw_dir / f"{brief['brief_id']}_c{index}.json"
        # Fact packs are deterministic projections of the current brief and BTC
        # reference data. Rebuild them so stale generated packs cannot survive.
        pack_path.write_text(json.dumps(reference_packs[index], ensure_ascii=False, indent=2), encoding="utf-8")
        if not raw_path.exists():
            raise FileNotFoundError(f"Missing raw customer turns {raw_path}; run gen_dialogue first")
        packs[index] = json.loads(pack_path.read_text(encoding="utf-8"))
        raw[index] = json.loads(raw_path.read_text(encoding="utf-8"))
    scenario = assemble_scenario(brief, raw, packs)
    validate_scenario(scenario)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{brief['brief_id']}.json"
    out.write_text(json.dumps(scenario, ensure_ascii=False, indent=2), encoding="utf-8")
    metadata_dir = workspace.metadata
    metadata_dir.mkdir(parents=True, exist_ok=True)
    (metadata_dir / f"{brief['brief_id']}.json").write_text(
        json.dumps(scenario_sidecar(brief, packs), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return out


def scenario_sidecar(brief: dict, packs: dict[int, dict]) -> dict:
    """Metadata ngoài prompt; thuần từ brief và fact pack để lắp lại được."""
    metadata = {
        "level": brief.get("level", "M1"),
        "expected_tool_calls": {
            f"call_{call['call_index']}": call.get("expected_tool_calls", [])
            for call in brief["calls"]
        },
        "scenario_id": brief["brief_id"],
        "case_number": brief.get("case_number"),
        "customer_id": brief.get("customer_id"),
        "call_customer_ids": {
            f"call_{call['call_index']}": call.get("customer_id", brief.get("customer_id"))
            for call in brief["calls"]
        },
        "call_customer_names": {
            f"call_{call['call_index']}": crm_record(brief, call.get("customer_id", brief.get("customer_id"))).get("name")
            for call in brief["calls"]
        },
        "teencode_levels": {
            f"call_{call['call_index']}": call.get("teencode_level", "light" if call.get("input_mode") == "chat_teencode" else "none")
            for call in brief["calls"]
        },
        "text_styles": {
            f"call_{call['call_index']}": call.get("text_style", "standard")
            for call in brief["calls"]
        },
        "story_hints": {
            f"call_{call['call_index']}": call.get("story_hint", "")
            for call in brief["calls"]
        },
        "policy_resolution": {
            f"call_{index}": {key: pack.get(key, {}) for key in (
                "policy_context", "policy_facts", "policy_fact_sources", "transaction_policy", "discrepancies", "reference_actions"
            )}
            for index, pack in packs.items()
        },
    }
    if "order_lifecycle" in brief:
        metadata["order_lifecycle"] = {
            "design": brief["order_lifecycle"],
            "resolved": packs[brief["order_lifecycle"]["exchange_in_call"]]["order_lifecycle"],
            "limitation": "ID đơn chỉ thuộc replay offline; runner thật phải bind lại ID từ call 1 trước call 2.",
        }
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--brief", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--out")
    parser.add_argument("--raw-dir", type=Path)
    parser.add_argument("--fact-packs-dir", type=Path)
    args = parser.parse_args()
    print(run(
        Path(args.brief), args.dry_run, Path(args.out) if args.out else None,
        args.raw_dir, args.fact_packs_dir,
    ))


if __name__ == "__main__":
    main()
