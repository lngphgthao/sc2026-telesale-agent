"""Persistent benchmark namespaces and at-most-once execution claims."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from functools import wraps
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import MetaData, Table, select, text
from sqlalchemy.exc import OperationalError

from vectoriis.agent.timing import timed
from vectoriis.eval.context import EvaluationScope
from vectoriis.eval.environment import data_schema, verify_database, in_evaluation_storage
from vectoriis.eval.seed_history import insert_seed_sessions, write_seed_memory
from vectoriis.modules.memory.working.postgres_store import get_postgres_memory_store


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def replay_or_reject(previous: dict, fingerprint: str) -> dict:
    if previous["request_hash"] != fingerprint:
        raise HTTPException(409, "Logical turn has a different payload")
    if previous["state"] == "succeeded":
        return previous["response_json"]
    raise HTTPException(409, {"state": previous["state"], "error": previous["error"],
                             "message": "The graph will not be replayed; execution is running or indeterminate"})


def _engine():
    engine = get_postgres_memory_store().engine
    verify_database(engine)
    return engine


def _retry_dropped_connection(function):
    """The Supabase pooler sometimes closes a live connection. The transaction has rolled back, so run it again."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        for attempt in range(3):
            try:
                return function(*args, **kwargs)
            except OperationalError:
                if attempt == 2:
                    raise
                time.sleep(0.4 * (attempt + 1))
    return wrapped


def _next_id(connection, table: str, column: str, prefix: str, width: int) -> str:
    lock = "sc2026-session-id" if prefix == "S" else "sc2026-customer-id"
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtext(current_schema() || ':' || :key))"), {"key": lock})
    number = connection.execute(text(
        f"SELECT MAX(CAST(substring({column} from :pattern) AS integer)) FROM {table}"
    ), {"pattern": f"^{prefix}([0-9]+)$"}).scalar_one_or_none()
    number = int(number or 0) + 1
    # ``width`` is a minimum. Customer IDs grow past C999 (every check accepts ^C[0-9]+$); session IDs
    # cannot, because canonical turn IDs embed exactly six session digits (S000001-T001).
    if prefix == "S" and number >= 10 ** width:
        raise RuntimeError(f"{prefix} business ID range is exhausted in the test database")
    return f"{prefix}{number:0{width}d}"


@in_evaluation_storage
@_retry_dropped_connection
def prepare_scenario(payload: dict) -> dict:
    engine = _engine()
    identity = payload["identity"]
    seeds = payload.get("seed_history") or []
    # An absent or empty history keeps the fingerprint of registrations made without the field.
    fingerprint = digest({key: value for key, value in payload.items() if key != "seed_history" or value})
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || ':' || :key, 0))"),
                           {"key": f"eval:{payload['run_id']}:{payload['config']}:{payload['scenario_id']}"})
        old = connection.execute(text(
            "SELECT context_id, request_hash, identity_json FROM sc2026_eval.scenarios "
            "WHERE run_id=:run_id AND config=:config AND scenario_id=:scenario_id"
        ), payload).mappings().first()
        if old:
            if old["request_hash"] != fingerprint:
                raise HTTPException(409, "Scenario registration differs from the previous request")
            _load_seed_memory(engine, old["context_id"], old["identity_json"], seeds)
            return _registration(old["context_id"], seeds)
        context_id = uuid4().hex
        metadata = MetaData()
        customers = Table("customers", metadata, schema=data_schema(), autoload_with=connection)
        templates = connection.execute(select(customers).where(
            customers.c.phone == identity["phone"]
        ).where(text(
            "customer_id NOT IN (SELECT jsonb_array_elements_text(customer_ids) FROM sc2026_eval.scenarios)"
        ))).mappings().all()
        if not templates:
            templates = [{"name": identity["name"], "honorific": identity.get("honorific"),
                          "phone": identity["phone"], "status": "active"}]
        clones = []
        aliases = {}
        source_ids = []
        for template in templates:
            row = dict(template)
            source_id = row.pop("customer_id", None)
            cid = _next_id(connection, "customers", "customer_id", "C", 3)
            row["customer_id"] = cid
            for key in ("fb_id", "zalo_id"):
                original = row.get(key)
                if not original and len(templates) == 1:
                    original = next((item["value"] for item in identity.get("channels", []) if item["key"] == key), None)
                if original:
                    suffix = re.search(r"(\d{2,3})$", str(original))
                    digits = suffix.group(1) if suffix else "000"
                    alias = (f"fb.eval{context_id}-{cid}.{digits[-3:].zfill(3)}" if key == "fb_id" else
                             f"zalo_eval{context_id}_{cid}_{digits[-2:]}")
                    aliases[str(original)] = alias
                    row[key] = alias
            connection.execute(customers.insert().values(**row))
            clones.append(cid)
            if source_id:
                source_ids.append(source_id)
                _clone_reference_history(connection, metadata, source_id, cid)
        stored_identity = {**identity, "aliases": aliases, "source_customer_ids": source_ids}
        if seeds:
            # A shared phone clones several customers: the history belongs to the declared name.
            owner = next((cid for cid, template in zip(clones, templates)
                          if str(template.get("name") or "").casefold() == identity["name"].casefold()), clones[0])
            stored_identity["seed_customer_id"] = owner
            stored_identity["seed_session_ids"] = insert_seed_sessions(
                connection, seeds, owner,
                lambda conn: _next_id(conn, "conversation_sessions", "session_id", "S", 6))
        connection.execute(text(
            "INSERT INTO sc2026_eval.scenarios (context_id, run_id, config, scenario_id, customer_ids, identity_json, request_hash) "
            "VALUES (:context_id, :run_id, :config, :scenario_id, CAST(:customers AS jsonb), CAST(:identity AS jsonb), :hash)"
        ), {**payload, "context_id": context_id, "customers": json.dumps(clones),
            "identity": json.dumps(stored_identity), "hash": fingerprint})
    _load_seed_memory(engine, context_id, stored_identity, seeds)
    return _registration(context_id, seeds)


