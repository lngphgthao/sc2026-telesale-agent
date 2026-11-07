"""Kiểm tra điều kiện tái sử dụng raw và artifact theo provenance."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from data_gen.config import PROMPT_VERSION
from data_gen.generation.provenance import (
    latest_manifest_entries,
    output_matches_manifest,
    raw_requires_regeneration,
)


def test_batch_does_not_reuse_dry_run_raw_for_production(tmp_path: Path) -> None:
    raw = tmp_path / "raw.json"
    raw.write_text(
        json.dumps(
            {
                "customer_turns": ["a", "b", "c", "d"],
                "customer_turns_asr": ["a", "b", "c", "d"],
                "generation_meta": {
                    "provider": "dry-run",
                    "model": "dry-run",
                    "prompt_version": PROMPT_VERSION,
                    "payload_digest": "digest",
                    "seed": 7,
                    "dry_run": True,
                },
            }
        ),
        encoding="utf-8",
    )
    assert raw_requires_regeneration(raw, dry_run=False, seed=7)
    assert not raw_requires_regeneration(raw, dry_run=True, seed=7)


def test_raw_requires_regeneration_when_asr_variant_is_missing(tmp_path: Path) -> None:
    raw = tmp_path / "raw.json"
    raw.write_text(
        json.dumps(
            {
                "customer_turns": ["a", "b", "c", "d"],
                "generation_meta": {
                    "input_mode": "asr_transcript",
                    "provider": "dry-run",
                    "model": "dry-run",
                    "prompt_version": PROMPT_VERSION,
                    "payload_digest": "digest",
                    "seed": 7,
                    "dry_run": True,
                },
            }
        ),
        encoding="utf-8",
    )
    assert raw_requires_regeneration(raw, dry_run=True, seed=7)


def test_raw_reuse_rejects_order_turns_missing_product_and_positive_intent(
    tmp_path: Path,
) -> None:
    raw = tmp_path / "raw.json"
    raw.write_text(
        json.dumps(
            {
                "customer_turns": [
                    "Mình đang xem giày.",
                    "Mình chưa muốn đặt hàng.",
                    "Để mình cân nhắc thêm.",
                ],
                "customer_turns_asr": ["xem giay", "chua muon dat hang", "can nhac"],
                "generation_meta": {
                    "provider": "dry-run",
                    "model": "dry-run",
                    "prompt_version": PROMPT_VERSION,
                    "payload_digest": "digest",
                    "seed": 7,
                    "dry_run": True,
                },
            }
        ),
        encoding="utf-8",
    )
    order_payload = {
        "expected_outcome": "chot_don",
        "facts_established": {
            "quantity": 1,
            "payment": "COD",
            "address_confirmed": True,
            "customer_address_to_confirm": "Số 1, Hà Nội",
            "requested_variant_size": 38,
            "requested_variant_color": "trắng",
        },
        "visible_products": [{"name": "Giày sneaker Urban Classic"}],
    }

    assert raw_requires_regeneration(
        raw, dry_run=True, seed=7, order_payload=order_payload
    )


def test_batch_output_reuse_requires_current_code_and_matching_digests(
    tmp_path: Path,
) -> None:
    manifest = tmp_path / "manifest.jsonl"
    output = tmp_path / "scenario.json"
    sidecar = tmp_path / "scenario.metadata.json"
    output.write_text('{"scenario_id":"SC-1"}', encoding="utf-8")
    sidecar.write_text('{"story_hints":{}}', encoding="utf-8")
    entry = {
        "brief_id": "SC-1",
        "code_digest": "code-v1",
        "output_digest": hashlib.sha256(output.read_bytes()).hexdigest(),
        "sidecar_digest": hashlib.sha256(sidecar.read_bytes()).hexdigest(),
        "status": "ok",
    }
    manifest.write_text(json.dumps(entry) + "\n", encoding="utf-8")
    latest = latest_manifest_entries(manifest)
    assert output_matches_manifest(latest["SC-1"], output, sidecar, "code-v1")
    assert not output_matches_manifest(latest["SC-1"], output, sidecar, "code-v2")
    output.write_text('{"scenario_id":"SC-1","changed":true}', encoding="utf-8")
    assert not output_matches_manifest(latest["SC-1"], output, sidecar, "code-v1")
