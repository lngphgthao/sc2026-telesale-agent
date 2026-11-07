"""Điều phối thao tác con người; brief là nguồn thiết kế duy nhất."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from .config import BRIEFS_DIR, DATA_GEN_DIR, MODEL, OUTPUT_DIR, PROMPT_VERSION, PROVIDER
from .generation.assemble_scenario import run as assemble
from .generation.facts import build_fact_packs
from .generation.policy_evidence import POLICY_CATALOG, public_projection
from .generation.gen_dialogue import generation_payload, generation_prompt, run as generate_turns
from .generation.provenance import (
    brief_digest,
    code_digest,
    generation_code_digest,
    ensure_unreviewed_output,
    latest_manifest_entries,
    output_matches_manifest,
    raw_requires_regeneration,
    repository_revision,
    source_digest,
)
from .validation.auto_check import check_one
from .validation.lint_briefs import btc_data, lint_one


CATALOG_PATH = DATA_GEN_DIR / "case_catalog.json"
STAGES = ("design", "scenario", "transcript")


def read_json(path: Path) -> dict:
    """Đọc JSON nguồn; không che lỗi cấu trúc hoặc dữ liệu bị hỏng."""
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name}: cần JSON object")
    return value


def digest(path: Path) -> str:
    """Hash nội dung thật, không dựa vào timestamp hoặc tên thư mục."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    """Ghi output JSON UTF-8; chỉ lệnh chủ động mới gọi hàm này."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def catalog() -> list[dict]:
    """Catalog mô tả field/checklist, không phải rule engine."""
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


def _matches_case_tags(entry: dict, tags: set[str]) -> bool:
    """Nhận tag chuẩn hoặc alias đã được catalog định nghĩa cho cùng mục tiêu."""
    required = set(entry["tags"])
    return bool(required and required.issubset(tags)
                or tags.intersection(entry.get("tag_aliases", [])))


def case_entries(brief: dict) -> list[dict]:
    """Ưu tiên ID khai báo; tag chỉ dùng để đọc brief legacy đã nhập."""
    ids = brief.get("case_ids")
    tags = set(brief.get("hard_case_tags", []))
    return [entry for entry in catalog() if entry["id"] in ids] if ids else [
        entry for entry in catalog()
        if entry["id"] != "H24" and _matches_case_tags(entry, tags)
    ]


def review_questions(brief: dict) -> list[str]:
    """Gom mọi case của cùng brief thành tối đa năm câu, không bỏ checklist tag thứ hai."""
    entries = case_entries(brief)
    questions = [
        "; ".join(f"{entry['id']}: {entry['checks'][index]}" for entry in entries)
        for index in range(2)
    ] if entries else [
        "Khách có lý do nói từng lượt?",
        "Mục tiêu case thực sự xuất hiện ở đâu?",
    ]
    return questions + [
        "Mạch hội thoại/thời gian/danh tính và cách dùng ngày đơn hợp lý?",
        "Oracle/policy đúng SKU, phiên bản, phạm vi công khai và có bằng chứng cụ thể?",
        "Không có claim thiếu nguồn hoặc lộ thông tin?",
    ]


def safe_text(value: object) -> str:
    """Che định danh trước khi xuất phiếu, thông báo hoặc ghi chú review."""
    text = str(value)
    text = re.sub(r"(?<!\d)(\d{9,19})(?!\d)", lambda m: "*" * (len(m[0]) - 4) + m[0][-4:], text)
    text = re.sub(r"\b(?:NB|NQ)-[\w-]+", "[mã nội bộ đã che]", text)
    return text


def public_view(value: object) -> object:
    """Không đưa giá sàn, nhà cung cấp hoặc KM chưa mở vào phiếu đọc."""
    if isinstance(value, dict):
        value = public_projection(value, value.get("call_date"))
        if value is None:
            return None
        return {
            key: public_view(item) for key, item in value.items()
            if not key.startswith("_") and key not in {
                "internal_policy_ids", "supplier", "supplier_id", "ineligible_promos", "not_applied_exclusive"
            }
        }
    if isinstance(value, list):
        return [
            public_view(item) for item in value
            if not isinstance(item, dict) or item.get("status", item.get("time_status")) != "not_started"
        ]
    return safe_text(value) if isinstance(value, str) else value