def _registration(context_id: str, seeds: list) -> dict:
    source = "reference_crm_clone+seed_history" if seeds else "reference_crm_clone"
    return {"context_id": context_id, "initial_history_source": source, "seeded_sessions": len(seeds)}


def _load_seed_memory(engine, context_id: str, stored_identity: dict, seeds: list) -> None:
    """Write seeded episodes and facts once, before the first call of the scenario."""
    if not seeds or stored_identity.get("seed_loaded"):
        return
    write_seed_memory(get_postgres_memory_store(), stored_identity["seed_customer_id"], seeds,
                      stored_identity["seed_session_ids"])
    with engine.begin() as connection:
        connection.execute(text(
            "UPDATE sc2026_eval.scenarios SET identity_json = CAST(:identity AS jsonb) WHERE context_id=:context_id"
        ), {"identity": json.dumps({**stored_identity, "seed_loaded": True}), "context_id": context_id})


def _clone_reference_history(connection, metadata, source_id: str, customer_id: str) -> None:
    from vectoriis.common.identifiers import new_order_id, next_episode_id, next_profile_fact_id, format_turn_id
    tables = {name: Table(name, metadata, schema=data_schema(), autoload_with=connection)
              for name in ("conversation_sessions", "turns", "profile_facts", "profile_fact_versions", "episodes", "orders", "order_items")}
    sessions = {}
    table = tables["conversation_sessions"]
    for original in connection.execute(select(table).where(table.c.customer_id == source_id)).mappings():
        row = dict(original)
        old_id = row["session_id"]
        row["session_id"] = _next_id(connection, "conversation_sessions", "session_id", "S", 6)
        row["customer_id"] = customer_id
        row["call_brief_json"] = None
        connection.execute(table.insert().values(**row))
        sessions[old_id] = row["session_id"]
    turns = {}
    table = tables["turns"]
    if sessions:
        for original in connection.execute(select(table).where(table.c.session_id.in_(sessions))).mappings():
            row = dict(original)
            old_id = row["turn_id"]
            row.update(turn_id=format_turn_id(sessions[row["session_id"]], row["turn_number"]),
                       session_id=sessions[row["session_id"]], customer_id=customer_id, client_retry_key=None, trace_json=None)
            connection.execute(table.insert().values(**row))
            turns[old_id] = row["turn_id"]
    table = tables["profile_facts"]
    versions = tables["profile_fact_versions"]
    for original in connection.execute(select(table).where(table.c.customer_id == source_id)).mappings():
        row = dict(original)
        old_id = row["fact_id"]
        row.update(fact_id=next_profile_fact_id(connection.engine, connection), customer_id=customer_id)
        connection.execute(table.insert().values(**row))
        for index, original_version in enumerate(connection.execute(select(versions).where(versions.c.fact_id == old_id).order_by(versions.c.recorded_at, versions.c.version_id)).mappings(), 1):
            version = dict(original_version)
            version.update(version_id=f"{row['fact_id']}-V{index:03d}", fact_id=row["fact_id"],
                           source_turn_id=turns.get(version.get("source_turn_id")))
            connection.execute(versions.insert().values(**version))
    table = tables["episodes"]
    for original in connection.execute(select(table).where(table.c.customer_id == source_id)).mappings():
        row = dict(original)
        if row["session_id"] not in sessions:
            continue
        row.update(episode_id=next_episode_id(connection.engine, connection),
                   session_id=sessions[row["session_id"]], customer_id=customer_id)
        connection.execute(table.insert().values(**row))
    table = tables["orders"]
    items = tables["order_items"]
    for original in connection.execute(select(table).where(table.c.customer_id == source_id)).mappings():
        row = dict(original)
        old_id = row["order_id"]
        row.update(order_id=new_order_id(), customer_id=customer_id,
                   source_session_id=sessions.get(row.get("source_session_id")))
        if row.get("tracking"):
            row["tracking"] = str(row["tracking"])[:3] + str(secrets.randbelow(9_000_000) + 1_000_000)
        row["idempotency_key"] = None
        connection.execute(table.insert().values(**row))
        for index, original_item in enumerate(connection.execute(select(items).where(items.c.order_id == old_id)).mappings(), 1):
            item = dict(original_item)
            item.update(order_id=row["order_id"], order_item_id=f"{row['order_id']}-I{index:02d}")
            connection.execute(items.insert().values(**item))


