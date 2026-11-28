"""Set up public Knowledge Gap tables and import SQLite without overwriting cloud data."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from sqlalchemy import text

from .postgres_store import PostgresGapStore, SCHEMA, TABLES
from .store import ROOT, atomic_json

MIGRATION = ROOT / "supabase/migrations/20261114190000_knowedge_gap.sql"
MOVE_MIGRATION = ROOT / "supabase/migrations/20261114200000_move_knowedge_gap_to_public.sql"


def ensure_schema(connection):
    """Apply historical setup only when needed, then move to the public table names."""
    legacy = connection.execute(text("SELECT to_regclass('knowedge_gap.knowedge_gap')")).scalar()
    public = connection.execute(text("SELECT to_regclass('public.knowedge_gap')")).scalar()
    if legacy is None and public is None:
        for statement in MIGRATION.read_text(encoding="utf-8").split(";"):
            if statement.strip():
                connection.execute(text(statement))
    # One statement batch: the DO block contains semicolons and must not be split.
    connection.execute(text(MOVE_MIGRATION.read_text(encoding="utf-8")))


def schema_signature(connection):
    """Read definitions only; row counts of live business tables may change independently."""
    return [list(row) for row in connection.execute(text("""SELECT n.nspname,c.relname,c.oid,c.relrowsecurity,
        a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,
        pg_get_expr(d.adbin,d.adrelid)
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
        LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
        WHERE NOT (n.nspname = :schema AND c.relname = ANY(:gap_tables))
          AND n.nspname <> 'knowedge_gap' AND n.nspname NOT IN ('pg_catalog','information_schema')
          AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp%'
          AND c.relkind IN ('r','p') ORDER BY 1,2,a.attnum"""), {"schema": SCHEMA, "gap_tables": list(TABLES.values())})]


def sqlite_snapshot(path):
    """Read a consistent snapshot, including history and duplicate-observation keys."""
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError("SQLite source does not exist")
    backup = path.with_name(path.name + ".backup-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as source:
        with sqlite3.connect(backup) as copy:
            source.backup(copy)
    with sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True) as c:
        c.row_factory = sqlite3.Row
        result = {table: [dict(row) for row in c.execute(f"SELECT * FROM {table}")]
                  for table in TABLES if table != "regression_cases"}
    cases = []
    for gap in result["gaps"]:
        if gap["status"] not in {"applied", "verified"}:
            continue
        review = json.loads(gap["review"])
        cases.append({"gap_id": gap["id"], "payload": json.dumps({
            "gap_id": gap["id"], "question": gap["question"], "topic": gap["topic"],
            "sku": review["sku"], "source": review["source"], "expected_answer": review["answer"],
            "checks": review["checks"],
            "grader": "reviewer-supplied regex assertions; not a semantic correctness proof"}, ensure_ascii=False)})
    result["regression_cases"] = cases
    return result, backup


def import_snapshot(store, snapshot):
    """Idempotent import. A conflicting existing cloud row aborts the whole import."""
    keys = {"gaps": ("id",), "observations": ("gap_id", "session_ref", "turn_ref"),
            "feedback": ("gap_id", "source", "ref"), "history": ("gap_id", "at", "actor", "action"),
            "supplements": ("gap_id",), "regression_cases": ("gap_id",)}
    with store.transaction() as c:
        for table, rows in snapshot.items():
            if table not in keys:
                raise ValueError("Unexpected import table")
            for row in rows:
                columns = list(row)
                # Columns come from our local schema; never accept arbitrary identifiers.
                allowed = {"id", "fingerprint", "question", "topic", "kind", "status", "created_at", "updated_at", "review",
                           "gap_id", "session_ref", "turn_ref", "payload", "source", "ref", "at", "actor", "action",
                           "old_value", "new_value", "sku", "answer"}
                if not set(columns) <= allowed:
                    raise ValueError("Unexpected import column")
                c.execute(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)}) ON CONFLICT DO NOTHING",
                          tuple(row[column] for column in columns))
                where = " AND ".join(key + "=?" for key in keys[table])
                existing = c.execute(f"SELECT {','.join(columns)} FROM {table} WHERE {where}", tuple(row[key] for key in keys[table])).fetchone()
                if existing is None or dict(existing) != row:
                    raise ValueError(f"Cloud import conflict in {table}; no existing cloud records were overwritten")
        return {table: len(rows) for table, rows in snapshot.items()}


def main(argv=None):
    from vectoriis.settings import load_env_files
    load_env_files()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "runs/knowledge_gap/gaps.sqlite3")
    parser.add_argument("--out", type=Path, default=ROOT / "runs/knowledge_gap/supabase-migration.json")
    args = parser.parse_args(argv)
    snapshot, backup = sqlite_snapshot(args.source)
    store = PostgresGapStore()
    with store.engine.begin() as c:
        before = schema_signature(c)
        c.execute(text("SELECT pg_advisory_xact_lock(14022026, 1)"))
        ensure_schema(c)
        if schema_signature(c) != before:
            raise RuntimeError("Existing table definitions changed; schema transaction rolled back")
    counts = import_snapshot(store, snapshot)
    with store.engine.connect() as c:
        if schema_signature(c) != before:
            raise RuntimeError("Existing table definitions differ after import")
    report = {"schema": SCHEMA, "main_table": f"{SCHEMA}.knowedge_gap", "imported": counts,
              "local_backup": str(backup), "source_sha256": hashlib.sha256(backup.read_bytes()).hexdigest(),
              "existing_table_definitions_unchanged": True, "snapshot_sha256": store.snapshot(),
              "at": datetime.now(timezone.utc).isoformat()}
    atomic_json(args.out, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    from sqlalchemy.exc import SQLAlchemyError
    try:
        main()
    except SQLAlchemyError as error:
        # Avoid dumping SQL parameters, customer evidence or connection credentials.
        code = getattr(error.orig, "sqlstate", None) if hasattr(error, "orig") else None
        raise SystemExit(f"Supabase gap migration failed: {type(error).__name__}; SQLSTATE={code}") from None