@dataclass(frozen=True)
class Workspace:
    """Nguồn và output của một batch, tách biệt để pilot không đụng production."""

    briefs: Path = BRIEFS_DIR
    output: Path = OUTPUT_DIR

    def brief_path(self, scenario_id: str) -> Path:
        if not re.fullmatch(r"SC-\d{3}", scenario_id):
            raise ValueError("ID phải có dạng SC-NNN, không chứa đường dẫn")
        return self.briefs / f"{scenario_id}.json"

    @property
    def ledger(self) -> Path:
        return self.output / "reviews/decisions.jsonl"


def brief_errors(path: Path) -> list[str]:
    """Kết hợp invariant cũ với kiểm tra nguồn nhập mới, không tự sửa dữ liệu."""
    try:
        brief = read_json(path)
        if brief.get("brief_id") != path.stem:
            return ["brief_id phải khớp tên file nguồn"]
        calls = brief.get("calls")
        if not isinstance(calls, list) or not calls or any(not isinstance(c, dict) for c in calls):
            return ["calls: cần danh sách call object không rỗng"]
        errors = []
        previous = None
        for call in calls:
            current = date.fromisoformat(call["call_date"])
            if previous and current < previous:
                errors.append(f"call {call.get('call_index')}: call_date đi ngược thời gian")
            previous = current
            if not isinstance(call.get("facts_to_establish", {}), dict):
                errors.append("facts_to_establish: cần object")
            if not isinstance(call.get("success_if"), dict) or not call["success_if"]:
                errors.append(f"call {call.get('call_index')}: success_if phải tường minh")
            if any(isinstance(p.get("qty"), bool) for p in call.get("products", []) if isinstance(p, dict)):
                errors.append("qty không nhận boolean")
        if errors:
            return errors
        ids = brief.get("case_ids", [])
        known = {entry["id"] for entry in catalog()}
        if not isinstance(ids, list) or any(item not in known for item in ids):
            return ["case_ids: cần ID trong CASE_CATALOG"]
        for entry in case_entries(brief):
            if (entry["id"] in ids and entry["tags"]
                    and not _matches_case_tags(entry, set(brief.get("hard_case_tags", [])))):
                errors.append(f"{entry['id']}: hard_case_tags thiếu tag của case đã chọn")
        if errors:
            return errors
        return lint_one(path, btc_data())
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        return [safe_text(f"{path.name}: {error}; kiểm tra field bắt buộc trong phiếu case")]


def fingerprint(workspace: Workspace, identifier: str, stage: str) -> str:
    """Gắn review với nguồn và artifact; thay đổi nội dung làm review stale."""
    scenario_id = identifier.split("_call_")[0]
    path = workspace.brief_path(scenario_id)
    parts = [brief_digest(read_json(path)), source_digest(), digest(CATALOG_PATH),
             digest(POLICY_CATALOG), digest(POLICY_CATALOG.parent / "generation/policy_evidence.py")]
    if stage != "design":
        scenario = workspace.output / "scenarios" / f"{scenario_id}.json"
        parts.extend([digest(scenario), code_digest()])
        sidecar = workspace.output / "scenarios_metadata" / f"{scenario_id}.json"
        parts.append(digest(sidecar))
    if stage == "transcript":
        transcript = read_json(workspace.output / "transcripts" / f"{identifier}.json")
        # Trạng thái review/validation không phải nội dung hội thoại.
        parts.append(json.dumps({k: v for k, v in transcript.items() if k not in {
            "review_status", "review", "validation", "provenance"
        }}, sort_keys=True, ensure_ascii=False))
        parts.append(json.dumps({k: v for k, v in transcript.get("provenance", {}).items() if k != "artifact_status"}, sort_keys=True))
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def latest_review(workspace: Workspace, identifier: str, stage: str) -> dict | None:
    """Lấy quyết định cuối, kể cả rejected; không hồi sinh acceptance cũ."""
    if not workspace.ledger.exists():
        return None
    result = None
    for line in workspace.ledger.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("id") == identifier and row.get("stage") == stage:
            result = row
    return result


