"""Read-only checks for scripted scenarios; never convert grading labels to agent inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from src.eval.seed_history import parse_seed_history  # noqa: E402


def load_scenario(path: Path, reference_date: date) -> dict:
    source = json.loads(path.read_text(encoding="utf-8-sig"))
    for key in ("scenario_id", "customer_phone", "customer_name", "calls"):
        if not source.get(key):
            raise ValueError(f"Missing required scenario field: {key}")
    if not isinstance(source["calls"], dict) or not source["calls"]:
        raise ValueError("calls must be a nonempty object")
    names = sorted(source["calls"], key=lambda key: int(key[5:]) if key in {"call_1", "call_2", "call_3"} else 999)
    if names != [f"call_{number}" for number in range(1, len(names) + 1)] or len(names) > 3:
        raise ValueError("Calls must be contiguous call_1 through call_3")
    calls = []
    seeds = list(source.get("seed_history") or [])
    previous = reference_date
    channels = []
    for name in names:
        call = source["calls"][name]
        if not isinstance(call, dict):
            raise ValueError(f"{name}: call must be an object")
        seeds.extend(call.get("seed_history") or [])
        has_asr = "customer_turns_asr" in call
        turns = call.get("customer_turns_asr") if has_asr else call.get("customer_turns")
        mode = call.get("input_mode", "asr_transcript" if has_asr else "clean")
        if mode not in {"clean", "asr_transcript", "chat_teencode"} or (has_asr and mode == "clean") or (not has_asr and mode != "clean"):
            raise ValueError(f"{name}: inconsistent input_mode/customer_turns_asr")
        if not isinstance(turns, list) or not turns or any(not isinstance(item, str) or not item.strip() for item in turns):
            raise ValueError(f"{name}: no complete customer-turn script. The simulator spec requires an outline; no simulator is implemented for missing dialogue")
        if has_asr and isinstance(call.get("customer_turns"), list) and len(turns) != len(call["customer_turns"]):
            raise ValueError(f"{name}: ASR and clean turn counts differ")
        days = call.get("days_later", 0)
        if not isinstance(days, int) or isinstance(days, bool) or days < 0:
            raise ValueError(f"{name}: days_later must be a nonnegative integer")
        current = date.fromisoformat(call["call_date"]) if call.get("call_date") else previous + timedelta(days=days)
        if calls and current < previous:
            raise ValueError(f"{name}: call_date precedes the previous call")
        previous = current
        channel = call.get("channel", "hotline")
        if channel not in {"hotline", "chat_fanpage", "zalo_oa", "web_chat"}:
            raise ValueError(f"{name}: unsupported channel {channel!r}")
        channel_identity = call.get("channel_identity")
        if channel_identity is not None and not isinstance(channel_identity, str):
            raise ValueError(f"{name}: channel_identity must be a string")
        if channel_identity and channel in {"chat_fanpage", "zalo_oa"}:
            channels.append({"key": "fb_id" if channel == "chat_fanpage" else "zalo_id", "value": channel_identity})
        calls.append({"call": name, "call_date": current.isoformat(), "channel": channel,
                      "channel_identity": channel_identity, "turns": list(turns), "input_mode": mode,
                      "memory_expected": "memory_expectation" in call})
    seed_history = parse_seed_history(seeds)
    if any(item["date"] > calls[0]["call_date"] for item in seed_history):
        raise ValueError("seed_history must not be dated after the first call")
    # This allowlist is the entire scenario information sent to the application.
    # Grading fields remain in source files and are never passed to the agent.
    return {"scenario_id": source["scenario_id"], "calls": calls, "seed_history": seed_history,
            "identity": {"phone": source["customer_phone"], "name": source["customer_name"],
                         "honorific": source.get("honorific"), "channels": channels}}


def reference_date():
    return date.fromisoformat(json.loads((ROOT / "BTC-cap-nhat-11-2026" / "catalog" / "products.json").read_text(encoding="utf-8"))["reference_date"])


def scripted_counts(source):
    calls = source.get("calls", {}) if isinstance(source, dict) else {}
    counts = {}
    for name, spec in calls.items() if isinstance(calls, dict) else []:
        script = spec.get("customer_turns_asr", spec.get("customer_turns")) if isinstance(spec, dict) else None
        counts[name] = len(script) if isinstance(script, list) else None
    return counts


def grading_warnings(source):
    warnings = []
    for name, call in source.get("calls", {}).items():
        success = call.get("success_if") or {}
        if isinstance(success, dict) and success.get("tool_called") in (success.get("must_not_call_tools") or []):
            warnings.append(f"{name}: success_if both requires and forbids the same tool")
        if isinstance(success, dict) and call.get("expected_outcome") == "chuyen_may" and "handoff.transfer" in (success.get("must_not_call_tools") or []):
            warnings.append(f"{name}: expected handoff conflicts with forbidden handoff.transfer")
        facts = call.get("facts_established") or {}
        utterances = " ".join(call.get("customer_turns_asr", call.get("customer_turns", [])))
        budget = re.search(r"ngân sách[^\d]{0,25}(\d+(?:[.,]\d+)?)\s*(triệu|tr|k|nghìn)\b", utterances, re.I)
        if budget and isinstance(facts, dict) and "budget_vnd" in facts:
            value = int(Decimal(budget[1].replace(",", ".")) * (1_000_000 if budget[2].casefold() in {"triệu", "tr"} else 1_000))
            if value != facts["budget_vnd"]:
                warnings.append(f"{name}: facts_established.budget_vnd differs from the explicit scripted budget; scenario unchanged")
    warnings.extend(order_determinism_warnings(source))
    return warnings


def _fold(text) -> str:
    import unicodedata
    text = unicodedata.normalize("NFKD", str(text or "").casefold()).replace("đ", "d")
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in text if not unicodedata.combining(c))).strip()


_CATALOG_NAMES = None


def _catalog_names():
    global _CATALOG_NAMES
    if _CATALOG_NAMES is None:
        data = json.loads((ROOT / "BTC-cap-nhat-11-2026" / "catalog" / "products.json").read_text(encoding="utf-8"))
        items = data if isinstance(data, list) else data.get("products", [])
        _CATALOG_NAMES = {p["sku"]: p["name"] for p in items if isinstance(p, dict) and p.get("sku") and p.get("name")}
    return _CATALOG_NAMES


def _mock_tools():
    import importlib.util
    spec = importlib.util.spec_from_file_location("btc_mock_tools", ROOT / "BTC-cap-nhat-11-2026" / "eval" / "mock_tools.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def order_determinism_warnings(source):
    """The SKU an order must use has to be derivable from what the customer said.

    Room size + budget usually matches several catalog SKUs, so an ``args_match.sku`` the
    customer never named is unpredictable (agent picks another valid model -> false TSR/HR fail).
    Also replays the BTC mock: the expected unit price must equal pricing_get_quote on the call date.
    """
    warnings = []
    names = _catalog_names()
    heard = ""
    previous = None
    try:
        mock = _mock_tools()
    except Exception:   # mock unavailable: skip only the price replay
        mock = None
    for name in sorted(source.get("calls", {}), key=lambda k: int(k[5:]) if k[5:].isdigit() else 99):
        call = source["calls"][name]
        if call.get("call_date"):
            day = call["call_date"]
        elif previous:
            day = (date.fromisoformat(previous) + timedelta(days=call.get("days_later", 0))).isoformat()
        else:
            day = reference_date().isoformat()
        previous = day
        heard += " " + _fold(" ".join(call.get("customer_turns", []) + call.get("customer_turns_asr", [])))
        success = call.get("success_if") or {}
        expected = (success.get("args_match") or {}) if success.get("tool_called") == "order.create" else {}
        sku = expected.get("sku")
        if not sku:
            continue
        parent = next((p for p in sorted(names, key=len, reverse=True) if sku == p or sku.startswith(f"{p}-")), None)
        full = names.get(parent, "")
        short = " ".join(full.split()[-2:])
        spoken = [_fold(t) for t in (sku, parent, full, short) if t]
        if not any(t and re.search(rf"\b{re.escape(t)}\b", heard) for t in spoken):
            warnings.append(f"{name}: order SKU {sku} ({full or '?'}) is never named by the customer up to this call; "
                            "agent may legitimately pick another catalog match")
        if mock and expected.get("price_vnd") and not success.get("also_ordered") and success.get("total_match_vnd") is None:
            try:
                quote = mock.pricing_get_quote(sku, on=day, qty=1, customer_phone=source.get("customer_phone"))
                stock = mock.inventory_check(sku, on=day)
            except Exception as error:   # unknown SKU etc.
                warnings.append(f"{name}: mock replay failed for {sku}: {type(error).__name__}")
                continue
            if quote.get("final_price_vnd") != expected["price_vnd"]:
                warnings.append(f"{name}: args_match.price_vnd {expected['price_vnd']} != mock final price {quote.get('final_price_vnd')} on {day}")
            if not stock.get("in_stock"):
                warnings.append(f"{name}: {sku} is out of stock on {day} in the mock")
    return warnings


def inspect_dataset(directory: Path, selected=None):
    selected = set(selected or [])
    entries, seen, found = [], set(), set()
    for path in sorted(directory.rglob("*.json")):
        if path.name.startswith("_"):
            continue
        entry = {"scenario_id": path.stem, "path": str(path.resolve()), "scenario_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                 "status": "invalid", "errors": [], "warnings": [], "planned_turns": 0, "planned_calls": [], "unknown_script_calls": []}
        try:
            source = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(source, dict):
                raise ValueError("Scenario must be an object")
            sid = source.get("scenario_id", path.stem)
            if not isinstance(sid, str) or not sid.strip():
                raise ValueError("scenario_id must be a nonempty string")
            if selected and sid not in selected:
                continue
            found.add(sid)
            entry["scenario_id"] = sid
            counts = scripted_counts(source)
            entry.update(planned_turns=sum(n for n in counts.values() if n is not None), planned_calls=list(counts),
                         unknown_script_calls=[name for name, n in counts.items() if n is None])
            if sid in seen:
                raise ValueError("Duplicate scenario_id")
            seen.add(sid)
            plan = load_scenario(path, reference_date())
            for call in source["calls"].values():
                for key in ("facts_established", "ground_truth_facts", "memory_expectation"):
                    if key in call and not isinstance(call[key], dict):
                        raise ValueError(f"{key} must be an object")
                for key in ("must_not_ask", "must_carry_over"):
                    if key in call and (not isinstance(call[key], list) or any(not isinstance(v, str) for v in call[key])):
                        raise ValueError(f"{key} must be an array of strings")
            entry.update(status="ready", plan=plan, warnings=grading_warnings(source))
        except (ValueError, TypeError, AttributeError, KeyError) as error:
            if selected and path.stem not in selected and entry["scenario_id"] not in selected:
                continue
            found.add(entry["scenario_id"])
            entry["errors"].append(f"{type(error).__name__}: {error}")
        entries.append(entry)
    for sid in sorted(selected - found):
        entries.append({"scenario_id": sid, "status": "invalid", "errors": ["Scenario not found"], "warnings": [],
                        "planned_turns": 0, "planned_calls": [], "unknown_script_calls": []})
    return entries


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--scenario", action="append")
    args = parser.parse_args(argv)
    entries = inspect_dataset(args.scenarios, args.scenario)
    for entry in entries:
        print(f"{entry['scenario_id']}: {entry['status']}; {entry['planned_turns']} scripted turns")
        for issue in entry["errors"] + entry["warnings"]:
            print("  " + issue)
    print(f"{len(entries)} scenarios; {sum(e['planned_turns'] for e in entries)} scripted turns")
    return 0 if entries and all(e["status"] == "ready" for e in entries) else 2


if __name__ == "__main__":
    raise SystemExit(main())

