"""Apply the app schema in backend/src/memory/migrations.

This is the schema the running backend uses. It is separate from the local
design in supabase/migrations. See docs/database/schema.md.

Usage:
    python scripts/database/run_migration.py [--rollback]

Safety:
    - No automatic DROP / TRUNCATE / data deletion before running migrations.
    - Rollback removes only the additive ID sequences and preserves data.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from src.memory.working.postgres_store import (
    default_database_url,
    describe_database_url,
)
from sqlalchemy import inspect

# Tables the app schema is expected to contain. The older target write-up is
# docs/database/archive/SC2026_database_schema_simplified.md.
SIMPLIFIED_TABLES = (
    "customers",
    "orders",
    "order_items",
    "conversation_sessions",
    "working_events",
    "profile_facts",
    "episodic_memory",
    "products",
    "product_variants",
    "promotions",
    "checkpoints",
    "checkpoint_writes",
    "checkpoint_blobs",
    "checkpoint_migrations",
)

# Legacy tables removed from the active schema (drops stay gated in 002).
LEGACY_TABLES = (
    "customer_identities",
    "customer_addresses",
    "profile_fact_candidates",
    "profile_fact_history",
)


def _apply_sql_file(engine, sql_file: Path, label: str) -> None:
    print(f"[MIGRATION] Applying {label}: {sql_file.name}")
    sql_content = sql_file.read_text(encoding="utf-8")
    # Migrations contain multiple statements and own their transaction boundary.
    with engine.connect() as connection:
        connection.exec_driver_sql(sql_content)
        connection.commit()


def _standardized_ids_are_applied(engine) -> bool:
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names(schema="public"))
    if not {"working_events", "order_items", "episodic_memory"}.issubset(table_names):
        return False

    event_columns = {
        column["name"]: str(column["type"]).lower()
        for column in inspector.get_columns("working_events", schema="public")
    }
    order_item_columns = {
        column["name"]
        for column in inspector.get_columns("order_items", schema="public")
    }
    episode_columns = {
        column["name"]
        for column in inspector.get_columns("episodic_memory", schema="public")
    }
    order_pk = inspector.get_pk_constraint("order_items", schema="public").get(
        "constrained_columns", []
    )
    episode_pk = inspector.get_pk_constraint("episodic_memory", schema="public").get(
        "constrained_columns", []
    )
    return (
        "event_id" in event_columns
        and "text" in event_columns["event_id"]
        and "order_item_id" not in order_item_columns
        and order_pk == ["order_id", "line_number"]
        and "episode_id" not in episode_columns
        and episode_pk == ["session_id"]
    )


def run_migration(rollback: bool = False) -> None:
    load_dotenv(PROJECT_ROOT / ".env")
    db_url = default_database_url()
    print(f"[MIGRATION] Target database: {describe_database_url(db_url)}")

    migration_dir = BACKEND_ROOT / "src" / "memory" / "migrations"
    from sqlalchemy import create_engine

    engine = create_engine(db_url)

    existing_tables = set(inspect(engine).get_table_names(schema="public"))
    if existing_tables.intersection({"turns", "episodes", "profile_fact_versions"}):
        engine.dispose()
        raise RuntimeError(
            "Database dùng target schema. Áp dụng supabase/migrations theo "
            "docs/database/local_and_remote.md; runner app cũ không hỗ trợ schema này."
        )

    if rollback:
        sequence = ["004_standardize_internal_ids", "003_record_id_sequences"]
    else:
        core_tables = {"customers", "conversation_sessions", "working_events"}
        sequence = []
        if not existing_tables.intersection(core_tables):
            sequence.extend(
                [
                    "001_schema_v1",
                    "002_simplified_schema",
                    "003_record_id_sequences",
                    "004_standardize_internal_ids",
                ]
            )
        else:
            print(
                "[MIGRATION] Existing core schema detected; skipping historical "
                "001 and 003 to avoid recreating legacy tables or resetting existing sequences."
            )
            sequence.append("002_simplified_schema")
            if _standardized_ids_are_applied(engine):
                print("[MIGRATION] Standardized IDs already detected; skipping migration 004.")
            else:
                sequence.append("004_standardize_internal_ids")

    if rollback:
        print("[MIGRATION] Migration 004 is forward-only; rollback requires restoring a database snapshot.")
    suffix = "_rollback.sql" if rollback else ".sql"
    sql_files = [migration_dir / f"{name}{suffix}" for name in sequence]
    for sql_file in sql_files:
        if not sql_file.exists():
            engine.dispose()
            raise FileNotFoundError(sql_file)
    for sql_file in sql_files:
        _apply_sql_file(engine, sql_file, "rollback" if rollback else "migration")

    inspector = inspect(engine)
    tables = set(inspector.get_table_names(schema="public"))
    missing = [t for t in SIMPLIFIED_TABLES if t not in tables]
    legacy = [t for t in LEGACY_TABLES if t in tables]
    print("[MIGRATION] Successfully executed!")
    print(f"[MIGRATION] Current tables in public schema: {sorted(tables)}")
    if not rollback:
        print(f"[MIGRATION] Missing simplified tables: {missing or 'none'}")
        print(
            f"[MIGRATION] Legacy tables still present (gated drops): {legacy or 'none'}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--rollback",
        action="store_true",
        help="Use migration 004's documented snapshot recovery; no automatic reverse DDL",
    )
    args = parser.parse_args()
    run_migration(rollback=args.rollback)
