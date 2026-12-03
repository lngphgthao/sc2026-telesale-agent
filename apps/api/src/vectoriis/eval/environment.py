"""Use a private evaluation schema on the application's existing database."""
from __future__ import annotations

import hashlib
import os
import secrets
import re
from vectoriis.paths import REPO_ROOT
from pathlib import Path
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

from dotenv import dotenv_values
from sqlalchemy import text, event
from sqlalchemy.engine import make_url

from vectoriis.agent.timing import timed

ROOT = REPO_ROOT
_storage_override = ContextVar("evaluation_storage", default=False)


def storage_is_evaluation() -> bool:
    from vectoriis.eval.context import scope
    return _storage_override.get() or scope.get() is not None


def storage_schema() -> str:
    return data_schema() if storage_is_evaluation() else "public"


@contextmanager
def evaluation_storage():
    token = _storage_override.set(True)
    try:
        yield
    finally:
        _storage_override.reset(token)


def in_evaluation_storage(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with evaluation_storage():
            return function(*args, **kwargs)
    return wrapped


def load_local_settings(path: Path | None = None) -> None:
    """Load only eval controls; never replace application database credentials."""
    for key, value in dotenv_values(path or ROOT / ".env.eval").items():
        if key.startswith("SC2026_EVAL_") and value is not None:
            os.environ.setdefault(key, value)
    if os.getenv("SC2026_EVAL_TOKEN"):
        os.environ.setdefault("SC2026_EVAL_ENABLED", "true")


def enabled() -> bool:
    return os.getenv("SC2026_EVAL_ENABLED", "").lower() == "true"


def database_identity(value: str) -> tuple:
    url = make_url(value)
    host = (url.host or "").lower()
    if host.startswith("db.") and host.endswith(".supabase.co"):
        return ("supabase", host[3:-len(".supabase.co")], url.database)
    if (host.endswith(".pooler.supabase.com") or host.endswith("-pooler.supabase.com")) and "." in (url.username or ""):
        return ("supabase", url.username.split(".", 1)[1], url.database)
    return ("postgres", host, url.port or 5432, url.database)


def data_schema() -> str:
    value = os.getenv("SC2026_EVAL_SCHEMA", "sc2026_eval_data")
    if not re.fullmatch(r"sc2026_eval_[a-z0-9_]+", value) or value == "sc2026_eval":
        raise RuntimeError("SC2026_EVAL_SCHEMA must be a private sc2026_eval_* schema")
    return value


def ensure_local_settings(path: Path) -> None:
    if path.exists():
        return
    with path.open("x", encoding="utf-8") as stream:
        stream.write(
            "# Database and service credentials are inherited from .env.\n"
            "SC2026_EVAL_SCHEMA=sc2026_eval_data\n"
            "SC2026_EVAL_ENVIRONMENT_ID=sc2026-evaluation\n"
            f"SC2026_EVAL_TOKEN={secrets.token_urlsafe(32)}\n"
            "SC2026_EVAL_BACKEND_URL=http://127.0.0.1:8000\n"
        )


def scope_engine(engine) -> None:
    """Pin each evaluation transaction; Supavisor can ignore startup options."""
    if engine.dialect.name != "postgresql":
        return
    if supports_session_schema_cache(engine.url):
        @event.listens_for(engine, "checkout")
        def select_schema(dbapi_connection, connection_record, connection_proxy):
            schema = storage_schema()
            if connection_record.info.get("sc2026_schema") == schema:
                return
            import time
            from vectoriis.modules.memory.database_metrics import record
            started = time.perf_counter()
            previous = dbapi_connection.autocommit
            cursor = None
            try:
                dbapi_connection.autocommit = True
                cursor = dbapi_connection.cursor()
                cursor.execute(f'SET search_path TO "{schema}", pg_catalog')
                connection_record.info["sc2026_schema"] = schema
            finally:
                if cursor is not None:
                    cursor.close()
                dbapi_connection.autocommit = previous
                elapsed = (time.perf_counter() - started) * 1000
                record("schema_select_ms", elapsed)
                record("query_ms", elapsed)
                record("query_count", count=1)
                record("set_ms", elapsed)
        return

    @event.listens_for(engine, "begin")
    def set_transaction_schema(connection):
        schema = storage_schema()
        connection.exec_driver_sql(f'SET LOCAL search_path TO "{schema}", pg_catalog')


def supports_session_schema_cache(value) -> bool:
    """Only known Supabase session connections may retain session-level settings."""
    if os.getenv("SC2026_DB_SESSION_SCHEMA_CACHE", "true").lower() != "true":
        return False
    try:
        url = make_url(value)
        host, port = url.host or "", url.port or 5432
    except Exception:
        try:
            from psycopg.conninfo import conninfo_to_dict
            settings = conninfo_to_dict(str(value))
            host, port = settings.get("host", ""), int(settings.get("port", "5432"))
        except Exception:
            return False
    host = (host or "").lower()
    pooler_host = host.endswith(".pooler.supabase.com") or host.endswith("-pooler.supabase.com")
    return isinstance(host, str) and (pooler_host or host.endswith(".supabase.co")) and port == 5432


def configure_checkpoint_connection(connection) -> None:
    schema = "public"
    connection.execute(f'SET search_path TO "{schema}", pg_catalog')
    actual = connection.execute("SELECT current_schema()").fetchone()[0]
    if actual != schema:
        raise RuntimeError("Checkpointer connection did not select the private evaluation schema")


async def configure_async_checkpoint_connection(connection) -> None:
    schema = "public"
    await connection.execute(f'SET search_path TO "{schema}", pg_catalog')
    cursor = await connection.execute("SELECT current_schema()")
    actual = (await cursor.fetchone())[0]
    if actual != schema:
        raise RuntimeError("Async checkpointer connection did not select the private evaluation schema")


def configure_test_environment() -> None:
    if not enabled():
        raise RuntimeError("SC2026_EVAL_ENABLED=true is required")
    application = {**dotenv_values(ROOT / "config.env"), **dotenv_values(ROOT / ".env")}
    target = (os.getenv("SC2026_EVAL_DATABASE_URL") or os.getenv("SUPABASE_DATABASE_URL") or
              os.getenv("DATABASE_URL") or application.get("SUPABASE_DATABASE_URL") or application.get("DATABASE_URL") or "")
    token = os.getenv("SC2026_EVAL_TOKEN", "")
    environment_id = os.getenv("SC2026_EVAL_ENVIRONMENT_ID", "")
    if not target or not environment_id or len(token) < 24:
        raise RuntimeError("Configure the application's database URL, SC2026_EVAL_ENVIRONMENT_ID and SC2026_EVAL_TOKEN (24+ characters)")
    if make_url(target).get_backend_name() != "postgresql":
        raise RuntimeError("Evaluation requires PostgreSQL")
    schema = data_schema()
    test_api = (os.getenv("SC2026_EVAL_SUPABASE_URL") or os.getenv("SUPABASE_URL") or application.get("SUPABASE_URL") or "").rstrip("/")
    test_key = os.getenv("SC2026_EVAL_SUPABASE_KEY") or os.getenv("SUPABASE_KEY") or application.get("SUPABASE_KEY") or ""
    if not test_api or not test_key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_KEY are required for read-only reference tools")
    application_target = os.getenv("SUPABASE_DATABASE_URL") or os.getenv("DATABASE_URL") or application.get("SUPABASE_DATABASE_URL") or application.get("DATABASE_URL")
    if application_target and database_identity(target) != database_identity(application_target):
        raise RuntimeError("Evaluation must use the application's existing Supabase database")
    os.environ["SC2026_EVAL_DATABASE_URL"] = target
    _storage_override.set(True)  # Standalone setup process only.
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    os.environ["LANGSMITH_TRACING"] = "false"
    os.environ["LANGFUSE_ENABLED"] = "false"


def authorize(token: str | None) -> None:
    expected = os.getenv("SC2026_EVAL_TOKEN", "")
    if not enabled() or not expected or not secrets.compare_digest(token or "", expected):
        from fastapi import HTTPException
        raise HTTPException(403, "Evaluation access is disabled or token is invalid")


@in_evaluation_storage
@timed("verify_database")
def verify_database(engine) -> dict:
    if not enabled():
        raise RuntimeError("Evaluation is disabled")
    target = os.getenv("SC2026_EVAL_DATABASE_URL") or os.getenv("SUPABASE_DATABASE_URL") or os.getenv("DATABASE_URL", "")
    if not target or database_identity(str(engine.url)) != database_identity(target):
        raise RuntimeError("Backend storage is not connected to the configured test database")
    with engine.connect() as connection:
        schema, path = connection.execute(text("SELECT current_schema(), current_setting('search_path')")).one()
        if schema != data_schema() or str(path).replace(" ", "").replace('"', '') != f"{data_schema()},pg_catalog":
            raise RuntimeError("Evaluation connection must use its private schema without public fallback")
        row = connection.execute(text(
            "SELECT environment_id, reference_sha256, data_schema FROM sc2026_eval.environment WHERE singleton = TRUE"
        )).mappings().one()
    if row["environment_id"] != os.getenv("SC2026_EVAL_ENVIRONMENT_ID"):
        raise RuntimeError("Test database marker does not match SC2026_EVAL_ENVIRONMENT_ID")
    if row["data_schema"] != data_schema():
        raise RuntimeError("Evaluation schema does not match the registered environment")
    return dict(row)


def reference_digest() -> str:
    """Content of the BTC reference pack. Paths are relative to the pack and line endings are
    normalised, so moving the pack in the repo or a CRLF checkout does not look like new data."""
    digest = hashlib.sha256()
    pack = ROOT / "reference"
    for directory in ("catalog", "policy"):
        for path in sorted((pack / directory).glob("*")):
            if directory == "policy" and path.name == "bo-sung.md":
                continue  # Reviewed overlay has its own digest; base BTC fixtures stay fixed.
            if path.is_file():
                digest.update(path.relative_to(pack).as_posix().encode())
                digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


@in_evaluation_storage
def runtime_reference_digest(engine) -> str:
    """Fingerprint reference rows actually read by tools, without exporting PII."""
    value = hashlib.sha256(reference_digest().encode())
    with engine.connect() as connection:
        for table in ("products", "product_variants", "inventory_snapshots", "promotions", "promotion_products"):
            fingerprint = connection.execute(text(
                f"SELECT md5(COALESCE(string_agg(row_data, '' ORDER BY row_data), '')) "
                f"FROM (SELECT to_jsonb(r)::text AS row_data FROM public.{table} r) rows"
            )).scalar_one()
            value.update(f"public.{table}:{fingerprint}".encode())
        # Reference CRM excludes every customer/session produced by a run.
        for table in ("customers", "conversation_sessions", "turns", "profile_facts", "episodes", "orders"):
            fingerprint = connection.execute(text(
                f"SELECT md5(COALESCE(string_agg(row_data, '' ORDER BY row_data), '')) FROM "
                f"(SELECT to_jsonb(r)::text AS row_data FROM {data_schema()}.{table} r "
                "WHERE r.customer_id NOT IN (SELECT jsonb_array_elements_text(customer_ids) FROM sc2026_eval.scenarios)) rows"
            )).scalar_one()
            value.update(f"reference.{table}:{fingerprint}".encode())
    return value.hexdigest()
