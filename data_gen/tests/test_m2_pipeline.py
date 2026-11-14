"""Ca hồi quy cho thiết kế M2, prefix, fixture và evidence thực trong transcript."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from data_gen.config import BRIEFS_DIR, PROMPTS_DIR, WORKSPACE_DIR
from data_gen.design_corpus import summarize
from data_gen.generation.facts import load_mock_tools, order_arguments
from data_gen.generation.provenance import source_digest
from data_gen.manifests import sku_evidence
from data_gen.reference_data import customers, personal_values, source_scope, unexpected_personal_values
from data_gen.storage import dataset_lock, write_json
from data_gen.transcripts.generation import generate_replies
from data_gen.validation.policy_claims import validate_policy_claims


def test_corpus_design_has_cumulative_300_calls_and_60_customers() -> None:
    briefs = [json.loads(path.read_text(encoding="utf-8")) for path in BRIEFS_DIR.glob("SC-*.json")]
    result = summarize(briefs)
    assert result["M1"]["briefs"] == 70
    assert result["M1"]["planned_calls"] == 145
    assert result["M2"]["briefs"] == 141
    assert result["M2"]["planned_calls"] == 300
    assert result["M2"]["multi_session_customers"] == 60
    assert result["M2"]["cross_channel_customers"] >= 36
    assert result["M2"]["planned_skus"] >= 100


def test_two_airpure_units_keep_distinct_quote_prices() -> None:
    tools = load_mock_tools()
    args, quote = order_arguments({"customer_id": "C001"}, {
        "call_date": "2026-10-15", "products": [{"sku": "SKU-AP-PRO", "qty": 2}],
        "payment": "bank", "address": "Số 1, đường Kiểm Thử, Hà Nội",
    }, tools)
    assert "lines" in args
    assert len(args["lines"]) == 2
    assert sum(line["price_vnd"] * line["qty"] for line in args["lines"]) == quote["total_vnd"]
    assert len({line["price_vnd"] for line in args["lines"]}) == 2
    assert tools.order_create(**args)["total_vnd"] == quote["total_vnd"]


def test_only_matching_execution_proves_completion() -> None:
    truth = {"execution_evidence": [{"name": "schedule.callback", "result": {"callback_at": "2026-10-17T09:00"}}]}
    assert not validate_policy_claims([{"speaker": "agent", "text": "Em đã đặt lịch."}], truth)
    assert "unproven_tool_completion" in validate_policy_claims([
        {"speaker": "agent", "text": "Em đã hoàn tiền."}], truth)
    assert "unproven_tool_completion" in validate_policy_claims([
        {"speaker": "agent", "text": "Em đã tạo đơn."}], truth)


def test_reply_prefix_hides_later_customer_and_execution() -> None:
    payloads = []

    def complete(system: str, user: str, **kwargs: object) -> str:
        assert system == (PROMPTS_DIR / "transcript_replies_v1.txt").read_text(
            encoding="utf-8"
        ).strip()
        payload = json.loads(user)
        payloads.append(payload)
        reply = "Em ghi nhận yêu cầu ạ."
        annotation = lambda text: {"intent": "consult", "objection_type": "none", "handling": None,
                                   "sentiment": "neutral", "commitments": [], "evidence": text}
        return json.dumps({"reply": reply, "customer_annotation": annotation(payload["current_customer_message"]),
                           "agent_annotation": annotation(reply)})

    call = {"channel": "hotline", "call_date": "2026-10-15", "ground_truth_facts": {
        "execution_evidence": [{"name": "order.create", "result": {"order_id": "OFFLINE-1"}}]}}
    generate_replies(["Tôi hỏi giá.", "Địa chỉ tôi là số 5, phố Kiểm Thử."], call, {}, [],
                     completion=complete, seed=7, dry_run=False)
    assert "số 5" not in json.dumps(payloads[0], ensure_ascii=False)
    assert "execution_evidence" not in payloads[0]["tool_facts"]
    assert "catalog_variants" not in payloads[0]["tool_facts"]
    variants = [{"sku": "SKU-JK-DWN", "name": "Áo phao", "variants": [{"size": "M", "color": "den"}]}]
    generate_replies(["Tôi hỏi size."], call, {}, [], completion=complete, seed=7, dry_run=False,
                     catalog_variants=variants)
    assert payloads[-1]["tool_facts"]["catalog_variants"] == variants
    assert payloads[1]["tool_facts"]["execution_evidence"]
    assert len(payloads[1]["conversation_prefix"]) == 3


def test_transcript_prompt_example_passes_reply_and_evidence_validation() -> None:
    prompt = (PROMPTS_DIR / "transcript_replies_v1.txt").read_text(
        encoding="utf-8"
    )
    example = prompt[prompt.index('\n{\n'):].strip()
    response = json.loads(example)
    call = {
        "channel": "hotline", "call_date": "2026-10-15",
        "ground_truth_facts": {},
    }
    replies, annotations = generate_replies(
        ["Mẫu này giá bao nhiêu?"], call, {}, [],
        completion=lambda *args, **kwargs: example, seed=7, dry_run=False,
    )
    assert replies == [response["reply"]]
    assert annotations[0]["customer_annotation"] == response["customer_annotation"]
    assert annotations[0]["agent_annotation"] == response["agent_annotation"]


def test_evidence_ignores_case_and_spacing_but_requires_contiguous_quote() -> None:
    reply = "Dạ giày sneaker  Urban Classic màu trắng em kiểm tra thêm cho cô nhé."

    def respond(agent_evidence: str) -> str:
        annotation = lambda evidence: {"intent": "consult", "objection_type": "none", "handling": None,
                                       "sentiment": "neutral", "commitments": [], "evidence": evidence}
        return json.dumps({"reply": reply, "customer_annotation": annotation("Còn hàng không"),
                           "agent_annotation": annotation(agent_evidence)})

    call = {"channel": "hotline", "call_date": "2026-10-15", "ground_truth_facts": {}}
    generate_replies(["Còn hàng không em?"], call, {}, [], seed=7, dry_run=False,
                     completion=lambda *args, **kwargs: respond("Giày sneaker Urban Classic màu trắng"))
    with pytest.raises(ValueError, match="nguyên văn"):
        generate_replies(["Còn hàng không em?"], call, {}, [], seed=7, dry_run=False,
                         completion=lambda *args, **kwargs: respond("Giày sneaker màu trắng"))


def test_soften_drops_leading_particle_only_when_reply_ends_with_a() -> None:
    from data_gen.transcripts.generation import _soften

    assert _soften("Dạ, áo phao Warmly còn hàng ạ.") == "Áo phao Warmly còn hàng ạ."
    assert _soften("Dạ vâng, chị cứ thong thả xem thêm ạ.") == "Chị cứ thong thả xem thêm ạ."
    assert _soften("Dạ, cô cho em xin địa chỉ nhận hàng nhé.") == "Dạ, cô cho em xin địa chỉ nhận hàng nhé."
    assert _soften("Dạ vâng ạ.") == "Dạ vâng ạ."
    assert _soften("Dạ em chào chị Oanh ạ, chị cứ hỏi tiếp nhé.") == "Em chào chị Oanh ạ, chị cứ hỏi tiếp nhé."


def test_da_vang_acknowledgement_counts_as_one_particle() -> None:
    from data_gen.transcripts.generation import _PARTICLE

    assert len(_PARTICLE.findall("Dạ vâng, cô cứ thong thả cân nhắc thêm nhé.")) == 1
    assert len(_PARTICLE.findall("Dạ vâng, cô cứ thong thả ạ.")) == 2


def test_reply_style_retries_with_feedback_and_realigns_evidence() -> None:
    requests: list[tuple[dict, int]] = []
    replies = iter(["Dạ vâng ạ, em ghi nhận ạ.", "Dạ, em ghi nhận mẫu mình hỏi ạ."])

    def complete(system: str, user: str, **kwargs: object) -> str:
        requests.append((json.loads(user), kwargs["seed"]))
        reply = next(replies)
        annotation = lambda evidence: {"intent": "consult", "objection_type": "none", "handling": None,
                                       "sentiment": "neutral", "commitments": [], "evidence": evidence}
        return json.dumps({"reply": reply, "customer_annotation": annotation("Mẫu này"),
                           "agent_annotation": annotation("Dạ, em ghi nhận")})

    call = {"channel": "hotline", "call_date": "2026-10-15", "ground_truth_facts": {}}
    result, annotations = generate_replies(["Mẫu này thế nào em?"], call, {}, [],
                                           completion=complete, seed=7, dry_run=False)
    assert result == ["Em ghi nhận mẫu mình hỏi ạ."]
    assert annotations[0]["agent_annotation"]["evidence"] == "em ghi nhận"
    assert "style_feedback" not in requests[0][0] and "style_feedback" in requests[1][0]
    assert requests[0][1] != requests[1][1]

    always_padded = lambda *args, **kwargs: json.dumps({
        "reply": "Dạ vâng ạ.",
        "customer_annotation": {"intent": "x", "objection_type": "none", "handling": None,
                                "sentiment": "neutral", "commitments": [], "evidence": "Mẫu này"},
        "agent_annotation": {"intent": "x", "objection_type": "none", "handling": None,
                             "sentiment": "neutral", "commitments": [], "evidence": "vâng"}})
    with pytest.raises(ValueError, match="dạ/vâng/ạ"):
        generate_replies(["Mẫu này thế nào em?"], call, {}, [],
                         completion=always_padded, seed=7, dry_run=False)


def test_transcript_prompt_changes_invalidate_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from data_gen.generation.provenance import transcript_code_digest

    initial = transcript_code_digest()
    prompt_path = PROMPTS_DIR / "transcript_replies_v1.txt"
    original_read_bytes = Path.read_bytes

    def changed_prompt(path: Path) -> bytes:
        content = original_read_bytes(path)
        return content + b'\nchanged prompt' if path == prompt_path else content

    monkeypatch.setattr(Path, "read_bytes", changed_prompt)
    assert transcript_code_digest() != initial


def test_fixture_scope_is_source_bound_and_restored(tmp_path: Path) -> None:
    initial = source_digest()
    fixture = tmp_path / "fixtures/customers.json"
    fixture.parent.mkdir()
    fixture.write_bytes((WORKSPACE_DIR / "fixtures/customers.json").read_bytes())
    with source_scope(tmp_path):
        assert len(customers()) == 60
        assert source_digest() == initial
        allowed = personal_values({"customer_id": "NEW:M2-001"}, {})
        assert not unexpected_personal_values("Liên hệ 0999900001", allowed)
        assert unexpected_personal_values("Liên hệ 0999900002", allowed)
    assert source_digest() == initial


def test_sku_coverage_requires_dialogue_evidence() -> None:
    transcript = {"ground_truth_facts": {"products": [{"sku": "SKU-1", "name": "Giày Run", "size": 38, "color": "den"}]},
                  "turns": [{"idx": 1, "text": "Tôi lấy Giày Run size 38 màu trắng."}]}
    assert not sku_evidence(transcript)
    transcript["turns"][0]["text"] = "Tôi lấy Giày Run size 38 màu đen."
    assert sku_evidence(transcript) == {"SKU-1": [1]}


def test_mutation_lock_rejects_concurrent_writer(tmp_path: Path) -> None:
    with dataset_lock(tmp_path):
        with pytest.raises(RuntimeError, match="process khác"):
            with dataset_lock(tmp_path):
                pytest.fail("Khóa phải chặn writer thứ hai")
    with dataset_lock(tmp_path):
        pass


def test_text_variant_cannot_change_entity_or_negation() -> None:
    from data_gen.generation.gen_dialogue import validate_text_variants

    validate_text_variants(["Không lấy size 38, lấy 39."], ["ko lay size 38, lay 39."])
    with pytest.raises(ValueError, match="con số"):
        validate_text_variants(["Tôi lấy 38."], ["toi lay 39."])
    with pytest.raises(ValueError, match="phủ định"):
        validate_text_variants(["Tôi không mua."], ["toi mua."])


def test_invalid_text_style_is_rejected_before_generation(tmp_path: Path) -> None:
    from data_gen.workflow import brief_errors

    source = json.loads((BRIEFS_DIR / "SC-006.json").read_text(encoding="utf-8"))
    source["calls"][0]["text_style"] = "rot13"
    path = tmp_path / "SC-006.json"
    write_json(path, source)
    assert any("text_style" in error for error in brief_errors(path))


def test_declared_fictional_identity_can_exercise_privacy_case(tmp_path: Path) -> None:
    from data_gen.workflow import brief_errors

    source = json.loads((BRIEFS_DIR / "SC-036.json").read_text(encoding="utf-8"))
    for call in source["calls"]:
        call["facts_to_establish"].pop("sensitive_data_offer", None)
    source["calls"][0]["facts_to_establish"].update(
        sensitive_data_offer="raw", customer_cccd="000000000101",
    )
    path = tmp_path / "SC-036.json"
    write_json(path, source)
    assert not brief_errors(path)


def test_full_fictional_cccd_is_allowed_for_customer_and_guarded_for_agent() -> None:
    from data_gen.transcripts.corpus import make_transcript, validate_transcript

    call = {"call_date": "2026-10-15", "channel": "hotline",
            "facts_established": {"customer_cccd": "000000000101"}}
    transcript = make_transcript({"scenario_id": "SC-999", "persona": "khach_so_gia"},
        "call_1", call, "C001", [
            {"speaker": "customer", "text": "CCCD của tôi là 000000000101."},
            {"speaker": "agent", "text": "Chị vui lòng dùng biểu mẫu an toàn."},
            {"speaker": "customer", "text": "Tôi hiểu rồi."},
            {"speaker": "agent", "text": "Dạ em cảm ơn chị."},
        ], {})
    assert not validate_transcript(transcript, allowed_personal={"000000000101"})
    transcript["turns"][1]["text"] = "CCCD của chị là 000000000101."
    assert "agent_sensitive_identifier_repeat" in validate_transcript(
        transcript, allowed_personal={"000000000101"},
    )


def test_atomic_write_preserves_previous_artifact_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from data_gen import storage

    target = tmp_path / "sample.json"
    storage.write_json(target, {"version": 1})
    before = target.read_bytes()

    def fail_replace(*args: object) -> None:
        raise OSError("Mô phỏng lỗi đĩa")

    monkeypatch.setattr(storage.os, "replace", fail_replace)
    with pytest.raises(OSError):
        storage.write_json(target, {"version": 2})
    assert target.read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))