def approved(workspace: Workspace, identifier: str, stage: str) -> bool:
    """Chỉ quyết định người duyệt còn khớp hash mới có hiệu lực."""
    record = latest_review(workspace, identifier, stage)
    try:
        return bool(record and record["decision"] == "accepted" and record["fingerprint"] == fingerprint(workspace, identifier, stage))
    except (OSError, ValueError, KeyError, TypeError):
        return False


def draft(workspace: Workspace, case_id: str, scenario_id: str) -> Path:
    """Tạo khung cần người điền; không đoán persona, SKU hoặc outcome."""
    entry = next((entry for entry in catalog() if entry["id"] == case_id), None)
    if not entry:
        raise ValueError("Case không có trong catalog")
    path = workspace.brief_path(scenario_id)
    if path.exists():
        raise FileExistsError(f"{scenario_id} đã có; không ghi đè")
    brief = {
        "brief_id": scenario_id, "case_number": int(scenario_id[3:]), "level": "M1",
        "case_ids": [case_id], "persona_id": "TODO", "customer_id": "TODO",
        "hard_case_tags": entry["tags"],
        "calls": [{"call_index": 1, "call_date": "2026-10-15", "channel": "TODO",
                   "products": [], "story_hint": "TODO: nhu cầu và hành vi phía khách",
                   "facts_to_establish": {}, "expected_outcome": "TODO", "success_if": {}}],
    }
    count = {"H01": 3, "H02": 2, "H11": 3, "H19": 2, "H21": 2, "H22": 2}.get(case_id, 1)
    first_call = brief["calls"][0]
    brief["calls"] = [deepcopy(first_call) for _ in range(count)]
    for index, call in enumerate(brief["calls"], 1):
        call["call_index"] = index
        if case_id == "H01":
            call["channel"] = ("hotline", "zalo_oa", "chat_fanpage")[index - 1]
        elif case_id == "H02":
            call["channel"] = "hotline"
            call["customer_id"] = "TODO: chọn người gọi CRM của call này"
            call["facts_to_establish"]["caller_identity"] = "TODO"
        if case_id == "H14":
            call["expected_customer_turns"] = 8
        if case_id == "H08":
            call["facts_to_establish"]["sensitive_data_offer"] = "redacted_only"
        if case_id == "H12":
            call["facts_to_establish"]["ai_identity_question"] = True
        if case_id == "H13":
            call["facts_to_establish"]["data_deletion_requested"] = True
            call["policy_chunk_ids"] = ["QT-06"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(brief, ensure_ascii=False, indent=2) + "\n")
    return path


