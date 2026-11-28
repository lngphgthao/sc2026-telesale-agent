"""Load a scenario's BTC ``seed_history`` as sessions that already happened.

Only the token-protected evaluation endpoint calls this. Seeded memory never enters a
trace's ``memory_writes``: nothing here goes through the agent's tools.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from vectoriis.modules.customers.profile_keys import NUMERIC_PROFILE_KEYS

# Same lifetimes as a fact committed at the end of a real call.
_TTL_DAYS = {"budget_vnd": 30, "blocker": 30, "objection": 30, "competitor_price_vnd": 30,
             "address": 90, "size": 180, "room_area_m2": 365}
_FIELD_ALIASES = {"interest_sku": "product_advised", "dia_chi": "address"}
_OUTCOMES = {"hen_goi_lai", "chot_don", "tu_choi", "chuyen_may", "khac"}
_CHANNELS = {"phone": "hotline", "hotline": "hotline", "chat_fanpage": "chat_fanpage",
             "zalo_oa": "zalo_oa", "web_chat": "web_chat"}


class SeedFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str = Field(min_length=1, max_length=80)
    value: Any
    as_of: dt.date | None = None

    @field_validator("value")
    @classmethod
    def value_is_present(cls, value):
        if value is None or value == "":
            raise ValueError("seed fact value must not be empty")
        return value


class SeedSession(BaseModel):
    """One item of ``seed_history``: the CRM call-history fields plus optional ``facts``."""

    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=80)
    date: dt.date
    channel: str = Field(min_length=1, max_length=40)
    summary: str = Field(min_length=1, max_length=4000)
    outcome: str = Field(min_length=1, max_length=40)
    facts: list[SeedFact] = Field(default_factory=list)


def parse_seed_history(items: Any) -> list[dict]:
    """Validate the items and return JSON-ready dicts, oldest first."""
    if not isinstance(items, list):
        raise ValueError("seed_history must be an array")
    sessions = [SeedSession.model_validate(item) for item in items]
    if len({item.session_id for item in sessions}) != len(sessions):
        raise ValueError("seed_history session_id values must be unique")
    return [item.model_dump(mode="json") for item in sorted(sessions, key=lambda item: item.date)]


def _mentioned_skus(summary: str) -> list[str]:
    from vectoriis.modules.speech.entity_extraction import _catalog_skus
    from vectoriis.agent.tool_execution import catalog_products

    products = tuple(catalog_products())
    found = [item["sku"] for item in products
             if re.search(rf"(?<![\w-]){re.escape(item['sku'])}(?![\w-])", summary, re.I)]
    return found + [sku for sku in _catalog_skus(summary, products) if sku not in found]


def _facts_from_summary(summary: str) -> dict[str, Any]:
    """The deterministic extraction a real session commit applies to what the customer said."""
    from vectoriis.agent.nodes.persistence_nodes import _stated_profile_facts
    from vectoriis.agent.guardrails.privacy import _ADDRESS

    facts = dict(_stated_profile_facts(summary))
    address = _ADDRESS.search(summary)
    if address:
        facts["address"] = address.group(2).strip(" ,;")
    skus = _mentioned_skus(summary)
    if skus:
        facts["product_advised"] = skus[-1]
    return facts


def session_facts(session: dict) -> list[dict]:
    """Facts of one seeded session. Missing or empty ``facts`` means: read the summary."""
    declared = session.get("facts") or []
    if not declared:
        declared = [{"field": key, "value": value} for key, value in _facts_from_summary(session["summary"]).items()]
    facts = []
    for item in declared:
        key = _FIELD_ALIASES.get(item["field"], item["field"])
        value = item["value"]
        if key in NUMERIC_PROFILE_KEYS and isinstance(value, str) and value.strip().isdigit():
            value = int(value.strip())
        facts.append({"key": key, "value": value, "as_of": item.get("as_of") or session["date"]})
    return facts


def episode_payload(session: dict) -> dict:
    facts = {fact["key"]: fact["value"] for fact in session_facts(session)}
    skus = [facts["product_advised"]] if isinstance(facts.get("product_advised"), str) else []
    skus += [sku for sku in _mentioned_skus(session["summary"]) if sku not in skus]
    from vectoriis.agent.tool_execution import catalog_products
    names = {item["sku"]: item.get("name") for item in catalog_products()}
    products = [{"sku": sku, **({"name": names[sku]} if names.get(sku) else {})} for sku in skus]
    blocker = facts.get("blocker")
    outcome = session["outcome"] if session["outcome"] in _OUTCOMES else "khac"
    return {
        "summary": session["summary"],
        "outcome": outcome,
        "channel": _CHANNELS.get(session["channel"], "hotline"),
        "products_advised": products,
        "open_blockers": [str(blocker)] if blocker else [],
        "open_questions": [],
        "next_actions": [],
        "event_ids": [],
        "seed_session_id": session["session_id"],
    }


def insert_seed_sessions(connection, sessions: list[dict], customer_id: str, next_session_id) -> list[str]:
    """Create the ended session rows inside the scenario registration transaction."""
    created = []
    for session in sessions:
        session_id = next_session_id(connection)
        payload = episode_payload(session)
        at = f"{session['date']}T12:00:00+07:00"
        connection.execute(text(
            "INSERT INTO conversation_sessions (session_id, customer_id, channel, call_date, status, outcome, started_at, ended_at) "
            "VALUES (:id, :customer, :channel, :date, 'ended', :outcome, :at, :at)"
        ), {"id": session_id, "customer": customer_id, "channel": payload["channel"],
            "date": session["date"], "outcome": payload["outcome"], "at": at})
        created.append(session_id)
    return created


def write_seed_memory(store, customer_id: str, sessions: list[dict], session_ids: list[str]) -> None:
    """Episodes and profile facts, with ``as_of`` as the effective time of each value.

    Values are written oldest first, so the newest ``as_of`` of a field becomes current and
    the older ones stay in its version history.
    """
    pending = []
    for order, (session, session_id) in enumerate(zip(sessions, session_ids)):
        at = f"{session['date']}T12:00:00+07:00"
        store.save_episode(session_id=session_id, customer_id=customer_id, ended_at=at,
                           payload=episode_payload(session))
        with store.engine.begin() as connection:
            # Briefs order episodes by generated_at: a seeded call must sit on its own date.
            connection.execute(text("UPDATE episodes SET generated_at = :at WHERE session_id = :id"),
                               {"at": at, "id": session_id})
        pending.extend((fact["as_of"], order, session_id, fact) for fact in session_facts(session))

    from vectoriis.common.privacy import mask_identifiers
    for as_of, _order, session_id, fact in sorted(pending, key=lambda item: item[:2]):
        record = {"key": fact["key"], "value": mask_identifiers(fact["value"], fact["key"]), "op": "set"}
        if fact["key"] in _TTL_DAYS:
            record["valid_until"] = (dt.date.fromisoformat(as_of) + dt.timedelta(days=_TTL_DAYS[fact["key"]])).isoformat()
        store.save_profile_facts(customer_id=customer_id, facts=[record], session_id=session_id,
                                 updated_at=f"{as_of}T12:00:00+07:00", source_kind="customer_stated")