# web_chat has no CRM channel id (crm.get_customer only knows phone / zalo_id / fb_id). A web
# visitor id such as "web.362645" used to land in the phone slot, fail validation and loop on
# "cho em xin số điện thoại" (16/16 web_chat calls had no Call Brief). It is identified by phone.
_CHANNEL_KEY = {"hotline": "phone", "chat_fanpage": "fb_id", "zalo_oa": "zalo_id", "web_chat": "phone"}
_PHONE = re.compile(r"^0\d{9}$")


def registered_call_identity(channel: str, channel_identity: str | None, identity: dict) -> tuple[str, dict]:
    """A call without its channel id is a phone call, identified by the declared phone and name."""
    identity = identity or {}
    aliases = identity.get("aliases") or {}
    if channel not in _CHANNEL_KEY:
        raise HTTPException(422, f"Unsupported evaluation channel: {channel}")
    key = _CHANNEL_KEY[channel]
    value = channel_identity
    if key == "phone" and value and not _PHONE.match(str(value).strip()):
        value = None   # a channel id is not a phone number
    if not value and key == "phone":
        value = identity.get("phone")
    if not value and key != "phone":
        value = next((item.get("value") for item in identity.get("channels") or [] if item.get("key") == key), None)
    fields = {}
    if identity.get("name"):
        fields["name"] = identity["name"]
    if identity.get("honorific"):
        fields["honorific"] = identity["honorific"]
    if not value and key != "phone" and identity.get("phone"):
        fields["phone"] = aliases.get(identity["phone"], identity["phone"])
        return "hotline", fields
    if not value:
        raise HTTPException(422, f"No {key} is available for this call")
    fields[key] = aliases.get(value, value)
    return channel, fields


@in_evaluation_storage
@_retry_dropped_connection
def prepare_call(payload: dict) -> dict:
    engine = _engine()
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || ':' || :key, 0))"),
                           {"key": "eval-call:" + payload["context_id"]})
        scenario = connection.execute(text(
            "SELECT * FROM sc2026_eval.scenarios WHERE context_id=:context_id"
        ), payload).mappings().first()
        if not scenario:
            raise HTTPException(404, "Unknown scenario context")
        previous = connection.execute(text(
            "SELECT session_id, call_date, channel, identity_json, request_hash FROM sc2026_eval.calls "
            "WHERE context_id=:context_id AND call=:call"
        ), payload).mappings().first()
        if previous:
            if previous["request_hash"] != digest(payload):
                raise HTTPException(409, "Call registration differs from the previous request")
            return {"session_id": previous["session_id"], "channel": previous["channel"]}
        for number in range(1, int(payload["call"].split("_")[1])):
            prior_call = f"call_{number}"
            prior_sql = text(
                "SELECT s.session_id, s.status, c.call_date FROM sc2026_eval.calls c "
                "JOIN conversation_sessions s USING (session_id) "
                "WHERE c.context_id=:id AND c.call=:call"
            )
            prior = connection.execute(prior_sql, {"id": payload["context_id"], "call": prior_call}).mappings().first()
            if prior and prior["status"] != "ended":
                # The last turn returns before the episode write finishes.
                from vectoriis.agent.nodes.persistence_nodes import wait_for_session_commit
                if wait_for_session_commit(prior["session_id"]):
                    prior = connection.execute(
                        prior_sql, {"id": payload["context_id"], "call": prior_call}
                    ).mappings().first()
            if not prior or prior["status"] != "ended":
                raise HTTPException(409, "The preceding call must be finalized before the next session starts")
            if str(prior["call_date"]) > payload["call_date"]:
                raise HTTPException(422, "Call dates must be chronological")
        session_id = _next_id(connection, "conversation_sessions", "session_id", "S", 6)
        identity = scenario["identity_json"]
        channel, fields = registered_call_identity(payload["channel"], payload.get("channel_identity"), identity)
        metadata = {"call_date": payload["call_date"], **fields}
        connection.execute(text(
            "INSERT INTO conversation_sessions (session_id, channel, call_date, status) "
            "VALUES (:id, :channel, :date, 'active')"
        ), {"id": session_id, "channel": channel, "date": payload["call_date"]})
        connection.execute(text(
            "INSERT INTO sc2026_eval.calls (context_id, call, session_id, call_date, channel, identity_json, request_hash) "
            "VALUES (:context_id, :call, :session_id, :call_date, :channel, CAST(:identity AS jsonb), :hash)"
        ), {**payload, "session_id": session_id, "channel": channel, "identity": json.dumps(metadata), "hash": digest(payload)})
        return {"session_id": session_id, "channel": channel}