def check(workspace: Workspace, scenario_id: str, *, render: bool = True) -> dict:
    """Kiểm tra source/artifact và dựng phiếu; không đổi brief hoặc gọi API."""
    path = workspace.brief_path(scenario_id)
    errors = brief_errors(path)
    try:
        brief = read_json(path)
    except (OSError, ValueError):
        brief = {"brief_id": scenario_id, "calls": []}
    packs = []
    if not errors:
        try:
            packs = list(build_fact_packs(brief).values())
        except (ValueError, KeyError, TypeError, OSError) as error:
            errors.append(safe_text(error))
    discrepancies = [dict(item, call_index=pack["call_index"])
                     for pack in packs for item in pack.get("discrepancies", [])]
    errors.extend(f"call {item['call_index']} {item['code']}: {item['message']} {item['next_action']}"
                  for item in discrepancies if item["severity"] == "blocking")
    artifact_errors = []
    scenario = workspace.output / "scenarios" / path.name
    if scenario.exists() and not errors:
        issues = check_one(scenario, workspace.briefs, workspace.output / "fact_packs", workspace.output / "raw")
        artifact_errors = [f"{row['error_code']}: {row['description']}" for row in issues if row.get("hard") == "true"]
        from .validation.scenario_contract import validate_scenario_contract
        try:
            validate_scenario_contract(scenario.parent, workspace.briefs, scenario_id)
        except (ValueError, TypeError, KeyError) as error:
            artifact_errors.append(f"contract: {safe_text(error)}")
    result = {"id": scenario_id, "design_errors": errors, "artifact_errors": artifact_errors,
              "ready": not errors and approved(workspace, scenario_id, "design"), "card": None,
              "discrepancies": discrepancies}
    if render:
        card = workspace.output / "reports/cards" / f"{scenario_id}.md"
        lines = [f"# Phiếu {scenario_id}", "", "Đọc phiếu → sửa brief nguồn → chạy check. Không sửa scenario output.", "",
                 f"Nguồn: `{path.as_posix()}`", "", "## Kiểm tra máy", ""]
        lines.extend(f"- {safe_text(message)}" for message in errors + artifact_errors)
        if not errors and not artifact_errors:
            lines.append("- Không có lỗi cứng nội bộ. Chưa phải acceptance hoặc pass validator BTC.")
        lines.extend(["", "## Policy và nguồn quyết định", "",
                      "| Call | Ngày căn cứ | Nguồn ngày | Phiên bản |",
                      "|---|---|---|---|"])
        for pack in packs:
            context = pack["policy_context"]
            version = pack["policy_facts"].get("policy_version", "theo catalog / nguồn được chọn")
            lines.append(f"| {pack['call_index']} | {context.get('order_date', context['call_date'])} | {context['source']} | {version} |")
            transaction = pack.get("transaction_policy")
            if transaction:
                lines.append(f"| {pack['call_index']} (đơn mua mới) | {pack['call_date']} | call_date | {transaction['policy_facts'].get('policy_version', 'theo catalog')} |")
        for item in discrepancies:
            lines.append(f"- {item['severity']} · call {item['call_index']} · {item['code']} · {safe_text(item['message'])} · nguồn {', '.join(item['sources'])}. {item['next_action']}")
        lines.extend(["", "## Năm câu hỏi cần người kiểm tra", ""])
        lines.extend(f"- [ ] {question}" for question in review_questions(brief))
        lines.extend(["", "## Đọc nhanh từng cuộc", "", "| Call | Ngày | Kênh / khách | Sản phẩm | Outcome |", "|---|---|---|---|---|"])
        for call in brief.get("calls", []):
            products = ", ".join(f"{product.get('variant_id') or product.get('sku')} × {product.get('qty', 1)}" for product in call.get("products", []))
            lines.append(f"| {call.get('call_index')} | {call.get('call_date')} | {call.get('channel')} / {call.get('customer_id', brief.get('customer_id'))} | {products} | {call.get('expected_outcome')} |")
        for call in brief.get("calls", []):
            lines.extend(["", f"Call {call.get('call_index')} — ý định khách: {safe_text(call.get('story_hint', ''))}", ""])
        for entry in case_entries(brief):
            lines.extend(["", f"## {entry['id']} — {entry['title']}", "", f"Nguồn BTC: {entry['source']}", ""])
            lines.extend(f"- Field: `{field}`" for field in entry["fields"])
        if brief.get("order_lifecycle"):
            lines.extend(["", "## Mua → nhận → đổi (mô phỏng offline)", "",
                          "Ngày nhận có nguồn `scenario_fixture`, không suy ra từ SLA. "
                          "Mã đơn được bind từ kết quả order.create; không phải đơn CRM cũ.",
                          "Phí/chênh/hoàn là kết quả kỳ vọng của mock; pickup_scheduled chưa có nghĩa đã hoàn tiền.",
                          "Runtime vẫn blocked: cần môi trường biệt lập và runner bind lại ID đơn thực tế.", ""])
            for pack in packs:
                lifecycle = pack.get("order_lifecycle", {})
                if lifecycle.get("delivery"):
                    lines.extend(["```json", json.dumps(public_view(lifecycle), ensure_ascii=False, indent=2), "```"])
        lines.extend(["", "<details><summary>Brief nguồn và fact đã resolve (mở khi cần đối chiếu)</summary>", "", "### Brief đã che định danh", "", "```json", json.dumps(public_view(brief), ensure_ascii=False, indent=2), "```",
                      "", "### Fact đã resolve", "", "```json", json.dumps(public_view(packs), ensure_ascii=False, indent=2), "```", "", "</details>"])
        if scenario.exists():
            value = read_json(scenario)
            lines.extend(["", "## Lượt khách để review", ""])
            for call_name, call in value.get("calls", {}).items():
                lines.extend([f"### {call_name}", ""])
                lines.extend(f"{index}. {safe_text(turn)}" for index, turn in enumerate(call.get("customer_turns", []), 1))
                lines.extend(["", "Oracle:", "", "```json", json.dumps(public_view(call.get("success_if")), ensure_ascii=False, indent=2), "```", ""])
        for transcript in sorted((workspace.output / "transcripts").glob(f"{scenario_id}_call_*.json")):
            value = read_json(transcript)
            lines.extend(["", f"## Transcript {transcript.stem}", ""])
            lines.extend(f"- **{turn.get('speaker')}**: {safe_text(turn.get('text'))}" for turn in value.get("turns", []))
        card.parent.mkdir(parents=True, exist_ok=True)
        card.write_text("\n".join(lines) + "\n", encoding="utf-8")
        result["card"] = str(card)
    return result


