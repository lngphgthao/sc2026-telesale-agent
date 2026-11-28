"""Queue profile facts for Mem0 after Postgres has stored them."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import text

from vectoriis.modules.customers.profile_keys import DURABLE_PROFILE_KEYS, profile_value_type_ok

logger = logging.getLogger(__name__)

_MAPPED_KEYS = frozenset(DURABLE_PROFILE_KEYS) | {"price_quoted_vnd"}


def enqueue_fact_versions(store, version_ids: List[str]) -> None:
    """One pending upsert row per profile version. Missing table is a no-op."""
    if not version_ids or not store._optional_columns("memory_outbox"):
        return
    with store.engine.begin() as connection:
        for version_id in version_ids:
            if not version_id:
                continue
            existing = connection.execute(text(
                "SELECT outbox_id FROM memory_outbox "
                "WHERE fact_version_id = :version_id AND operation = 'upsert' AND status = 'pending'"
            ), {"version_id": version_id}).scalar()
            if existing:
                continue
            connection.execute(text(
                "INSERT INTO memory_outbox (outbox_id, fact_version_id, operation, status, attempts) "
                "VALUES (:outbox_id, :fact_version_id, 'upsert', 'pending', 0)"
            ), {"outbox_id": _next_outbox_id(connection), "fact_version_id": version_id})


def process_memory_outbox(store, client=None) -> int:
    """Send pending fact rows to Mem0. No client leaves the rows pending."""
    if not store._optional_columns("memory_outbox"):
        return 0
    client = _mem0_client() if client is None else client
    if client is None:
        return 0
    with store.engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT outbox_id, fact_version_id, attempts FROM memory_outbox "
            "WHERE status = 'pending' AND fact_version_id IS NOT NULL "
            "ORDER BY created_at"
        )).mappings().all()
    written = 0
    for row in rows:
        try:
            fact = _fact_for_version(store, row["fact_version_id"])
            if fact is None:
                _mark(store, row["outbox_id"], "failed", int(row["attempts"] or 0) + 1, None)
                continue
            memory_id = _memory_id(client.add(
                f"{fact['key']}: {json.dumps(fact['value'], ensure_ascii=False)}",
                user_id=fact["customer_id"],
                metadata={"key": fact["key"], "value": fact["value"]},
            ))
            _mark(store, row["outbox_id"], "done", int(row["attempts"] or 0) + 1, memory_id)
            written += 1
        except Exception:
            logger.warning("mem0 outbox row %s failed", row["outbox_id"], exc_info=True)
            _mark(store, row["outbox_id"], "failed", int(row["attempts"] or 0) + 1, None)
    return written


def merge_mem0_profile(customer_id: str | None, profile_facts: Dict[str, Any]) -> Dict[str, Any]:
    """Fill mapped keys Postgres does not have. A Mem0 error keeps the Postgres map."""
    if not customer_id:
        return profile_facts
    client = _mem0_client()
    if client is None:
        return profile_facts
    try:
        hits = client.search("profile", user_id=customer_id) or []
    except Exception:
        logger.warning("mem0 search failed for %s", customer_id, exc_info=True)
        return profile_facts
    merged = dict(profile_facts)
    for hit in hits:
        key, value = _parsed_fact(hit)
        if key in (None, "order") or key not in _MAPPED_KEYS or not profile_value_type_ok(key, value):
            continue
        if key in merged:
            continue
        merged[key] = value
    return merged


def _mem0_client():
    if not os.getenv("MEM0_API_KEY"):
        return None
    try:
        from mem0 import MemoryClient
    except Exception:
        logger.warning("mem0 client is not available", exc_info=True)
        return None
    try:
        return MemoryClient(api_key=os.environ["MEM0_API_KEY"])
    except Exception:
        logger.warning("mem0 client could not start", exc_info=True)
        return None


def _next_outbox_id(connection) -> str:
    current = connection.execute(text(
        "SELECT outbox_id FROM memory_outbox WHERE outbox_id LIKE 'OBX%' "
        "ORDER BY outbox_id DESC LIMIT 1"
    )).scalar()
    number = int(str(current)[3:]) + 1 if current else 1
    return f"OBX{number:08d}"


def _fact_for_version(store, version_id: str) -> Dict[str, Any] | None:
    with store.engine.connect() as connection:
        row = connection.execute(text(
            "SELECT pf.customer_id, pf.profile_key, fv.value "
            "FROM profile_fact_versions fv JOIN profile_facts pf ON pf.fact_id = fv.fact_id "
            "WHERE fv.version_id = :version_id"
        ), {"version_id": version_id}).mappings().first()
    if row is None or not row["customer_id"]:
        return None
    value = row["value"]
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            pass
    return {"customer_id": row["customer_id"], "key": row["profile_key"], "value": value}


def _mark(store, outbox_id: str, status: str, attempts: int, memory_id: str | None) -> None:
    with store.engine.begin() as connection:
        connection.execute(text(
            "UPDATE memory_outbox SET status = :status, attempts = :attempts, "
            "mem0_memory_id = :memory_id, processed_at = :processed_at "
            "WHERE outbox_id = :outbox_id"
        ), {
            "status": status,
            "attempts": attempts,
            "memory_id": memory_id,
            "processed_at": datetime.now(timezone.utc).isoformat(),
            "outbox_id": outbox_id,
        })


def _memory_id(result: Any) -> str | None:
    if isinstance(result, dict):
        if result.get("id") or result.get("memory_id"):
            return str(result.get("id") or result.get("memory_id"))
        results = result.get("results") or []
        if results and isinstance(results[0], dict):
            return str(results[0].get("id") or results[0].get("memory_id") or "") or None
    return None


def _parsed_fact(hit: Any) -> tuple[str | None, Any]:
    if not isinstance(hit, dict):
        return None, None
    meta = hit.get("metadata") or {}
    if isinstance(meta, dict) and isinstance(meta.get("key"), str):
        return meta["key"], meta.get("value")
    text_value = hit.get("memory") or hit.get("content") or hit.get("text") or ""
    if not isinstance(text_value, str) or ":" not in text_value:
        return None, None
    key, raw = text_value.split(":", 1)
    raw = raw.strip()
    try:
        value = json.loads(raw)
    except ValueError:
        value = raw
    return key.strip(), value