@in_evaluation_storage
@_retry_dropped_connection
@timed("claim_request")
def claim_request(context_id: str, request: dict) -> tuple[EvaluationScope | None, dict | None]:
    engine = _engine()
    metadata = request.get("eval_metadata") or {}
    allowed = {"run_id", "config", "scenario_id", "call", "turn", "customer_input_mode", "memory_expectation"}
    if set(metadata) - allowed or type(metadata.get("turn")) is not int or metadata["turn"] < 1:
        raise HTTPException(422, "Unsupported evaluation metadata or turn number")
    if "memory_expectation" in metadata and type(metadata["memory_expectation"]) is not bool:
        raise HTTPException(422, "Only a boolean memory_expectation presence flag is accepted")
    if request.get("turn_id"):
        raise HTTPException(422, "Evaluation turn IDs are allocated by the application service")
    params = {"context_id": context_id, "call": metadata.get("call"), "turn": metadata.get("turn")}
    fingerprint = digest(request)
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(current_schema() || ':' || :key, 0))"),
                           {"key": "eval-request:" + context_id})
        call = connection.execute(text(
            "SELECT s.run_id, s.config, s.scenario_id, s.customer_ids, c.session_id, "
            "c.call_date, c.channel, c.identity_json, cs.status AS session_status FROM sc2026_eval.calls c "
            "JOIN sc2026_eval.scenarios s USING (context_id) JOIN conversation_sessions cs ON cs.session_id=c.session_id "
            "WHERE c.context_id=:context_id AND c.call=:call"
        ), params).mappings().first()
        if not call or any(metadata.get(key) != call[key] for key in ("run_id", "config", "scenario_id")):
            raise HTTPException(422, "Evaluation metadata does not match the registered scenario/call")
        if request.get("session_id") != call["session_id"] or request.get("customer_id") != "anonymous" or request.get("channel") != call["channel"]:
            raise HTTPException(422, "Use the registered session, anonymous CRM resolution, and buffered response")
        if request.get("metadata"):
            raise HTTPException(422, "Scenario assertions/custom metadata are not accepted by the managed evaluation endpoint")
        old = connection.execute(text(
            "SELECT state, response_json, request_hash, error FROM sc2026_eval.requests "
            "WHERE context_id=:context_id AND call=:call AND turn=:turn"
        ), params).mappings().first()
        if old:
            return None, replay_or_reject(old, fingerprint)
        if call["session_status"] == "ended":
            raise HTTPException(409, "The registered call has already ended")
        prior = connection.execute(text(
            "SELECT turn, state FROM sc2026_eval.requests WHERE context_id=:context_id AND call=:call ORDER BY turn"
        ), params).all()
        if metadata["turn"] != len(prior) + 1 or any(state != "succeeded" for _, state in prior):
            raise HTTPException(409, "Turns must complete sequentially")
        connection.execute(text(
            "INSERT INTO sc2026_eval.requests (context_id, call, turn, request_hash, state) "
            "VALUES (:context_id, :call, :turn, :hash, 'running')"
        ), {**params, "hash": fingerprint})
    current = EvaluationScope(context_id=context_id, config=call["config"],
                              customer_ids=tuple(call["customer_ids"]), session_id=call["session_id"],
                              call_date=str(call["call_date"]))
    current.identity_metadata = call["identity_json"]
    return current, None


@in_evaluation_storage
@_retry_dropped_connection
@timed("finish_request")
def finish_request(context_id: str, metadata: dict, response: dict | None, error: str | None = None) -> None:
    with _engine().begin() as connection:
        connection.execute(text(
            "UPDATE sc2026_eval.requests SET state=:state, response_json=CAST(:response AS jsonb), "
            "error=:error, completed_at=now() WHERE context_id=:context_id AND call=:call AND turn=:turn"
        ), {"context_id": context_id, "call": metadata["call"], "turn": metadata["turn"],
            "state": "failed_indeterminate" if error else "succeeded",
            "response": json.dumps(response, ensure_ascii=False, default=str), "error": error})