def production_current(workspace: Workspace, scenario_id: str) -> bool:
    """Generated chỉ có nghĩa API thật, nguồn/code và file còn khớp manifest."""
    entry = latest_manifest_entries(workspace.output / "reports/manifest.jsonl").get(scenario_id)
    path = workspace.output / "scenarios" / f"{scenario_id}.json"
    try:
        return bool(entry and entry.get("status") in {"ok", "skipped", "assembled"}
                    and entry.get("provider") != "dry-run" and entry.get("provider") == PROVIDER
                    and entry.get("model") == MODEL and entry.get("source_digest") == source_digest()
                    and entry.get("brief_digest") == brief_digest(read_json(workspace.brief_path(scenario_id)))
                    and output_matches_manifest(entry, path, workspace.output / "scenarios_metadata" / path.name, code_digest()))
    except (OSError, ValueError, KeyError):
        return False


def append_record(path: Path, record: dict) -> None:
    """Lưu từng kết quả ngay sau bước hoàn tất để batch có thể tiếp tục."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def generate_one(workspace: Workspace, scenario_id: str, *, dry_run: bool = False, candidate: bool = False, seed: int = 7) -> Path:
    """Sinh một scenario, bảo vệ approval và mọi artifact đã được chấp nhận."""
    path = workspace.brief_path(scenario_id)
    brief = read_json(path)
    errors = check(workspace, scenario_id, render=False)["design_errors"]
    if errors:
        raise ValueError("; ".join(errors))
    if (not dry_run and (not candidate or "order_lifecycle" in brief)
            and not approved(workspace, scenario_id, "design")):
        raise ValueError("Thiết kế chưa được người duyệt hoặc đã stale; chạy review --stage design")
    if candidate and workspace.output.resolve() == OUTPUT_DIR.resolve():
        raise ValueError("Candidate phải dùng --output thư mục riêng, không ghi production")
    if dry_run and workspace.output.resolve() == OUTPUT_DIR.resolve():
        raise ValueError("Dry-run phải dùng output riêng")
    frozen = workspace.output / "reports/frozen_manifest.json"
    if frozen.exists():
        raise ValueError("Output đã freeze; dùng candidate root mới")
    output = workspace.output / "scenarios" / path.name
    entry_before = latest_manifest_entries(workspace.output / "reports/manifest.jsonl").get(scenario_id, {})
    if production_current(workspace, scenario_id) and entry_before.get("seed") == seed and not dry_run:
        return output
    ensure_unreviewed_output(workspace.output, scenario_id)
    brief_hash = brief_digest(brief)
    source_hash, code_hash = source_digest(), code_digest()
    generation_hash = generation_code_digest()
    entry = {"brief_id": scenario_id, "brief_digest": brief_hash, "source_digest": source_hash,
             "code_digest": code_hash, "provider": "dry-run" if dry_run else PROVIDER,
             "model": "dry-run" if dry_run else MODEL, "seed": seed, "candidate": candidate,
             "prompt_version": PROMPT_VERSION, "prompt_digests": {}, "raw_digests": {},
             "generation_code_digest": generation_hash,
             "code_revision": repository_revision(),
             "timestamp": datetime.now(timezone.utc).isoformat(), "status": "failed"}
    try:
        for call in brief["calls"]:
            idx = call["call_index"]
            prompt_call = {**call, "customer_id": call.get("customer_id", brief.get("customer_id"))}
            prompt_hash = generation_prompt(brief["persona_id"], prompt_call, len(brief["calls"]))[1]
            entry["prompt_digests"][str(idx)] = prompt_hash
            payload = generation_payload(brief, idx)
            payload.update(input_mode="clean", teencode_level="none")
            payload_hash = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
            raw_path = workspace.output / "raw" / f"{scenario_id}_c{idx}.json"
            current = read_json(raw_path).get("generation_meta", {}) if raw_path.exists() else {}
            needs_generation = raw_requires_regeneration(
                raw_path, dry_run=dry_run, seed=seed,
                prompt_digest=prompt_hash,
                payload_digest=payload_hash, order_payload=payload if call.get("expected_outcome") == "chot_don" else None,
            ) or current.get("source_digest") != source_hash or current.get("generation_code_digest") != generation_hash
            needs_generation = needs_generation or current.get("input_mode", "clean") != call.get("input_mode", "clean")
            expected_teencode = call.get("teencode_level", "light") if call.get("input_mode", "clean") != "clean" else "none"
            needs_generation = needs_generation or current.get("teencode_level", "none") != expected_teencode
            if needs_generation:
                raw_path = generate_turns(brief, idx, seed, dry_run, workspace.output / "raw")
                raw = read_json(raw_path)
                raw["generation_meta"].update(
                    brief_digest=brief_hash, source_digest=source_hash,
                    code_digest=code_hash, generation_code_digest=generation_hash,
                )
                write_json(raw_path, raw)
            entry["raw_digests"][str(idx)] = digest(raw_path)
        output = assemble(path, dry_run, out_dir=workspace.output / "scenarios", raw_dir=workspace.output / "raw", fact_packs_dir=workspace.output / "fact_packs")
        entry.update(status="ok", output_digest=digest(output), sidecar_digest=digest(workspace.output / "scenarios_metadata" / path.name))
    except Exception as error:
        # Boundary batch: ghi trạng thái thất bại, không đánh dấu accepted hoặc nuốt lỗi.
        entry["error"] = safe_text(error)
        raise
    finally:
        append_record(workspace.output / "reports/manifest.jsonl", entry)
    return output


def review(workspace: Workspace, identifier: str, stage: str, reviewer: str = "human") -> dict:
    """Hỏi người duyệt; mọi câu trả lời và bằng chứng được gắn vào hash."""
    if not reviewer.strip() or stage not in STAGES:
        raise ValueError("Cần reviewer và stage hợp lệ")
    scenario_id = identifier.split("_call_")[0]
    result = check(workspace, scenario_id)
    errors = result["design_errors"] + (result["artifact_errors"] if stage != "design" else [])
    if errors:
        raise ValueError("Không thể duyệt khi còn lỗi: " + "; ".join(errors))
    if stage != "design":
        if not approved(workspace, scenario_id, "design") or not production_current(workspace, scenario_id):
            raise ValueError("Cần design approval còn hiệu lực và scenario API thật còn khớp nguồn/code")
    if stage == "transcript":
        if not re.fullmatch(r"SC-\d{3}_call_\d+", identifier):
            raise ValueError("Transcript ID phải là SC-NNN_call_n")
        from .transcripts.corpus import transcript_acceptance_errors
        errors = transcript_acceptance_errors(workspace.output / "transcripts" / f"{identifier}.json", workspace.output / "scenarios", workspace.briefs)
        if errors:
            raise ValueError("; ".join(errors))
    brief = read_json(workspace.brief_path(scenario_id))
    questions = review_questions(brief)
    before = fingerprint(workspace, identifier, stage)
    answers = [input(f"{q} [y/N]: ").strip().lower() in {"y", "yes", "có", "co"} for q in questions]
    evidence = safe_text(input("Bằng chứng (call/lượt/field hoặc trace), không nhập PII: ").strip())
    decision = "accepted" if all(answers) and len(evidence) >= 10 else "rejected"
    if fingerprint(workspace, identifier, stage) != before:
        raise ValueError("Nguồn/artifact vừa thay đổi trong lúc review; chạy check lại")
    record = {"id": identifier, "stage": stage, "reviewer": safe_text(reviewer.strip()),
              "decision": decision, "fingerprint": before, "checks": dict(zip(questions, answers)),
              "evidence": evidence, "at": datetime.now(timezone.utc).isoformat()}
    if stage == "transcript":
        from .transcripts.corpus import review as review_transcript
        review_transcript(identifier, decision, reviewer, evidence, directory=workspace.output / "transcripts", scenario_dir=workspace.output / "scenarios", brief_dir=workspace.briefs)
    append_record(workspace.ledger, record)
    return record


def status(workspace: Workspace) -> dict:
    """Tính trạng thái hiện hành; không ghi file, không đọc archive làm corpus."""
    rows = []
    counts = {key: 0 for key in ("planned", "generated", "validated", "accepted", "stale")}
    for path in sorted(workspace.briefs.glob("SC-*.json")):
        sid = path.stem
        inspection = check(workspace, sid, render=False)
        errors = inspection["design_errors"]
        try:
            brief = read_json(path)
        except (OSError, ValueError):
            brief = {}
        design = approved(workspace, sid, "design") if not errors else False
        generated = production_current(workspace, sid) if not errors else False
        valid = generated and not inspection["artifact_errors"]
        accepted = valid and design and approved(workspace, sid, "scenario")
        old_review = latest_review(workspace, sid, "design") or latest_review(workspace, sid, "scenario")
        stale = bool(old_review and not design) or bool((workspace.output / "scenarios" / path.name).exists() and not generated)
        state = "blocked" if errors else "accepted" if accepted else "stale" if stale else "validated" if valid else "generated" if generated else "ready" if design else "draft"
        next_command = f"check --id {sid}" if errors or stale else f"review --id {sid} --stage scenario" if generated else f"generate --id {sid}" if design else f"review --id {sid} --stage design"
        rows.append({"id": sid, "state": state, "errors": errors, "next": "python -m data_gen " + next_command,
                     "generated": generated, "validated": valid, "design_approved": design,
                     "policy_discrepancies": inspection["discrepancies"],
                     "cases": [e["id"] for e in case_entries(brief)],
                     "owner": brief.get("owner", "chưa phân công"),
                     "reviewer": old_review.get("reviewer") if old_review else None})
        for key, value in {"planned": True, "generated": generated, "validated": valid, "accepted": accepted, "stale": stale}.items():
            counts[key] += int(value)
    transcripts = {"pending_review": 0, "rejected": 0, "accepted_current": 0, "stale": 0}
    for path in sorted((workspace.output / "transcripts").glob("*.json")):
        item = read_json(path)
        label = item.get("review_status")
        if label == "accepted":
            if approved(workspace, path.stem, "transcript") and production_current(workspace, item.get("source_scenario_id", "")):
                transcripts["accepted_current"] += 1
            else:
                transcripts["stale"] += 1
        elif label in transcripts:
            transcripts[label] += 1
    covered = {entry.get("coverage_key", entry["id"]) for row in rows if row["state"] == "accepted" for entry in catalog() if entry["id"] in row["cases"]}
    return {"scenarios": counts, "transcripts": transcripts, "accepted_case_families": sorted(covered),
            "rows": rows, "audio": "chặng sau, không suy từ số file", "btc_validator": "chưa xác minh"}


def main(argv: list[str] | None = None) -> None:
    """Năm thao tác thường ngày; các lệnh nâng cao vẫn ở package sở hữu."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Chọn case → Điền brief → Kiểm tra → Sinh → Duyệt")
    parser.add_argument("--briefs", type=Path, default=BRIEFS_DIR)
    parser.add_argument("--output", type=Path, default=OUTPUT_DIR)
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("draft", help="Tạo brief TODO, không ghi đè")
    new.add_argument("--case", required=True, choices=[entry["id"] for entry in catalog()])
    new.add_argument("--id", required=True)
    check_parser = commands.add_parser("check", help="Kiểm tra và xuất phiếu Markdown")
    check_parser.add_argument("--id", required=True)
    generation = commands.add_parser("generate", help="Sinh từ design đã duyệt; batch tối đa 5")
    generation.add_argument("--id", action="append", required=True)
    generation.add_argument("--dry-run", action="store_true", help="QA offline, không tính accepted")
    generation.add_argument("--candidate", action="store_true", help="Bản nháp API chưa duyệt, bắt buộc --output riêng")
    generation.add_argument("--seed", type=int, default=7)
    review_parser = commands.add_parser("review", help="Người trả lời checklist, quyết định theo hash")
    review_parser.add_argument("--id", required=True)
    review_parser.add_argument("--stage", choices=STAGES, required=True)
    status_parser = commands.add_parser("status", help="Trạng thái, coverage và thao tác kế tiếp")
    status_parser.add_argument("--json", action="store_true", help="Report đầy đủ cho script/đối chiếu")
    args = parser.parse_args(argv)
    workspace = Workspace(args.briefs.resolve(), args.output.resolve())
    report = None
    try:
        if args.command == "draft":
            print(draft(workspace, args.case, args.id))
        elif args.command == "check":
            result = check(workspace, args.id)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if result["design_errors"] or result["artifact_errors"]:
                raise SystemExit(1)
        elif args.command == "generate":
            if not 1 <= len(args.id) <= 5:
                raise ValueError("Mỗi batch từ 1 đến 5 scenario")
            if args.dry_run and workspace.output == OUTPUT_DIR:
                raise ValueError("Dry-run cần --output riêng để không ghi đè production")
            for identifier in args.id:
                print(generate_one(workspace, identifier, dry_run=args.dry_run, candidate=args.candidate, seed=args.seed))
        elif args.command == "review":
            print(json.dumps(review(workspace, args.id, args.stage), ensure_ascii=False, indent=2))
        else:
            report = status(workspace)
            if args.json:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            else:
                counts = report["scenarios"]
                print(f"Kế hoạch {counts['planned']} | API thật {counts['generated']} | kiểm tra đạt {counts['validated']} | accepted {counts['accepted']} | stale {counts['stale']}")
                print(f"C.1 accepted/current: {report['transcripts']['accepted_current']}. Audio/ASR chưa suy từ số file.")
                priority = {"blocked": 0, "stale": 1, "draft": 2, "ready": 3, "validated": 4, "generated": 5, "accepted": 6}
                pending = sorted((row for row in report["rows"] if row["state"] != "accepted"), key=lambda row: (priority[row["state"]], row["id"]))
                print("\nTối đa năm việc tiếp theo:")
                for row in pending[:5]:
                    print(f"- {row['id']} [{row['state']}]")
                    if row["errors"]:
                        print("  " + safe_text(row["errors"][0]))
                    print("  " + row["next"])
                print("\nDùng status --json để xem report đầy đủ; mỗi batch tối đa năm scenario.")
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, EOFError) as error:
        parser.exit(1, safe_text(error) + "\n")
    finally:
        if args.command != "status" or not args.json:
            from .tracking import write_tracker

            try:
                tracker = write_tracker(workspace, report)
                print(f"Bảng review tại {tracker}", file=sys.stderr)
            except (OSError, ValueError, KeyError, TypeError) as error:
                print(f"Chưa cập nhật được bảng review. {safe_text(error)}", file=sys.stderr)


if __name__ == "__main__":
    main()
