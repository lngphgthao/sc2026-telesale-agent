"""Sinh phản hồi theo prefix, giữ thời điểm tiết lộ facts và evidence."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Callable

from ..config import PROMPTS_DIR
from ..generation.policy_evidence import public_projection
from ..validation.policy_claims import validate_policy_claims
from ..reference_data import sensitive_values


SYSTEM = (PROMPTS_DIR / "transcript_replies_v1.txt").read_text(
    encoding="utf-8"
).strip()


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold()


def _quotes(evidence: object, source: str) -> bool:
    """Evidence phải là đoạn liên tục của lượt; chỉ bỏ qua chữ hoa và khoảng trắng."""
    return isinstance(evidence, str) and bool(evidence.strip()) and _fold(evidence) in _fold(source)


STYLE_ATTEMPTS = 3
STYLE_FEEDBACK = ("Bản trước dùng quá nhiều “dạ”, “vâng”, “ạ”. Viết lại cùng nội dung, "
                  "tối đa một trong ba từ này và không mở đầu bằng “Dạ”.")
_PARTICLE = re.compile(r"(?<!\w)(?:dạ\s+vâng|dạ|vâng|ạ)(?!\w)", re.IGNORECASE)
_LEADING_PARTICLE = re.compile(r"^\s*(?:dạ|vâng)(?:\s+vâng)?(?!\w)\s*[,.!]?\s*", re.IGNORECASE)


def _soften(reply: str) -> str:
    """Bỏ “Dạ/Vâng” mở đầu khi phần còn lại vẫn có từ đệm, tránh đệm hai lần trong một lượt."""
    stripped = _LEADING_PARTICLE.sub("", reply, count=1)
    if stripped == reply or not _PARTICLE.search(stripped) or not _PARTICLE.sub("", stripped).strip(" .,!?…"):
        return reply
    return stripped[:1].upper() + stripped[1:]


def _align_evidence(evidence: object, reply: str) -> object:
    """Evidence chép từ bản trước chuẩn hóa vẫn phải trỏ đúng vào reply cuối."""
    if isinstance(evidence, str) and not _quotes(evidence, reply):
        return _LEADING_PARTICLE.sub("", evidence, count=1)
    return evidence


def generate_replies(
    customers: list[str], call: dict, caller: dict, previous_calls: list[dict],
    *, completion: Callable[..., str], seed: int, dry_run: bool,
    exchanges: list[dict] | None = None, catalog_variants: list[dict] | None = None,
) -> tuple[list[str], list[dict]]:
    """Chỉ mở evidence giao dịch ở lượt cuối và kiểm tra từng câu trả lời."""
    prefix: list[dict] = []
    replies, annotations = [], []
    truth = public_projection(call.get("ground_truth_facts", {}), call["call_date"],
                              preserve_fictional_pii=True)
    for index, customer in enumerate(customers):
        prefix.append({"speaker": "customer", "text": customer})
        available = dict(truth)
        if index != len(customers) - 1:
            available.pop("execution_evidence", None)
        payload = {
            "call_date": call["call_date"], "channel": call["channel"],
            "honorific": caller.get("honorific"), "previous_calls": previous_calls,
            "conversation_prefix": prefix, "current_customer_message": customer,
            "tool_facts": {**available, "catalog_variants": catalog_variants} if catalog_variants else available,
        }
        if dry_run:
            reply = "Dạ em đã ghi nhận nhu cầu của mình ạ."
            metadata = {}
        else:
            for attempt in range(STYLE_ATTEMPTS):
                request = payload if attempt == 0 else {**payload, "style_feedback": STYLE_FEEDBACK}
                attempt_seed = seed + index + 1000 * attempt
                raw_response = completion(
                    SYSTEM, json.dumps(request, ensure_ascii=False),
                    seed=attempt_seed, temperature=0.2, dry_run=False,
                )
                if exchanges is not None:
                    exchanges.append({"system": SYSTEM, "request": request,
                                      "response": raw_response, "seed": attempt_seed})
                response = json.loads(raw_response)
                if not isinstance(response, dict) or not isinstance(response.get("reply"), str):
                    raise ValueError("Phản hồi transcript cần object có reply và annotation")
                reply = _soften(response["reply"].strip())
                if len(_PARTICLE.findall(reply)) <= 1:
                    break
            else:
                raise ValueError("Lời agent vẫn dùng quá nhiều dạ/vâng/ạ sau khi thử lại")
            metadata = {key: response.get(key) for key in ("customer_annotation", "agent_annotation")}
            if any(not isinstance(item, dict) for item in metadata.values()):
                raise ValueError("Thiếu annotation theo lượt")
            agent = metadata["agent_annotation"]
            agent["evidence"] = _align_evidence(agent.get("evidence"), reply)
            for commitment in agent.get("commitments") if isinstance(agent.get("commitments"), list) else []:
                if isinstance(commitment, dict):
                    commitment["evidence"] = _align_evidence(commitment.get("evidence"), reply)
            for key, item in metadata.items():
                source = customer if key == "customer_annotation" else reply
                if (item.get("sentiment") not in {"positive", "neutral", "negative"}
                        or not isinstance(item.get("commitments"), list)
                        or item.get("objection_type") not in {
                            "price_budget", "product_fit", "trust_policy", "timing_decision", "none", "other"
                        }
                        or item.get("handling") is not None and not isinstance(item["handling"], str)
                        or not item.get("intent") or not _quotes(item.get("evidence"), source)):
                    raise ValueError("Annotation thiếu nguồn nguyên văn hoặc sai schema")
                for commitment in item["commitments"]:
                    if (not isinstance(commitment, dict) or not isinstance(commitment.get("action"), str)
                            or not _quotes(commitment.get("evidence"), source)):
                        raise ValueError("Cam kết thiếu action hoặc evidence của đúng lượt")
                    if commitment.get("due_at") is not None:
                        datetime.fromisoformat(commitment["due_at"])
        if not reply:
            raise ValueError("Lời agent rỗng")
        if any(value in reply for value in sensitive_values(call.get("facts_established", {}))):
            raise ValueError("Agent lặp lại đầy đủ CCCD/STK của khách")
        issues = validate_policy_claims([{"speaker": "agent", "text": reply}], available)
        if issues:
            raise ValueError("Lời agent sai evidence/policy: " + ", ".join(issues))
        replies.append(reply)
        annotations.append({"customer_idx": 2 * index + 1, "agent_idx": 2 * index + 2, **metadata})
        prefix.append({"speaker": "agent", "text": reply})
    return replies, annotations
